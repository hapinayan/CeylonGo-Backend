"""Isolated SQLite tests covering all 15 Homestay continuous-slot booking scenarios."""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models import mvp  # noqa: F401
from app.models import mvp_wallet  # noqa: F401
from app.models.mvp import (
    MVPAvailabilitySlot,
    MVPBooking,
    MVPInventoryUnit,
    MVPListing,
    MVPProviderProfile,
    MVPUser,
)
from app.services import mvp_booking_email, mvp_homestay, mvp_listing_verification as lv
from app.services.mvp_homestay import SRI_LANKA, utc_naive


def _setup_homestay(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(mvp_booking_email, "booking_committed", lambda *a, **kw: None)
    engine = create_engine(f"sqlite:///{tmp_path / 'hs_lifecycle.db'}")
    MVPUser.metadata.create_all(engine)

    sl_today = datetime.now(SRI_LANKA).date()
    slot_start = utc_naive(datetime.combine(sl_today + timedelta(days=1), time(0, 0), SRI_LANKA))
    slot_end = utc_naive(datetime.combine(sl_today + timedelta(days=32), time(23, 59), SRI_LANKA))

    with Session(engine) as db:
        prov_u = MVPUser(
            email="hs.prov@example.invalid",
            full_name="HS Demo",
            role="provider",
            hashed_password=hash_password("Pass123!Strong"),
            is_active=True,
        )
        trav_u = MVPUser(
            email="hs.trav@example.invalid",
            full_name="HS Traveler",
            role="traveler",
            hashed_password=hash_password("Pass123!Strong"),
            is_active=True,
        )
        db.add_all([prov_u, trav_u])
        db.flush()

        prof = MVPProviderProfile(
            user_id=prov_u.id,
            business_name="CeylonGo Demo Services",
            phone="+94770000001",
            district="Galle",
            verification_status="approved",
        )
        db.add(prof)
        db.flush()

        listing = MVPListing(
            provider_id=prof.id,
            category="homestay",
            title="Galle Fort Courtyard Villa",
            description="Restored colonial courtyard homestay.",
            district="Galle",
            locality="Galle Fort",
            latitude=Decimal("6.030000"),
            longitude=Decimal("80.217000"),
            price=Decimal("14500.00"),
            currency="LKR",
            approval_status="approved",
            is_active=True,
        )
        db.add(listing)
        db.flush()

        room2 = MVPInventoryUnit(
            listing_id=listing.id, provider_id=prof.id, label="Deluxe Room 1", capacity=2, is_active=True
        )
        room4 = MVPInventoryUnit(
            listing_id=listing.id, provider_id=prof.id, label="Suite 2", capacity=4, is_active=True
        )
        db.add_all([room2, room4])
        db.flush()

        s2 = MVPAvailabilitySlot(
            listing_id=listing.id, unit_id=room2.id, starts_at=slot_start, ends_at=slot_end, capacity=2, is_open=True
        )
        s4 = MVPAvailabilitySlot(
            listing_id=listing.id, unit_id=room4.id, starts_at=slot_start, ends_at=slot_end, capacity=4, is_open=True
        )
        db.add_all([s2, s4])
        db.commit()
        return engine, listing.id, trav_u.id, prov_u.id, room2.id, room4.id, sl_today


def _window(d1, d2):
    return datetime.combine(d1, time(14, 0)), datetime.combine(d2, time(11, 0))


def test_homestay_15_lifecycle_scenarios(tmp_path: Path, monkeypatch):
    engine, lid, tid, pid, r2, r4, sl_today = _setup_homestay(tmp_path, monkeypatch)
    d1 = sl_today + timedelta(days=1)  # Default website check-in (today + 1)

    with Session(engine) as db:
        trav = db.get(MVPUser, tid)
        prov = db.get(MVPUser, pid)

        # 14. Default website booking dates (today+1 to today+3) are bookable
        s_def, e_def = _window(d1, d1 + timedelta(days=2))
        avail_def = mvp_homestay.available_rooms(db, lid, s_def, e_def, 2)
        assert set(avail_def.keys()) == {r2, r4}

        # 1. One-night booking & 4. Two guests in room with capacity 2
        b1 = mvp_homestay.book(db, trav, lid, *_window(d1, d1 + timedelta(days=1)), 2, str(uuid4()), room_id=r2)
        assert b1.status == "pending" and b1.total_amount == Decimal("14500.00")

        # 8. Reject overlapping reservation for same room (r2)
        with pytest.raises(HTTPException) as exc_ov:
            mvp_homestay.book(db, trav, lid, *_window(d1, d1 + timedelta(days=1)), 2, str(uuid4()), room_id=r2)
        assert exc_ov.value.status_code == 409

        # 9. Independent booking for different room unit (r4) on same dates & 5. Four guests in capacity 4
        b2 = mvp_homestay.book(db, trav, lid, *_window(d1, d1 + timedelta(days=2)), 4, str(uuid4()), room_id=r4)
        assert b2.status == "pending" and b2.quantity == 4

        # 2. Two-night booking & 10. Non-overlapping reservation on same room (r2)
        b3 = mvp_homestay.book(
            db, trav, lid, *_window(d1 + timedelta(days=1), d1 + timedelta(days=3)), 2, str(uuid4()), room_id=r2
        )
        assert b3.status == "pending"

        # 12. Boundary check-in/check-out handling: back-to-back check-in on d1+3 after d1+3 check-out
        b4 = mvp_homestay.book(
            db, trav, lid, *_window(d1 + timedelta(days=3), d1 + timedelta(days=8)), 2, str(uuid4()), room_id=r2
        )
        # 3. Multi-night booking (5 nights)
        assert b4.total_amount == Decimal("14500.00") * 5

        # 6. Reject when guest count exceeds room capacity (5 guests > max 4)
        with pytest.raises(HTTPException) as exc_cap:
            mvp_homestay.book(db, trav, lid, *_window(d1 + timedelta(days=10), d1 + timedelta(days=11)), 5, str(uuid4()))
        assert exc_cap.value.status_code == 409

        # 7. Reject unavailable dates (past date & beyond 32-day slot window)
        with pytest.raises(HTTPException):
            mvp_homestay.book(db, trav, lid, *_window(sl_today - timedelta(days=1), sl_today), 2, str(uuid4()))
        with pytest.raises(HTTPException) as exc_far:
            mvp_homestay.book(db, trav, lid, *_window(sl_today + timedelta(days=40), sl_today + timedelta(days=42)), 2, str(uuid4()))
        assert exc_far.value.status_code == 409

        # 13. Duplicate request_key idempotency & mismatched payload rejection (409)
        rk = str(uuid4())
        b5 = mvp_homestay.book(db, trav, lid, *_window(d1 + timedelta(days=15), d1 + timedelta(days=16)), 2, rk, room_id=r2)
        b5_dup = mvp_homestay.book(db, trav, lid, *_window(d1 + timedelta(days=15), d1 + timedelta(days=16)), 2, rk, room_id=r2)
        assert b5_dup.id == b5.id
        with pytest.raises(HTTPException) as exc_rk:
            mvp_homestay.book(db, trav, lid, *_window(d1 + timedelta(days=15), d1 + timedelta(days=17)), 2, rk, room_id=r2)
        assert exc_rk.value.status_code == 409

        # 11. Cancellation & availability restoration (release allocation & verify r2 re-bookable)
        b5.status = "cancelled"
        for alloc in b5.allocations:
            alloc.released_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
        avail_after_cancel = mvp_homestay.available_rooms(db, lid, *_window(d1 + timedelta(days=15), d1 + timedelta(days=16)), 2, r2)
        assert r2 in avail_after_cancel

        # 15. Booking acceptance & preservation of existing booking rules (validate_confirmation succeeds)
        mvp_homestay.validate_confirmation(db, b1, lock=False)
        b1.status = "confirmed"
        db.commit()
        assert db.scalar(select(MVPBooking).where(MVPBooking.id == b1.id)).status == "confirmed"
