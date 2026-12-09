"""Isolated in-memory tests for Artisan Visit Modes, Free Appointments, Paid Listing Subscriptions, and Reviews."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.mvp_security import create_mvp_access_token
from app.database.mvp_session import get_mvp_db
from app.main_mvp import create_mvp_app
from app.models.mvp import (
    ArtisanListingSettings,
    MVPAvailabilitySlot,
    MVPBase,
    MVPBooking,
    MVPListing,
    MVPListingVerification,
    MVPProviderProfile,
    MVPSchemaVersion,
    MVPUser,
)
from app.models.mvp_wallet import ProviderWallet


@pytest.fixture()
def client_and_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'artisan.sqlite'}")
    MVPBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    app = create_mvp_app()

    db = SessionLocal()

    # Schema ledger entries so verification.require_schema passes
    for ver in ("1.0.4", "1.0.8", "1.0.11"):
        db.add(
            MVPSchemaVersion(
                version=ver,
                artifact_name=f"{ver}.sql",
                sha256="0" * 64,
                applied_by="pytest",
            )
        )

    traveler = MVPUser(
        id=1,
        email="traveler@test.lk",
        hashed_password="x",
        full_name="Test Traveler",
        role="traveler",
        is_active=True,
    )
    traveler2 = MVPUser(
        id=2,
        email="traveler2@test.lk",
        hashed_password="x",
        full_name="Second Traveler",
        role="traveler",
        is_active=True,
    )
    provider_user = MVPUser(
        id=10,
        email="artisan@test.lk",
        hashed_password="x",
        full_name="Artisan Owner",
        role="provider",
        is_active=True,
    )
    admin_user = MVPUser(
        id=99,
        email="admin@test.lk",
        hashed_password="x",
        full_name="Admin User",
        role="admin",
        is_active=True,
    )
    db.add_all([traveler, traveler2, provider_user, admin_user])
    db.flush()

    provider = MVPProviderProfile(
        id=100,
        user_id=provider_user.id,
        business_name="Kandy Clay Guild",
        district="Kandy",
        phone="+94771234567",
        verification_status="approved",
    )
    db.add(provider)
    db.flush()

    listing = MVPListing(
        id=200,
        provider_id=provider.id,
        category="artisan",
        title="Kandy Heritage Pottery",
        description="Handcrafted pottery workshop",
        district="Kandy",
        locality="Peradeniya",
        price=Decimal("0.00"),
        currency="LKR",
        approval_status="approved",
        is_active=True,
    )
    db.add(listing)
    db.flush()

    db.add(
        MVPListingVerification(
            listing_id=listing.id,
            details=json.dumps(
                {
                    "artisan": {
                        "craft_category": "Pottery & Ceramics",
                        "business_type": "Artisan Workshop",
                    }
                }
            ),
        )
    )
    db.add(
        ArtisanListingSettings(
            listing_id=listing.id,
            visit_mode="appointment",
            trial_started_at=datetime.now(timezone.utc).replace(tzinfo=None),
            trial_expires_at=(datetime.now(timezone.utc) + timedelta(days=30)).replace(tzinfo=None),
            trial_appointments_completed=0,
        )
    )
    db.add(ProviderWallet(provider_id=provider.id, balance=Decimal("600.00"), free_bookings_used=0))
    db.commit()

    def override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_mvp_db] = override_db
    with TestClient(app) as c:
        yield c, db, {
            "traveler": create_mvp_access_token(traveler.id, traveler.email, traveler.role),
            "traveler2": create_mvp_access_token(traveler2.id, traveler2.email, traveler2.role),
            "provider": create_mvp_access_token(provider_user.id, provider_user.email, provider_user.role),
            "admin": create_mvp_access_token(admin_user.id, admin_user.email, admin_user.role),
        }
    app.dependency_overrides.clear()
    db.close()
    engine.dispose()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_visit_modes_slots_free_appointment_and_lifecycle(client_and_db):
    c, db, tokens = client_and_db

    # 1. Configure visit settings (both mode + opening hours)
    r = c.put(
        "/api/v1/provider/listings/200/visit-settings",
        headers=_auth(tokens["provider"]),
        json={
            "visit_mode": "both",
            "opening_days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
            "opening_time": "09:00",
            "closing_time": "17:00",
            "visitor_instructions": "Ring bell at gate",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["visit_mode"] == "both"
    assert r.json()["opening_days"] == ["Mon", "Tue", "Wed", "Thu", "Fri"]

    # 2. Create future slot
    future_date = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%d")
    r = c.post(
        "/api/v1/provider/listings/200/slots",
        headers=_auth(tokens["provider"]),
        json={
            "slot_date": future_date,
            "start_time": "10:00:00",
            "end_time": "11:30:00",
            "max_visitors": 4,
            "is_open": True,
        },
    )
    assert r.status_code == 201, r.text
    slot_id = r.json()["id"]

    # 3. Past slot rejected
    past_date = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    r_past = c.post(
        "/api/v1/provider/listings/200/slots",
        headers=_auth(tokens["provider"]),
        json={
            "slot_date": past_date,
            "start_time": "10:00:00",
            "end_time": "11:00:00",
            "max_visitors": 4,
        },
    )
    assert r_past.status_code == 422

    # 4. Public slots & capacity validation
    pub_slots = c.get("/api/v1/artisan-listings/200/slots").json()
    assert len(pub_slots) == 1
    assert pub_slots[0]["remaining_visitors"] == 4

    # 5. Traveler books free LKR 0 appointment
    r_book = c.post(
        "/api/v1/artisan-listings/200/appointments",
        headers=_auth(tokens["traveler"]),
        json={"slot_id": slot_id, "visitor_count": 3},
    )
    assert r_book.status_code == 201, r_book.text
    booking = r_book.json()
    assert Decimal(str(booking["total_amount"])) == Decimal("0.00")
    assert booking["status"] == "pending"
    assert booking["booking_reference"] == f"ART-{booking['id']}"

    # 6. Duplicate booking by same traveler on same slot prevented
    r_dup = c.post(
        "/api/v1/artisan-listings/200/appointments",
        headers=_auth(tokens["traveler"]),
        json={"slot_id": slot_id, "visitor_count": 1},
    )
    assert r_dup.status_code == 409

    # 7. Overbooking prevented (remaining is 1, requesting 2)
    r_over = c.post(
        "/api/v1/artisan-listings/200/appointments",
        headers=_auth(tokens["traveler2"]),
        json={"slot_id": slot_id, "visitor_count": 2},
    )
    assert r_over.status_code == 409

    # 8. Slot with existing booking cannot be deleted
    r_del = c.delete(
        f"/api/v1/provider/listings/200/slots/{slot_id}",
        headers=_auth(tokens["provider"]),
    )
    assert r_del.status_code == 409

    # 9. Provider accepts -> cannot complete before scheduled end time
    r_conf = c.patch(
        f"/api/v1/bookings/{booking['id']}/status",
        headers=_auth(tokens["provider"]),
        json={"to_status": "confirmed"},
    )
    assert r_conf.status_code == 200
    assert r_conf.json()["status"] == "confirmed"

    r_early = c.patch(
        f"/api/v1/bookings/{booking['id']}/status",
        headers=_auth(tokens["provider"]),
        json={"to_status": "completed"},
    )
    assert r_early.status_code == 422

    # Move booking ends_at to past to simulate scheduled end time reached
    b_row = db.get(MVPBooking, booking["id"])
    b_row.starts_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)
    b_row.ends_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=5)
    db.commit()

    r_comp = c.patch(
        f"/api/v1/bookings/{booking['id']}/status",
        headers=_auth(tokens["provider"]),
        json={"to_status": "completed"},
    )
    assert r_comp.status_code == 200
    assert r_comp.json()["status"] == "completed"

    # 10. Completed appointment allows verified Rating & Review
    r_rev = c.post(
        f"/api/v1/bookings/{booking['id']}/review",
        headers=_auth(tokens["traveler"]),
        json={"rating": 5, "comment": "Amazing pottery workshop!"},
    )
    assert r_rev.status_code == 201, r_rev.text

    detail = c.get("/api/v1/artisan-listings/200").json()
    assert detail["total_reviews"] == 1
    assert detail["average_rating"] == 5.0

    # 11. Walk-in only blocks appointments
    c.put(
        "/api/v1/provider/listings/200/visit-settings",
        headers=_auth(tokens["provider"]),
        json={"visit_mode": "walk_in"},
    )
    r_walkin_book = c.post(
        "/api/v1/artisan-listings/200/appointments",
        headers=_auth(tokens["traveler2"]),
        json={"slot_id": slot_id, "visitor_count": 1},
    )
    assert r_walkin_book.status_code == 422


def test_trial_exhaustion_expiry_subscription_and_guards(client_and_db):
    c, db, tokens = client_and_db

    # Exhaust 3 completed appointments in appointment mode
    settings = db.get(ArtisanListingSettings, 200)
    settings.visit_mode = "appointment"
    settings.trial_appointments_completed = 3
    db.commit()

    # 1. Expired listing is hidden from public discovery & details
    disc = c.get("/api/v1/artisan-listings").json()
    assert disc["total"] == 0
    assert c.get("/api/v1/artisan-listings/200").status_code == 404

    # 2. Provider subscription status shows payment_required = True
    sub = c.get("/api/v1/provider/listings/200/subscription", headers=_auth(tokens["provider"])).json()
    assert sub["trial_status"] == "exhausted"
    assert sub["payment_required"] is True
    assert Decimal(str(sub["wallet_balance"])) == Decimal("600.00")

    # 3. Switching visit mode to walk_in with expired trial_expires_at cannot reset trial
    settings.trial_expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
    db.commit()
    c.put(
        "/api/v1/provider/listings/200/visit-settings",
        headers=_auth(tokens["provider"]),
        json={"visit_mode": "walk_in"},
    )
    assert c.get("/api/v1/artisan-listings/200").status_code == 404

    # 4. Payment requires explicit confirmation
    req_key = str(uuid4())
    r_noconf = c.post(
        "/api/v1/provider/listings/200/subscription/pay",
        headers=_auth(tokens["provider"]),
        json={"confirm_payment": False, "request_key": req_key},
    )
    assert r_noconf.status_code == 422

    # 5. Pay LKR 500 -> deducts wallet, restores publication, prevents duplicate request_key deduction
    r_pay = c.post(
        "/api/v1/provider/listings/200/subscription/pay",
        headers=_auth(tokens["provider"]),
        json={"confirm_payment": True, "request_key": req_key},
    )
    assert r_pay.status_code == 200, r_pay.text
    pay_data = r_pay.json()
    assert pay_data["subscription_status"] == "active"
    assert Decimal(str(pay_data["wallet_balance"])) == Decimal("100.00")
    assert pay_data["is_publicly_eligible"] is True

    # Idempotent retry with same request_key does not double-charge
    r_dup_pay = c.post(
        "/api/v1/provider/listings/200/subscription/pay",
        headers=_auth(tokens["provider"]),
        json={"confirm_payment": True, "request_key": req_key},
    )
    assert r_dup_pay.status_code == 200
    assert Decimal(str(r_dup_pay.json()["wallet_balance"])) == Decimal("100.00")

    # Public discovery restored
    assert c.get("/api/v1/artisan-listings/200").status_code == 200

    # 6. Insufficient balance on second payment (100 < 500)
    r_insuff = c.post(
        "/api/v1/provider/listings/200/subscription/pay",
        headers=_auth(tokens["provider"]),
        json={"confirm_payment": True, "request_key": str(uuid4())},
    )
    assert r_insuff.status_code == 409

    # 7. Top up wallet and verify early renewal extends existing expiry date
    prev_expiry = datetime.fromisoformat(pay_data["subscription_expires_at"].replace("Z", "+00:00"))
    wallet = db.query(ProviderWallet).filter_by(provider_id=100).first()
    wallet.balance = Decimal("500.00")
    db.commit()

    r_renew = c.post(
        "/api/v1/provider/listings/200/subscription/pay",
        headers=_auth(tokens["provider"]),
        json={"confirm_payment": True, "request_key": str(uuid4())},
    )
    assert r_renew.status_code == 200
    new_expiry = datetime.fromisoformat(r_renew.json()["subscription_expires_at"].replace("Z", "+00:00"))
    assert (new_expiry - prev_expiry).days >= 29

    # 8. Admin suspension cannot be bypassed by active subscription
    listing = db.get(MVPListing, 200)
    listing.approval_status = "suspended"
    listing.is_active = False
    db.commit()
    assert c.get("/api/v1/artisan-listings/200").status_code == 404

    # 9. Existing Homestay/other commission allowance untouched
    assert wallet.free_bookings_used == 0
