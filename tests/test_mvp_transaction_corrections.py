from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.schemas.mvp import (
    AtLocationPaymentRequest,
    BookingCreateRequest,
    SimulatedPaymentRequest,
)
from app.services import mvp_services as service


UUID_KEY = "07e286ae-18ad-4c19-ae1e-2b10c4164bde"


@pytest.mark.parametrize("method,status", [("simulated", "demo_succeeded"),
                                           ("at_location", "unpaid")])
@pytest.mark.parametrize("stored,input_key", [(UUID_KEY.upper(), UUID_KEY),
                                             (UUID_KEY, UUID_KEY.upper())])
def test_payment_replay_normalizes_uuid_without_writing(method, status, stored, input_key):
    db = Mock()
    existing = SimpleNamespace(request_key=stored, method=method, status=status, attempt_no=1)
    booking = SimpleNamespace(id=1, status="confirmed", payments=[existing])
    if method == "simulated":
        request = SimulatedPaymentRequest(booking_id=1, request_key=input_key)
    else:
        request = AtLocationPaymentRequest(booking_id=1, request_key=input_key)

    for key in (input_key, stored):
        replay = service._provider_confirmed_payment(
            db, booking, request.model_copy(update={"request_key": key}), method, status,
        )
        assert replay is existing
    conflict_method, conflict_status = (
        ("at_location", "unpaid") if method == "simulated" else ("simulated", "demo_succeeded")
    )
    with pytest.raises(HTTPException, match="different payment") as conflict:
        service._provider_confirmed_payment(db, booking, request, conflict_method, conflict_status)
    assert conflict.value.status_code == 409
    booking.status = "pending"
    other_key = request.model_copy(update={"request_key": "18e286ae-18ad-4c19-ae1e-2b10c4164bde"})
    with pytest.raises(HTTPException, match="already been selected") as duplicate:
        service._provider_confirmed_payment(db, booking, other_key, method, status)
    assert duplicate.value.status_code == 409
    assert db.mock_calls == []


@pytest.mark.parametrize("expected,accepted", [("4800.00", True), ("1.00", False)])
def test_generic_homestay_booking_validates_authoritative_total(monkeypatch, expected, accepted):
    db = Mock()
    db.get_bind.return_value.dialect.name = "sqlite"
    db.scalar.return_value = None
    listing = SimpleNamespace(id=2, category="homestay", price=Decimal("4800.00"))
    room = SimpleNamespace(id=3)
    slot = SimpleNamespace(id=4)
    monkeypatch.setattr(service.verification, "locked_listing", Mock(return_value=listing))
    monkeypatch.setattr(service.verification, "installed", Mock(return_value=True))
    monkeypatch.setattr(service.verification, "room_details",
                        Mock(return_value=SimpleNamespace(nightly_price=listing.price)))
    monkeypatch.setattr(service.mvp_homestay, "get_public", Mock(return_value=listing))
    monkeypatch.setattr(service.mvp_homestay, "available_rooms",
                        Mock(return_value={room.id: (room, [slot])}))
    monkeypatch.setattr(service.account, "booking_event", Mock())
    req = BookingCreateRequest(
        listing_id=2, starts_at=datetime(2027, 1, 12, tzinfo=timezone.utc),
        ends_at=datetime(2027, 1, 13, tzinfo=timezone.utc), request_key=UUID_KEY,
        expected_total=Decimal(expected),
    )
    traveler = SimpleNamespace(id=14, role="traveler")

    if accepted:
        booking = service.MVPBookingService.create_booking(db, traveler, req)
        assert booking.total_amount == listing.price
        assert len(booking.allocations) == 1
        db.add.assert_called_once_with(booking)
        db.commit.assert_called_once()
    else:
        with pytest.raises(HTTPException, match="Price changed") as rejected:
            service.MVPBookingService.create_booking(db, traveler, req)
        assert rejected.value.status_code == 409
        db.add.assert_not_called()
        db.commit.assert_not_called()
        service.account.booking_event.assert_not_called()
