"""
Idempotent Academic MVP Demo Review Seeder
Inserts clearly labeled [DEMO REVIEW] rows into dbo.listing_reviews
for eligible existing completed demo bookings in CeylonGoDB.
"""

from datetime import datetime
from sqlalchemy import select, text
from app.database.connection import SessionLocal
from app.models.mvp import MVPBooking, MVPListing, MVPListingReview

DEMO_REVIEWS: list[dict] = [
    {
        "booking_id": 2,
        "rating": 5,
        "created_at": datetime(2026, 12, 2, 9, 15, 0),
        "comment": "[DEMO REVIEW] A comfortable stay with a welcoming atmosphere in Batticaloa. The room was spotless, the garden was peaceful, and the location made exploring nearby attractions effortless.",
    },
    {
        "booking_id": 3,
        "rating": 4,
        "created_at": datetime(2026, 12, 3, 11, 40, 0),
        "comment": "[DEMO REVIEW] Pleasant courtyard guesthouse with friendly local hospitality and clean facilities. Wi-Fi speed was slightly modest in the evening, though overall it offered great value.",
    },
    {
        "booking_id": 65,
        "rating": 5,
        "created_at": datetime(2026, 12, 1, 16, 20, 0),
        "comment": "[DEMO REVIEW] An enjoyable outdoor ascent with clear safety instructions and a well-organized schedule. The viewpoints along the trail were memorable and well paced.",
    },
    {
        "booking_id": 66,
        "rating": 5,
        "created_at": datetime(2026, 12, 1, 14, 10, 0),
        "comment": "[DEMO REVIEW] Smooth pickup in Pottuvil and a reliable bicycle for coastal riding. Brakes and gears worked smoothly, making it easy to explore the area independently.",
    },
    {
        "booking_id": 67,
        "rating": 4,
        "created_at": datetime(2026, 12, 2, 10, 30, 0),
        "comment": "[DEMO REVIEW] Classic heritage Dutch bicycle that suited flat rides around Ampara Fort. Comfortable upright posture, though a softer saddle would make longer rides even better.",
    },
    {
        "booking_id": 68,
        "rating": 5,
        "created_at": datetime(2026, 12, 2, 17, 5, 0),
        "comment": "[DEMO REVIEW] Well-maintained mountain bike with responsive suspension and sturdy tires. Handover was quick and the included helmet and lock were in great condition.",
    },
    {
        "booking_id": 69,
        "rating": 4,
        "created_at": datetime(2026, 12, 3, 8, 50, 0),
        "comment": "[DEMO REVIEW] Lightweight alloy road bike that handled morning tarmac routes very well. Pickup instructions were clear and returning the bicycle was straightforward.",
    },
    {
        "booking_id": 70,
        "rating": 5,
        "created_at": datetime(2026, 12, 3, 15, 25, 0),
        "comment": "[DEMO REVIEW] Ideal touring bicycle for carrying daypacks around Ampara. Smooth shifting across all gears and helpful local route suggestions at pickup.",
    },
    {
        "booking_id": 71,
        "rating": 4,
        "created_at": datetime(2026, 12, 4, 12, 15, 0),
        "comment": "[DEMO REVIEW] Easygoing eco-village comfort bike for relaxed sightseeing. Very simple to ride and clean on arrival, with a minor delay during handover.",
    },
    {
        "booking_id": 72,
        "rating": 5,
        "created_at": datetime(2026, 12, 4, 18, 0, 0),
        "comment": "[DEMO REVIEW] The fat-tire bicycle handled sandy coastal paths near Ampara effortlessly. Stable, fun to ride, and backed by prompt communication from the rental partner.",
    },
    {
        "booking_id": 73,
        "rating": 3,
        "created_at": datetime(2026, 12, 5, 9, 45, 0),
        "comment": "[DEMO REVIEW] Acceptable hardtail bicycle for short morning trails. Frame was sturdy, though tire pressure needed a quick top-up before starting the ride.",
    },
    {
        "booking_id": 74,
        "rating": 4,
        "created_at": datetime(2026, 12, 5, 14, 30, 0),
        "comment": "[DEMO REVIEW] Compact folding commuter bike that was convenient for quick town errands. Easy to adjust seat height and fold when needed.",
    },
    {
        "booking_id": 75,
        "rating": 5,
        "created_at": datetime(2026, 12, 6, 10, 10, 0),
        "comment": "[DEMO REVIEW] Great way to cycle between Anuradhapura heritage sites at our own pace. The bicycle felt well serviced and came with a reliable lock.",
    },
    {
        "booking_id": 76,
        "rating": 3,
        "created_at": datetime(2026, 12, 6, 16, 40, 0),
        "comment": "[DEMO REVIEW] Basic city bicycle suitable for short Batticaloa rides. Served its purpose for getting around, though gear transitions felt slightly stiff.",
    },
    {
        "booking_id": 77,
        "rating": 4,
        "created_at": datetime(2026, 12, 7, 9, 20, 0),
        "comment": "[DEMO REVIEW] Pleasant cycling experience through Kattankudy with a comfortable seat and smooth tires. Good value for a relaxed half-day exploration.",
    },
    {
        "booking_id": 79,
        "rating": 5,
        "created_at": datetime(2026, 12, 7, 11, 50, 0),
        "comment": "[DEMO REVIEW] Step-through frame made mounting and stopping in town traffic effortless. Clean condition, punctual pickup, and clear return instructions.",
    },
    {
        "booking_id": 80,
        "rating": 3,
        "created_at": datetime(2026, 12, 7, 13, 30, 0),
        "comment": "[DEMO REVIEW] Fair hybrid commuter bicycle for flat roads. Pickup took a few extra minutes, and the bell was loose, but the ride itself was fine.",
    },
    {
        "booking_id": 81,
        "rating": 4,
        "created_at": datetime(2026, 12, 7, 15, 45, 0),
        "comment": "[DEMO REVIEW] Capable gravel bicycle for mixed paved and lagoon-side tracks. Comfortable handlebars and dependable braking throughout the day.",
    },
    {
        "booking_id": 82,
        "rating": 2,
        "created_at": datetime(2026, 12, 7, 17, 15, 0),
        "comment": "[DEMO REVIEW] Single-speed lagoon cruiser looked neat, though the chain slipped once on a slight incline and the pickup point sign was hard to spot.",
    },
]


def seed_demo_reviews() -> list[tuple[int, int, int, int, int]]:
    inserted: list[tuple[int, int, int, int, int]] = []
    with SessionLocal() as db:
        db_name = db.execute(text("SELECT DB_NAME()")).scalar()
        assert db_name == "CeylonGoDB", f"Unexpected DB: {db_name}"

        for item in DEMO_REVIEWS:
            bid = item["booking_id"]
            assert bid not in (78, 104), f"Reserved/excluded booking {bid}"
            assert item["comment"].startswith("[DEMO REVIEW]")
            assert len(item["comment"]) <= 500
            assert 1 <= item["rating"] <= 5

            existing = db.scalar(
                select(MVPListingReview).where(MVPListingReview.booking_id == bid)
            )
            if existing is not None:
                continue

            booking = db.get(MVPBooking, bid)
            if booking is None or booking.status != "completed":
                raise RuntimeError(f"Booking {bid} is missing or not completed")
            listing = db.get(MVPListing, booking.listing_id)
            if (
                listing is None
                or not listing.is_active
                or listing.approval_status != "approved"
                or listing.category not in {"homestay", "adventure", "guide", "bike", "bicycle"}
                or "[QA" in (listing.title or "")
            ):
                raise RuntimeError(f"Listing {booking.listing_id} is ineligible")

            assert item["created_at"] >= booking.updated_at, (
                f"Review timestamp {item['created_at']} precedes booking completion {booking.updated_at}"
            )

            review = MVPListingReview(
                booking_id=booking.id,
                listing_id=listing.id,
                traveler_id=booking.traveler_id,
                rating=item["rating"],
                comment=item["comment"],
                status="published",
                created_at=item["created_at"],
                updated_at=item["created_at"],
            )
            db.add(review)
            db.flush()
            inserted.append(
                (review.id, booking.id, listing.id, booking.traveler_id, review.rating)
            )

        db.commit()
    return inserted


if __name__ == "__main__":
    rows = seed_demo_reviews()
    print(f"Inserted {len(rows)} demo reviews:")
    for r in rows:
        print(f"  review_id={r[0]} | booking_id={r[1]} | listing_id={r[2]} | traveler_id={r[3]} | rating={r[4]}")
