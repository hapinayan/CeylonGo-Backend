"""Rollback / Safe Unpublish script for the Final Presentation Demo Provider.

Dry-run is the default mode. Pass ``--apply`` to execute.
- ``--mode unpublish`` (default): sets ``is_active = 0`` on the seeded listings
  and deactivates the demo provider user while preserving all bookings, payments,
  reviews, wallet transactions, and audit records.
- ``--mode full``: deletes only the seeded provider, wallet, and 30 listings
  inside a transaction after verifying zero active/external dependencies exist.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import Session

from app.database.connection import DATABASE_URL
from app.models.mvp import (
    ArtisanListingSettings,
    MVPAvailabilitySlot,
    MVPBooking,
    MVPBookingAllocation,
    MVPBookingStatusHistory,
    MVPInventoryUnit,
    MVPListing,
    MVPListingMedia,
    MVPListingVerification,
    MVPProviderProfile,
    MVPUser,
)
from app.models.mvp_wallet import ProviderWallet, WalletTransaction
from scripts.seed_final_demo_provider import (
    ARTISAN_VISITOR_EMAIL,
    DATASET,
    DEFAULT_RECEIPT_PATH,
    PROVIDER_BUSINESS_NAME,
    verify_target,
)


def _resolve_email(provider_email: str | None, receipt_path: Path | None) -> str | None:
    if provider_email and provider_email.strip():
        return provider_email.strip().lower()
    if receipt_path and receipt_path.is_file():
        data = json.loads(receipt_path.read_text(encoding="utf-8"))
        val = str(data.get("provider_email") or "").strip().lower()
        return val or None
    return None


def _target_scope(
    db: Session,
    *,
    provider_email: str | None = None,
    receipt_path: Path | None = None,
) -> tuple[MVPUser | None, MVPProviderProfile | None, list[MVPListing]]:
    email = _resolve_email(provider_email, receipt_path)
    if not email:
        return None, None, []
    user = db.scalar(select(MVPUser).where(MVPUser.email == email))
    if user is None:
        return None, None, []
    prof = db.scalar(select(MVPProviderProfile).where(MVPProviderProfile.user_id == user.id))
    if prof is None or prof.business_name != PROVIDER_BUSINESS_NAME:
        return user, None, []
    titles = [spec.title for spec in DATASET]
    listings = list(
        db.scalars(
            select(MVPListing).where(
                MVPListing.provider_id == prof.id,
                MVPListing.title.in_(titles),
            )
        )
    )
    return user, prof, listings


def rollback_unpublish(
    db: Session,
    *,
    provider_email: str | None = None,
    receipt_path: Path | None = None,
) -> dict[str, Any]:
    user, prof, listings = _target_scope(db, provider_email=provider_email, receipt_path=receipt_path)
    if user is None or prof is None or not listings:
        raise RuntimeError("Target FINAL-DEMO provider or listings not found.")
    now_dt = datetime.now(UTC).replace(tzinfo=None)
    count = 0
    for item in listings:
        if item.is_active:
            item.is_active = False
            item.updated_at = now_dt
            count += 1
    user.is_active = False
    user.updated_at = now_dt
    return {"mode": "unpublish", "unpublished_count": count, "total_target_listings": len(listings)}


def rollback_full(
    db: Session,
    *,
    provider_email: str | None = None,
    receipt_path: Path | None = None,
) -> dict[str, Any]:
    user, prof, listings = _target_scope(db, provider_email=provider_email, receipt_path=receipt_path)
    if user is None or prof is None:
        raise RuntimeError("Target FINAL-DEMO provider not found.")
    listing_ids = [item.id for item in listings]
    if not listing_ids:
        raise RuntimeError("No target FINAL-DEMO listings found for full rollback.")

    active_bookings = db.execute(
        text(
            "SELECT COUNT(1) FROM bookings WHERE listing_id IN ("
            + ",".join(str(i) for i in listing_ids)
            + ") AND status IN ('pending', 'confirmed')"
        )
    ).scalar()
    if active_bookings:
        raise RuntimeError(f"Aborting full rollback: {active_bookings} active pending/confirmed bookings exist.")

    visitor = db.scalar(select(MVPUser).where(MVPUser.email == ARTISAN_VISITOR_EMAIL))
    allowed_travelers = {visitor.id} if visitor else set()
    ext_bookings = [
        b
        for b in db.scalars(select(MVPBooking).where(MVPBooking.listing_id.in_(listing_ids)))
        if b.traveler_id not in allowed_travelers
    ]
    if ext_bookings:
        raise RuntimeError(f"Aborting full rollback: {len(ext_bookings)} external traveler bookings exist.")

    b_ids = [b.id for b in db.scalars(select(MVPBooking).where(MVPBooking.listing_id.in_(listing_ids)))]
    if b_ids:
        db.execute(delete(MVPBookingStatusHistory).where(MVPBookingStatusHistory.booking_id.in_(b_ids)))
        db.execute(delete(MVPBookingAllocation).where(MVPBookingAllocation.booking_id.in_(b_ids)))
        db.execute(delete(MVPBooking).where(MVPBooking.id.in_(b_ids)))

    db.execute(delete(ArtisanListingSettings).where(ArtisanListingSettings.listing_id.in_(listing_ids)))
    db.execute(delete(MVPAvailabilitySlot).where(MVPAvailabilitySlot.listing_id.in_(listing_ids)))
    db.execute(delete(MVPInventoryUnit).where(MVPInventoryUnit.listing_id.in_(listing_ids)))
    db.execute(delete(MVPListingMedia).where(MVPListingMedia.listing_id.in_(listing_ids)))
    db.execute(delete(MVPListingVerification).where(MVPListingVerification.listing_id.in_(listing_ids)))

    wallet = db.scalar(select(ProviderWallet).where(ProviderWallet.provider_id == prof.id))
    if wallet is not None:
        db.execute(delete(WalletTransaction).where(WalletTransaction.wallet_id == wallet.id))
        db.execute(delete(ProviderWallet).where(ProviderWallet.id == wallet.id))

    del_res = db.execute(delete(MVPListing).where(MVPListing.id.in_(listing_ids)))
    if del_res.rowcount != len(listing_ids):
        raise RuntimeError(f"Unexpected deleted listing count: {del_res.rowcount} != {len(listing_ids)}")

    db.execute(delete(MVPProviderProfile).where(MVPProviderProfile.id == prof.id))
    db.execute(delete(MVPUser).where(MVPUser.id == user.id))
    if visitor is not None:
        db.execute(delete(MVPUser).where(MVPUser.id == visitor.id))

    return {"mode": "full", "deleted_listings": len(listing_ids), "deleted_provider_id": prof.id}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rollback Final Demo Provider & Listings.")
    parser.add_argument("--mode", choices=["unpublish", "full"], default="unpublish")
    parser.add_argument("--apply", action="store_true", help="Persist rollback (default is dry-run).")
    parser.add_argument("--allow-test-db", action="store_true", help="Allow isolated test DBs.")
    parser.add_argument("--email", default="", help="Provider account email (or resolved from receipt).")
    parser.add_argument("--email-env", default="", help="Env var holding provider email.")
    parser.add_argument("--receipt", default=str(DEFAULT_RECEIPT_PATH), help="Receipt JSON path.")
    args = parser.parse_args(argv)

    email_arg = args.email or (os.environ.get(args.email_env, "") if args.email_env else "")
    receipt_path = Path(args.receipt)

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    with engine.connect() as conn:
        srv, db_name = verify_target(conn, allow_test_db=args.allow_test_db)
        with Session(bind=conn) as db:
            user, prof, listings = _target_scope(
                db, provider_email=email_arg or None, receipt_path=receipt_path
            )
            if not args.apply:
                print(
                    json.dumps(
                        {
                            "mode": f"DRY_RUN_{args.mode.upper()}",
                            "server": srv,
                            "database": db_name,
                            "provider_found": prof is not None,
                            "target_listings_found": len(listings),
                            "changes_persisted": False,
                        },
                        indent=2,
                    )
                )
                return 0

    with engine.execution_options(isolation_level="SERIALIZABLE").begin() as conn:
        verify_target(conn, allow_test_db=args.allow_test_db)
        with Session(bind=conn) as db:
            res = (
                rollback_unpublish(db, provider_email=email_arg or None, receipt_path=receipt_path)
                if args.mode == "unpublish"
                else rollback_full(db, provider_email=email_arg or None, receipt_path=receipt_path)
            )
    print(json.dumps({"status": "APPLIED", **res}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
