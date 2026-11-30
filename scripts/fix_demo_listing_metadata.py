"""Reusable script to normalize [DEMO-P2] listing_verification.details JSON against Pydantic schemas."""

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.database.connection import DATABASE_URL
from app.models.mvp import MVPListing, MVPListingVerification
from app.schemas.mvp_activity import ActivityMetadata
from app.schemas.mvp_artisan import ArtisanBusiness
from app.schemas.mvp_guide import GuideProfile
from app.schemas.mvp_rental import RentalMetadata

ACTIVITY_CATEGORIES = [
    "hiking-trekking",
    "wildlife-safari",
    "water-activities",
    "adventure-sports",
    "cycling",
    "cultural-village",
    "food-cooking",
    "nature-eco",
]


def main() -> None:
    engine = create_engine(DATABASE_URL)
    updated = 0
    with Session(engine) as db:
        rows = db.execute(
            select(MVPListing, MVPListingVerification)
            .join(MVPListingVerification, MVPListingVerification.listing_id == MVPListing.id)
            .where(MVPListing.category.in_(["adventure", "guide", "bike", "bicycle", "artisan"]))
            .order_by(MVPListing.id.asc())
        ).all()

        for idx, (listing, ver) in enumerate(rows):
            if not (listing.title or "").startswith("[DEMO-P2]"):
                continue
            details = json.loads(ver.details) if ver.details else {}
            cat = listing.category
            if cat == "adventure":
                details["activity"] = ActivityMetadata(
                    category=ACTIVITY_CATEGORIES[idx % len(ACTIVITY_CATEGORIES)],
                    meeting_point=f"{listing.locality}, {listing.district}",
                    duration_minutes=180,
                    min_participants=1,
                    max_participants=8,
                ).model_dump(mode="json")
            elif cat == "guide":
                details["guide"] = GuideProfile(
                    years_of_experience=4 + (idx % 6),
                    categories=["cultural_heritage", "adventure_nature"],
                    languages=[
                        {"language_code": "en", "language_name": "English", "proficiency_level": "fluent", "is_primary": True},
                        {"language_code": "ta", "language_name": "Tamil", "proficiency_level": "conversational", "is_primary": False},
                        {"language_code": "si", "language_name": "Sinhala", "proficiency_level": "native", "is_primary": False},
                    ],
                    service_areas=[
                        {"province": listing.district, "district": listing.district, "city": listing.locality, "is_primary": True}
                    ],
                ).model_dump(mode="json")
            elif cat in ("bike", "bicycle"):
                details["rental"] = RentalMetadata(
                    subtype="scooter" if cat == "bike" and idx % 2 == 0 else ("motorcycle" if cat == "bike" else "city"),
                    transmission="automatic" if cat == "bike" and idx % 2 == 0 else ("manual" if cat == "bike" else "single_speed"),
                    seating_capacity=2 if cat == "bike" else 1,
                    fuel_type="petrol" if cat == "bike" else None,
                    pickup_name=f"{listing.locality} {'Motorbike' if cat == 'bike' else 'Bicycle'} Hub",
                ).model_dump(mode="json")
            elif cat == "artisan":
                details["artisan"] = ArtisanBusiness(
                    craft_category="Local Handicraft",
                    business_type="Artisan Workshop & Store",
                ).model_dump(mode="json")
            ver.details = json.dumps(details)
            updated += 1
        db.commit()

    print(f"Updated {updated} DEMO-P2 listing verification records.")


if __name__ == "__main__":
    main()
