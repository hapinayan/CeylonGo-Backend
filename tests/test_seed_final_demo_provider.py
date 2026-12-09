from datetime import date, datetime, time, timedelta
from decimal import Decimal
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import mvp  # noqa: F401
from app.models import mvp_wallet  # noqa: F401
from app.models.mvp import ArtisanListingSettings, MVPBooking, MVPListing, MVPProviderProfile, MVPUser
from app.models.mvp_wallet import ProviderWallet, WalletTransaction
from app.schemas.mvp_homestay import StayDates
from app.services import mvp_artisan_subscription, mvp_booking_email, mvp_homestay
from app.services.mvp_homestay import SRI_LANKA
from scripts import rollback_final_demo_provider as rb
from scripts import seed_final_demo_provider as seeder

TEST_PROVIDER_EMAIL = "provider.test@example.invalid"


def _sqlite_session(tmp_path: Path):
    db_file = tmp_path / "isolated_final_demo.db"
    engine = create_engine(f"sqlite:///{db_file}")
    MVPUser.metadata.create_all(engine)
    return engine


def test_dataset_completeness_and_media():
    seeder.validate_dataset()
    assert len(seeder.DATASET) == 30
    assert len({s.title for s in seeder.DATASET}) == 30


def test_seed_idempotent_wallet_artisan_and_rollback(tmp_path: Path, monkeypatch):
    engine = _sqlite_session(tmp_path)
    upload_dir = tmp_path / "uploads"
    receipt = tmp_path / "receipt.json"
    monkeypatch.setenv("PROVIDER_UPLOAD_DIR", str(upload_dir))

    with Session(engine) as db:
        res1 = seeder.seed_database(
            db,
            provider_email=TEST_PROVIDER_EMAIL,
            password_plain="StrongDemoPass!123",
            upload_dir=upload_dir,
            receipt_path=receipt,
            base_day=date.today() + timedelta(days=2),
        )
        db.commit()

        assert res1["created_provider"] is True
        assert res1["created_listings_count"] == 30
        assert res1["total_dataset_listings"] == 30
        assert res1["funded_now"] is True
        assert res1["wallet_balance"] == "4500.00"
        assert receipt.is_file()

        # Verify wallet transaction reconciliation (5000 topup - 500 artisan subscription = 4500)
        wallet = db.scalar(select(ProviderWallet))
        assert wallet.balance == Decimal("4500.00")
        txs = list(db.scalars(select(WalletTransaction).where(WalletTransaction.wallet_id == wallet.id)))
        assert len(txs) == 2

        # Verify Homestay continuous slots allow default multi-night stays (today+1 to today+3 SL midnight -> UTC)
        hs = db.scalar(select(MVPListing).where(MVPListing.category == "homestay").order_by(MVPListing.id))
        sl_today = datetime.now(SRI_LANKA).date()
        w_start, w_end = mvp_homestay.stay_window(
            StayDates(check_in=sl_today + timedelta(days=1), check_out=sl_today + timedelta(days=3))
        )
        hs_rooms = mvp_homestay.available_rooms(db, hs.id, w_start, w_end, 2)
        assert len(hs_rooms) == 2

        # Verify all 5 Artisan demonstration states
        artisans = list(db.scalars(select(MVPListing).where(MVPListing.category == "artisan").order_by(MVPListing.id)))
        assert len(artisans) == 5
        states = [db.scalar(select(ArtisanListingSettings).where(ArtisanListingSettings.listing_id == a.id)) for a in artisans]
        assert [s.visit_mode for s in states] == ["appointment", "walk_in", "both", "appointment", "both"]
        assert states[4].subscription_expires_at is not None
        assert states[3].trial_appointments_completed == 2
        artisan_bookings = list(
            db.scalars(select(MVPBooking).where(MVPBooking.listing_id == artisans[3].id))
        )
        assert len(artisan_bookings) == 2
        assert all(b.status == "completed" and b.total_amount == Decimal("0.00") for b in artisan_bookings)

        # Verify email notification message builder compatibility without sending
        msg = mvp_booking_email.build_message(
            TEST_PROVIDER_EMAIL,
            "New Artisan Appointment",
            "Appointment confirmation preview.",
            [("Fee", "LKR 0.00")],
            "View Bookings",
            "FRONTEND_PROVIDER_BOOKINGS_URL",
        )
        assert msg["To"] == TEST_PROVIDER_EMAIL

        # Idempotent second run creates 0 duplicates and 0 duplicate wallet top-ups
        res2 = seeder.seed_database(
            db,
            provider_email=TEST_PROVIDER_EMAIL,
            password_plain="StrongDemoPass!123",
            upload_dir=upload_dir,
            receipt_path=receipt,
            base_day=date.today() + timedelta(days=2),
        )
        db.commit()
        assert res2["created_provider"] is False
        assert res2["created_listings_count"] == 0
        assert res2["funded_now"] is False
        assert res2["wallet_balance"] == "4500.00"
        assert db.query(MVPListing).count() == 30

        # Safe unpublish rollback (via receipt)
        unpub = rb.rollback_unpublish(db, receipt_path=receipt)
        db.commit()
        assert unpub["unpublished_count"] == 30
        assert db.query(MVPListing).filter(MVPListing.is_active.is_(True)).count() == 0
        # Historical bookings & wallet transactions preserved
        assert db.query(MVPBooking).count() == 2
        assert db.query(WalletTransaction).count() == 2

        # Full rollback succeeds when no external bookings exist
        full = rb.rollback_full(db, provider_email=TEST_PROVIDER_EMAIL)
        db.commit()
        assert full["deleted_listings"] == 30
        assert db.query(MVPListing).count() == 0
        assert db.query(MVPProviderProfile).count() == 0


def test_consistency_guard_aborts_on_mismatched_provider(tmp_path: Path, monkeypatch):
    engine = _sqlite_session(tmp_path)
    upload_dir = tmp_path / "uploads"
    receipt = tmp_path / "receipt.json"
    monkeypatch.setenv("PROVIDER_UPLOAD_DIR", str(upload_dir))

    with Session(engine) as db:
        db.add(
            MVPUser(
                email=TEST_PROVIDER_EMAIL,
                full_name="Other",
                role="traveler",
                hashed_password="x",
                is_active=True,
            )
        )
        db.commit()
        with pytest.raises(RuntimeError, match="role 'traveler'"):
            seeder.seed_database(
                db,
                provider_email=TEST_PROVIDER_EMAIL,
                password_plain="StrongDemoPass!123",
                upload_dir=upload_dir,
                receipt_path=receipt,
            )
