"""Artisan visit settings, free-trial tracking, and paid listing subscription service."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.mvp import ArtisanListingSettings, MVPListing
from app.models.mvp_wallet import ProviderWallet, WalletTransaction
from app.services import mvp_booking_email, mvp_wallet

SL_TZ = ZoneInfo("Asia/Colombo")
ARTISAN_LISTING_FEE_LKR = Decimal("500.00")
ARTISAN_TRIAL_APPOINTMENTS_LIMIT = 3
ARTISAN_TRIAL_DAYS = 30
ARTISAN_SUBSCRIPTION_DAYS = 30


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def sl_now_naive() -> datetime:
    return datetime.now(SL_TZ).replace(tzinfo=None)


def sl_local_to_utc_naive(dt_local: datetime) -> datetime:
    if dt_local.tzinfo is None:
        aware = dt_local.replace(tzinfo=SL_TZ)
    else:
        aware = dt_local.astimezone(SL_TZ)
    return aware.astimezone(timezone.utc).replace(tzinfo=None)


def utc_naive_to_sl_naive(dt_utc: datetime) -> datetime:
    if dt_utc.tzinfo is None:
        aware = dt_utc.replace(tzinfo=timezone.utc)
    else:
        aware = dt_utc.astimezone(timezone.utc)
    return aware.astimezone(SL_TZ).replace(tzinfo=None)


def parse_opening_days(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(d) for d in parsed]
    except Exception:
        pass
    return None


def serialize_opening_days(days: list[str] | None) -> str | None:
    if days is None:
        return None
    return json.dumps(days)


def ensure_artisan_settings(db: Session, listing: MVPListing) -> ArtisanListingSettings:
    settings = db.get(ArtisanListingSettings, listing.id)
    if settings is None:
        settings = ArtisanListingSettings(
            listing_id=listing.id,
            visit_mode="walk_in",
            trial_appointments_completed=0,
        )
        # If an already-published approved listing is encountered without a row,
        # start its 30-day trial now (never resets once set).
        if listing.approval_status == "approved" and listing.is_active:
            now = utc_now_naive()
            settings.trial_started_at = now
            settings.trial_expires_at = now + timedelta(days=ARTISAN_TRIAL_DAYS)
        db.add(settings)
        db.flush()
    return settings


def start_trial_if_needed(settings: ArtisanListingSettings, now_utc: datetime | None = None) -> None:
    """Start the 30-day trial clock once on first publication; never reset."""
    if settings.trial_started_at is None:
        now = now_utc or utc_now_naive()
        settings.trial_started_at = now
        settings.trial_expires_at = now + timedelta(days=ARTISAN_TRIAL_DAYS)


def is_trial_active(settings: ArtisanListingSettings, now_utc: datetime | None = None) -> bool:
    now = now_utc or utc_now_naive()
    mode = settings.visit_mode
    appts_ok = settings.trial_appointments_completed < ARTISAN_TRIAL_APPOINTMENTS_LIMIT
    days_ok = settings.trial_started_at is not None and (
        settings.trial_expires_at is None or now < settings.trial_expires_at
    )
    if mode == "appointment":
        return appts_ok
    if mode == "walk_in":
        return days_ok
    # 'both': ends after 3 completed appointments OR 30 days, whichever occurs first
    return appts_ok and days_ok


def is_subscription_active(settings: ArtisanListingSettings, now_utc: datetime | None = None) -> bool:
    now = now_utc or utc_now_naive()
    return settings.subscription_expires_at is not None and now < settings.subscription_expires_at


def is_artisan_publicly_eligible(
    listing: MVPListing,
    settings: ArtisanListingSettings | None,
    now_utc: datetime | None = None,
) -> bool:
    if listing.category != "artisan":
        return bool(listing.approval_status == "approved" and listing.is_active)
    if listing.approval_status != "approved" or not listing.is_active:
        return False
    if settings is None:
        return True
    return is_trial_active(settings, now_utc) or is_subscription_active(settings, now_utc)


def compute_subscription_fields(
    listing: MVPListing,
    settings: ArtisanListingSettings,
    now_utc: datetime | None = None,
) -> dict:
    now = now_utc or utc_now_naive()
    trial_active = is_trial_active(settings, now)
    sub_active = is_subscription_active(settings, now)

    if settings.trial_started_at is None and settings.visit_mode in {"walk_in", "both"} and settings.trial_appointments_completed == 0:
        trial_status = "not_started"
    elif trial_active:
        trial_status = "active"
    else:
        trial_status = "exhausted"

    if settings.subscription_expires_at is None:
        sub_status = "none"
    elif sub_active:
        sub_status = "active"
    else:
        sub_status = "expired"

    eligible = listing.approval_status == "approved" and bool(listing.is_active) and (trial_active or sub_active)

    return {
        "listing_id": listing.id,
        "visit_mode": settings.visit_mode,
        "approval_status": listing.approval_status,
        "is_active": bool(listing.is_active),
        "is_publicly_eligible": eligible,
        "trial_status": trial_status,
        "trial_appointments_completed": settings.trial_appointments_completed,
        "trial_appointments_limit": ARTISAN_TRIAL_APPOINTMENTS_LIMIT,
        "trial_started_at": settings.trial_started_at,
        "trial_expires_at": settings.trial_expires_at,
        "subscription_status": sub_status,
        "subscription_started_at": settings.subscription_started_at,
        "subscription_expires_at": settings.subscription_expires_at,
        "payment_required": not trial_active and not sub_active,
        "listing_fee_lkr": ARTISAN_LISTING_FEE_LKR,
        "subscription_days": ARTISAN_SUBSCRIPTION_DAYS,
    }


def notify_detected_expiry(listing, settings, fields):
    if fields["trial_status"] == "exhausted" and (
        settings.visit_mode == "walk_in" or (
            settings.visit_mode == "both"
            and settings.trial_appointments_completed < ARTISAN_TRIAL_APPOINTMENTS_LIMIT
        )
    ):
        ended_at = settings.trial_expires_at
        if ended_at is not None and ended_at <= utc_now_naive():
            mvp_booking_email.artisan_expiry_detected(listing, "trial", ended_at)
    if fields["subscription_status"] == "expired":
        mvp_booking_email.artisan_expiry_detected(
            listing, "subscription", settings.subscription_expires_at,
        )


def pay_artisan_subscription(
    db: Session,
    *,
    provider_id: int,
    listing: MVPListing,
    request_key: UUID,
    confirm_payment: bool,
) -> tuple[ArtisanListingSettings, ProviderWallet, WalletTransaction | None]:
    if not confirm_payment:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Explicit payment confirmation is required",
        )
    if listing.category != "artisan" or listing.provider_id != provider_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artisan listing not found")

    settings = ensure_artisan_settings(db, listing)
    mvp_wallet.lock_profile(db, provider_id)
    wallet = mvp_wallet.initialize(db, provider_id)

    # Prevent duplicate deductions via request_key
    existing_tx = db.scalar(
        select(WalletTransaction).where(
            WalletTransaction.wallet_id == wallet.id,
            WalletTransaction.request_key == request_key,
        )
    )
    if existing_tx is not None:
        if existing_tx.transaction_type == "artisan_listing_fee" and existing_tx.listing_id == listing.id:
            return settings, wallet, None
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate payment request_key already used",
        )

    balance_before = Decimal(wallet.balance)
    if balance_before < ARTISAN_LISTING_FEE_LKR:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "insufficient_wallet_balance",
                "message": f"Insufficient wallet balance. Required LKR {ARTISAN_LISTING_FEE_LKR}, available LKR {balance_before}.",
                "required": float(ARTISAN_LISTING_FEE_LKR),
                "available": float(balance_before),
            },
        )

    balance_after = (balance_before - ARTISAN_LISTING_FEE_LKR).quantize(Decimal("0.01"))
    now = utc_now_naive()

    # Early renewal extends existing expiry date without losing remaining paid days
    base_expiry = (
        settings.subscription_expires_at
        if settings.subscription_expires_at and settings.subscription_expires_at > now
        else now
    )
    if settings.subscription_started_at is None or not (
        settings.subscription_expires_at and settings.subscription_expires_at > now
    ):
        settings.subscription_started_at = now
    settings.subscription_expires_at = base_expiry + timedelta(days=ARTISAN_SUBSCRIPTION_DAYS)
    settings.updated_at = now

    wallet.balance = balance_after
    wallet.updated_at = now

    tx = WalletTransaction(
        wallet_id=wallet.id,
        booking_id=None,
        listing_id=listing.id,
        deduction_id=None,
        transaction_type="artisan_listing_fee",
        amount=ARTISAN_LISTING_FEE_LKR,
        balance_before=balance_before,
        balance_after=balance_after,
        commission_rate=None,
        booking_amount=None,
        request_key=request_key,
        simulate_outcome=None,
        description=f"Artisan listing subscription (30 days) for {listing.title[:100]}",
        created_at=now,
    )
    db.add(tx)
    db.flush()
    return settings, wallet, tx
