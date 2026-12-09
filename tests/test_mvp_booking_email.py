"""Focused booking notification tests using isolated SQLite and mock SMTP."""

import smtplib
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError

from app.core import email
from app.database.mvp_session import get_mvp_db
from app.models.mvp import ArtisanListingSettings, MVPBooking
from app.services import mvp_booking_email as notices
from tests.test_artisan_visit_and_subscription import client_and_db
from tests.test_mvp_activities import activity
from tests.test_mvp_activities import test_activity_booking_payment_and_cancellation as activity_path
from tests.test_mvp_homestays import homestay
from tests.test_mvp_listing_management import managed
from tests.test_mvp_listing_management import test_mvp_guide_packages_booking_payment_and_wishlist as guide_path
from tests.test_mvp_planner import catalog_data
from tests.test_mvp_planner import test_booking_confirmation_stale_price_idempotency_and_shared_payment as planner_path
from tests.test_mvp_rentals import publish_rental


@pytest.fixture
def smtp(monkeypatch):
    connection = MagicMock()
    connection.return_value.__enter__.return_value.send_message.return_value = {}
    monkeypatch.setattr(smtplib, "SMTP", connection)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.setenv("SMTP_USERNAME", "booking@example.test")
    monkeypatch.setenv("SMTP_PASSWORD", "fixture-secret")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "booking@example.test")
    monkeypatch.setenv("FRONTEND_PROVIDER_BOOKINGS_URL", "https://example.test/provider/bookings")
    monkeypatch.setenv("FRONTEND_ARTISAN_LISTINGS_URL", "https://example.test/provider/listings")
    monkeypatch.setenv("FRONTEND_TRAVELER_BOOKINGS_URL", "https://example.test/my-bookings")
    monkeypatch.setattr(notices, "_seen_expiries", set())

    def inline(function, message):
        function(message)

    monkeypatch.setattr(notices._pool, "submit", inline)
    return connection.return_value.__enter__.return_value


def messages(smtp):
    return [call.args[0] for call in smtp.send_message.call_args_list]


@pytest.mark.parametrize("ending", ["cancelled", "completed", "rejected"])
def test_homestay_booking_email_lifecycle(homestay, smtp, ending):
    client, listing, _, room, dates, provider, traveler, _ = homestay
    path = f"/api/v1/homestays/{listing}/bookings"
    payload = {**dates, "room_id": room, "request_key": str(uuid4())}
    response = client.post(path, headers=traveler, json=payload)
    assert response.status_code == 201, response.text
    booking = response.json()["id"]
    assert client.post(path, headers=traveler, json=payload).json()["id"] == booking
    request, provider_request = messages(smtp)
    assert str(request["To"]) == "traveler1@example.com"
    assert str(provider_request["To"]) == "provider0@example.com"
    assert "Room type: Double" in request.get_body(("plain",)).get_content()
    assert "Check-in" in request.get_body(("html",)).get_content()
    assert "Review this request in the provider portal" in str(provider_request)

    url = f"/api/v1/bookings/{booking}/status"
    if ending == "rejected":
        rejected = {"to_status": ending, "reason": "Unavailable <this week>"}
        assert client.patch(url, headers=provider, json=rejected).status_code == 200
        assert client.patch(url, headers=provider, json=rejected).status_code == 400
        assert len(messages(smtp)) == 3
        content = messages(smtp)[-1].get_body(("html",)).get_content()
        assert "Unavailable &lt;this week&gt;" in content
        return

    payment_url = "/api/v1/payments/simulate"
    payment = {"booking_id": booking, "request_key": str(uuid4()), "simulate_outcome": "success"}
    assert client.post(payment_url, headers=traveler, json=payment).status_code == 200
    assert client.post(payment_url, headers=traveler, json=payment).status_code == 200
    receipt = messages(smtp)[-1].get_body(("plain",)).get_content()
    assert len(messages(smtp)) == 3
    assert "No money was charged or transferred" in receipt and "Payment reference" in receipt
    confirm = {"to_status": "confirmed"}
    confirmed = client.patch(url, headers=provider, json=confirm)
    assert confirmed.status_code == 200, confirmed.text
    assert client.patch(url, headers=provider, json=confirm).status_code == 400
    assert [msg["Subject"] for msg in messages(smtp)[-2:]] == [
        "CeylonGo | Booking confirmed", "CeylonGo | Booking confirmation receipt",
    ]
    changed = client.patch(url, headers=provider, json={"to_status": ending})
    assert changed.status_code == 200, changed.text
    if ending == "completed":
        assert len(messages(smtp)) == 6
        assert "Rate and review" in messages(smtp)[-1].get_body(("plain",)).get_content()
    else:
        assert len(messages(smtp)) == 7
        assert "No funds were charged" in messages(smtp)[-1].get_body(("plain",)).get_content()


def test_smtp_failure_keeps_booking_committed(homestay, smtp, caplog):
    client, listing, _, room, dates, _, traveler, _ = homestay
    smtp.send_message.side_effect = smtplib.SMTPServerDisconnected("private smtp detail")
    url = f"/api/v1/homestays/{listing}/bookings"
    payload = {**dates, "room_id": room, "request_key": str(uuid4())}
    response = client.post(url, headers=traveler, json=payload)
    assert response.status_code == 201, response.text
    assert client.post(url, headers=traveler, json=payload).json()["id"] == response.json()["id"]
    assert smtp.send_message.call_count == 2
    assert "SMTP delivery failed (SMTPServerDisconnected)" in caplog.text
    assert "private smtp detail" not in caplog.text


def test_artisan_appointment_and_listing_emails(client_and_db, smtp, monkeypatch):
    client, db, tokens = client_and_db
    provider = {"Authorization": f"Bearer {tokens['provider']}"}
    traveler = {"Authorization": f"Bearer {tokens['traveler']}"}
    root = "/api/v1/provider/listings/200"
    settings = db.get(ArtisanListingSettings, 200)
    settings.trial_appointments_completed = 2
    settings.visitor_instructions = "Use the <blue> door"
    db.commit()
    tomorrow = (datetime.now(UTC) + timedelta(days=2)).date().isoformat()
    slot = client.post(root + "/slots", headers=provider, json={
        "slot_date": tomorrow, "start_time": "10:00", "end_time": "11:00", "max_visitors": 4,
    })
    assert slot.status_code == 201, slot.text
    appointment = {"slot_id": slot.json()["id"], "visitor_count": 3, "request_key": str(uuid4())}
    url = "/api/v1/artisan-listings/200/appointments"
    booked = client.post(url, headers=traveler, json=appointment)
    assert booked.status_code == 201, booked.text
    assert client.post(url, headers=traveler, json=appointment).status_code == 201
    assert len(messages(smtp)) == 2
    html = messages(smtp)[0].get_body(("html",)).get_content()
    assert "Kandy Clay Guild" in html and "Use the &lt;blue&gt; door" in html
    assert "Free appointment" in html and "Payment status" not in html
    booking = booked.json()["id"]
    status_url = f"/api/v1/bookings/{booking}/status"
    assert client.patch(status_url, headers=provider, json={"to_status": "confirmed"}).status_code == 200
    row = db.get(MVPBooking, booking)
    row.starts_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=2)
    row.ends_at = row.starts_at + timedelta(hours=1)
    db.commit()
    assert client.patch(status_url, headers=provider, json={"to_status": "completed"}).status_code == 200
    assert messages(smtp)[-1]["Subject"] == "CeylonGo | Free listing trial ended"

    payment = {"confirm_payment": True, "request_key": str(uuid4())}
    for _ in range(2):
        paid = client.post(root + "/subscription/pay", headers=provider, json=payment)
        assert paid.status_code == 200, paid.text
    assert messages(smtp)[-1]["Subject"] == "CeylonGo | Listing subscription payment successful"
    assert len(messages(smtp)) == 7
    assert Decimal(str(paid.json()["wallet_balance"])) == Decimal("100.00")
    db.refresh(settings)
    ended = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
    settings.subscription_expires_at = ended
    db.commit()
    monkeypatch.setattr(notices, "_started_at", ended - timedelta(minutes=1))
    for _ in range(2):
        status = client.get(root + "/subscription", headers=provider)
        assert status.json()["subscription_status"] == "expired"
    assert len(messages(smtp)) == 8
    assert messages(smtp)[-1]["Subject"] == "CeylonGo | Listing subscription expired"


def test_existing_password_reset_and_invitation_transport(smtp, monkeypatch):
    monkeypatch.setenv("SMTP_USERNAME", "booking@example.test")
    monkeypatch.setenv("SMTP_PASSWORD", "fixture-secret")
    assert email.send_password_reset_email(
        "traveler@example.test", reset_url="https://example.test/reset?token=fixture",
    )
    assert email.send_admin_invitation_email(
        "admin@example.test", "https://example.test/activate?token=fixture",
    )
    assert smtp.starttls.call_count == 2
    assert smtp.login.call_count == 2
    assert len(messages(smtp)) == 2


def test_failed_commit_does_not_send(homestay, smtp, monkeypatch):
    client, listing, _, room, dates, _, traveler, _ = homestay
    original = client.app.dependency_overrides[get_mvp_db]

    def fail_commit(_session):
        raise IntegrityError("test commit", {}, RuntimeError("forced failure"))

    def failing_db():
        with closing(original()) as sessions:
            session = next(sessions)
            event.listen(session, "before_commit", fail_commit)
            yield session

    monkeypatch.setitem(client.app.dependency_overrides, get_mvp_db, failing_db)
    url = f"/api/v1/homestays/{listing}/bookings"
    payload = {**dates, "room_id": room, "request_key": str(uuid4())}
    assert client.post(url, headers=traveler, json=payload).status_code == 409
    assert not messages(smtp)
    monkeypatch.setitem(client.app.dependency_overrides, get_mvp_db, original)
    assert client.post(url, headers=traveler, json=payload).status_code == 201
    assert len(messages(smtp)) == 2


def test_adventure_notification_details(activity, smtp):
    activity_path(activity)
    content = messages(smtp)[0].get_body(("plain",)).get_content()
    assert all(label in content for label in ("ACT-", "Session start", "Participants"))


def test_guide_notification_details(managed, smtp):
    guide_path(managed)
    content = messages(smtp)[0].get_body(("plain",)).get_content()
    assert all(label in content for label in ("GUIDE-", "Guide: User 0", "Package: Ella"))


@pytest.mark.parametrize("category", ["bike", "bicycle"])
def test_rental_notification_details(managed, smtp, category):
    listing, _, _, start, end, _ = publish_rental(managed, category)
    client, (_, _, _, traveler), _ = managed
    booked = client.post("/api/v1/bookings", headers=traveler, json={
        "listing_id": listing, "starts_at": start.isoformat(), "ends_at": end.isoformat(),
        "quantity": 1, "expected_total": "3000.00", "request_key": str(uuid4()),
        "motorcycle_license_confirmed": True, "license_valid_until": "2090-01-01",
    })
    assert booked.status_code == 201, booked.text
    assert len(messages(smtp)) == 2
    content = messages(smtp)[0].get_body(("plain",)).get_content()
    assert all(label in content for label in ("RENT-", "Pickup location: Ella station", "Vehicle:"))


def test_planner_uses_shared_booking_notification(catalog_data, smtp):
    planner_path(catalog_data)
    assert [str(msg["Subject"]) for msg in messages(smtp)] == [
        "CeylonGo | Booking request received", "CeylonGo | New booking request",
    ]
