from decimal import Decimal
from types import SimpleNamespace
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.mvp import MVPListing
from app.routers.mvp import tour_guides
from app.services import mvp_guide


def test_destination_uses_literal_unicode_substrings(monkeypatch):
    engine = create_engine("sqlite://")
    with Session(engine) as db:
        db.connection().exec_driver_sql(
            "CREATE TABLE listings (id INTEGER PRIMARY KEY, district TEXT, locality TEXT)"
        )
        db.connection().exec_driver_sql(
            "INSERT INTO listings VALUES (1, 'Badulla', 'Ella [X]_100% \u0d9c\u0db8'), "
            "(2, 'Jaffna', 'Ella Other')"
        )
        monkeypatch.setattr(tour_guides.verification, "require_schema", lambda db: None)
        monkeypatch.setattr(tour_guides, "_published", lambda: select(MVPListing.id))
        monkeypatch.setattr(
            tour_guides, "_page", lambda db, query, limit, offset:
            db.scalars(query.order_by(MVPListing.id).limit(limit).offset(offset)).all()
        )
        for term in (" bADULLa ", "[x]", "_100%", "\u0d9c\u0db8"):
            assert tour_guides.discover(db, destination=term, limit=20, offset=0) == [1]
        assert tour_guides.discover(db, destination="[QA-SP]", limit=20, offset=0) == []
        assert tour_guides.discover(db, destination="Ella", limit=1, offset=1) == [2]


@pytest.mark.parametrize("pricing_type, expected", [("per_group", "6000.00"), ("per_person", "18000.00")])
def test_mvp_guide_quote_preserves_pricing_and_capacity(pricing_type, expected):
    start = datetime(2026, 12, 24, 2, 30)
    package = SimpleNamespace(id=7, price=Decimal("6000"), pricing_type=pricing_type, duration_hours=2)
    slot = SimpleNamespace(id=1, capacity=3, starts_at=start,
                           ends_at=start + timedelta(hours=2), is_open=True)
    quote = mvp_guide.quote(slot, package, occupied=False, quantity=3)
    assert quote.available
    assert quote.total_amount == Decimal(expected)
    assert not mvp_guide.quote(slot, package, occupied=True, quantity=3).available
    assert not mvp_guide.quote(slot, package, occupied=False, quantity=4).available
