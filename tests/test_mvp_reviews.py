from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from tests.test_mvp_listing_management import managed
from tests.test_mvp_rentals import publish_rental

API = "/api/v1"


def _create_completed_bicycle_booking(managed):
    client, (provider, _, _, traveler), _ = managed
    listing_id, _, _, pickup, returned, _ = publish_rental(managed, "bicycle", 2)
    booking = client.post(
        f"{API}/bookings",
        headers=traveler,
        json={
            "listing_id": listing_id,
            "starts_at": pickup.isoformat(),
            "ends_at": returned.isoformat(),
            "quantity": 1,
            "expected_total": "3000.00",
            "request_key": str(uuid4()),
        },
    )
    assert booking.status_code == 201, booking.text
    booking_id = booking.json()["id"]

    # Pay at location -> provider confirms -> provider completes
    pay = client.post(
        f"{API}/payments/at-location",
        headers=traveler,
        json={"booking_id": booking_id, "request_key": str(uuid4())},
    )
    assert pay.status_code == 200, pay.text
    assert (
        client.patch(
            f"{API}/bookings/{booking_id}/status",
            headers=provider,
            json={"to_status": "confirmed"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"{API}/bookings/{booking_id}/status",
            headers=provider,
            json={"to_status": "completed"},
        ).status_code
        == 200
    )
    return listing_id, booking_id, pickup, returned


def test_review_eligibility_validation_and_duplicate_protection(managed):
    client, (provider, other, _, traveler), _ = managed
    listing_id, completed_id, pickup, returned = _create_completed_bicycle_booking(managed)

    # Pending booking is ineligible
    pending_res = client.post(
        f"{API}/bookings",
        headers=traveler,
        json={
            "listing_id": listing_id,
            "starts_at": pickup.isoformat(),
            "ends_at": returned.isoformat(),
            "quantity": 1,
            "expected_total": "3000.00",
            "request_key": str(uuid4()),
        },
    )
    assert pending_res.status_code == 201
    pending_id = pending_res.json()["id"]

    assert client.get(f"{API}/bookings/{pending_id}/review-eligibility", headers=traveler).json()["eligible"] is False
    assert (
        client.post(f"{API}/bookings/{pending_id}/review", headers=traveler, json={"rating": 5}).status_code
        == 409
    )

    # Another traveler cannot access or review
    assert client.get(f"{API}/bookings/{completed_id}/review-eligibility", headers=other).status_code == 403
    assert client.post(f"{API}/bookings/{completed_id}/review", headers=other, json={"rating": 5}).status_code == 403

    # Provider cannot review through provider account
    assert client.post(f"{API}/bookings/{completed_id}/review", headers=provider, json={"rating": 5}).status_code == 403

    # Validation: invalid rating and >500 comment rejected
    assert client.post(f"{API}/bookings/{completed_id}/review", headers=traveler, json={"rating": 0}).status_code == 422
    assert client.post(f"{API}/bookings/{completed_id}/review", headers=traveler, json={"rating": 6}).status_code == 422
    assert (
        client.post(
            f"{API}/bookings/{completed_id}/review",
            headers=traveler,
            json={"rating": 4, "comment": "x" * 501},
        ).status_code
        == 422
    )

    # Concurrent duplicate submissions only create one review
    barrier = Barrier(2, timeout=5)

    def submit_review(_):
        barrier.wait()
        return client.post(
            f"{API}/bookings/{completed_id}/review",
            headers=traveler,
            json={"rating": 5, "comment": "  Smooth ride!  "},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit_review, range(2)))

    assert sorted(r.status_code for r in results) == [201, 409], [r.text for r in results]
    created = next(r.json() for r in results if r.status_code == 201)
    assert created["rating"] == 5
    assert created["comment"] == "Smooth ride!"
    assert created["status"] == "published"


def test_review_lifecycle_ratings_provider_and_admin_moderation(managed):
    client, (provider, other, admin, traveler), _ = managed
    listing_id, booking_id, _, _ = _create_completed_bicycle_booking(managed)

    # Zero-review listing summary
    empty_summary = client.get(f"{API}/listings/{listing_id}/rating-summary").json()
    assert empty_summary["average_rating"] is None
    assert empty_summary["total_reviews"] == 0

    # Create review with empty optional comment
    created = client.post(
        f"{API}/bookings/{booking_id}/review",
        headers=traveler,
        json={"rating": 4, "comment": "   "},
    )
    assert created.status_code == 201
    review_id = created.json()["id"]
    assert created.json()["comment"] is None

    # Public summary & listing detail reflect real rating
    public_list = client.get(f"{API}/listings/{listing_id}/reviews").json()
    assert public_list["summary"]["average_rating"] == 4.0
    assert public_list["summary"]["total_reviews"] == 1
    assert public_list["summary"]["breakdown"]["four_star"] == 1
    assert public_list["items"][0]["verified_booking"] is True
    assert "email" not in public_list["items"][0]

    # Traveler edits own review
    edited = client.patch(
        f"{API}/reviews/{review_id}",
        headers=traveler,
        json={"rating": 5, "comment": "Updated: excellent bicycle!"},
    )
    assert edited.status_code == 200
    assert edited.json()["rating"] == 5

    # Another user cannot edit
    assert client.patch(f"{API}/reviews/{review_id}", headers=other, json={"rating": 1}).status_code == 403

    # Provider can view own service reviews (read-only)
    prov_reviews = client.get(f"{API}/provider/reviews", headers=provider).json()
    assert prov_reviews["summary"]["average_rating"] == 5.0
    assert prov_reviews["total"] == 1
    assert client.get(f"{API}/provider/listings/{listing_id}/reviews", headers=other).status_code == 404

    # Non-admin cannot moderate
    assert (
        client.patch(
            f"{API}/admin/reviews/{review_id}/moderation",
            headers=provider,
            json={"action": "hide", "reason": "Spam"},
        ).status_code
        == 403
    )

    # Admin hides review -> excluded from public summary & list
    hidden = client.patch(
        f"{API}/admin/reviews/{review_id}/moderation",
        headers=admin,
        json={"action": "hide", "reason": "Inappropriate language"},
    )
    assert hidden.status_code == 200
    assert hidden.json()["status"] == "hidden"

    after_hide = client.get(f"{API}/listings/{listing_id}/reviews").json()
    assert after_hide["summary"]["average_rating"] is None
    assert after_hide["summary"]["total_reviews"] == 0
    assert after_hide["items"] == []

    # Admin restores hidden review
    restored = client.patch(
        f"{API}/admin/reviews/{review_id}/moderation",
        headers=admin,
        json={"action": "restore", "reason": "Verified acceptable"},
    )
    assert restored.status_code == 200
    assert restored.json()["status"] == "published"

    # Traveler soft-withdraws review -> excluded from public ratings and cannot be restored by admin
    withdrawn = client.delete(f"{API}/reviews/{review_id}", headers=traveler)
    assert withdrawn.status_code == 200
    assert withdrawn.json()["status"] == "withdrawn"

    after_withdraw = client.get(f"{API}/listings/{listing_id}/rating-summary").json()
    assert after_withdraw["average_rating"] is None
    assert after_withdraw["total_reviews"] == 0

    assert (
        client.patch(
            f"{API}/admin/reviews/{review_id}/moderation",
            headers=admin,
            json={"action": "restore", "reason": "Try restore"},
        ).status_code
        == 409
    )

    # My reviews still shows withdrawn history for traveler
    my_reviews = client.get(f"{API}/reviews/my", headers=traveler).json()
    assert my_reviews["total"] == 1
    assert my_reviews["items"][0]["status"] == "withdrawn"

    # One-review-per-booking rule prevents creating a second review after withdrawal
    assert client.get(f"{API}/bookings/{booking_id}/review-eligibility", headers=traveler).json()["eligible"] is False
    assert (
        client.post(
            f"{API}/bookings/{booking_id}/review",
            headers=traveler,
            json={"rating": 5, "comment": "Second attempt"},
        ).status_code
        == 409
    )
