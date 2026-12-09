"""Idempotent Final Academic Presentation Demo Provider & 30-Listing Seeder.

Dry-run is the default mode. Pass ``--apply`` to persist changes.
Never executes against non-CeylonGoDB targets unless ``--allow-test-db`` is set
for isolated test execution.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import sys
from typing import Any
from uuid import NAMESPACE_DNS, uuid5

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.security import hash_password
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
from app.routers.provider_registration import get_upload_directory
from app.schemas.mvp_activity import ActivityMetadata
from app.schemas.mvp_artisan import ArtisanBusiness
from app.schemas.mvp_guide import GuidePackage, GuideProfile
from app.schemas.mvp_homestay import HomestayMetadata
from app.schemas.mvp_rental import RentalMetadata
from app.services import mvp_artisan_subscription, mvp_listing_verification as lv, mvp_wallet
from app.services.mvp_homestay import SRI_LANKA, utc_naive

SEED_TAG = "FINAL-DEMO"
PROVIDER_BUSINESS_NAME = "CeylonGo Demo Services"
PROVIDER_DISTRICT = "Colombo"
PROVIDER_PHONE = "+94770002026"
ARTISAN_VISITOR_EMAIL = "demo.artisan.visitor@ceylongo.example"
WALLET_OPENING_CREDIT = Decimal("5000.00")
WALLET_TOPUP_KEY = uuid5(NAMESPACE_DNS, "ceylongo-final-demo-initial-funding")

PHOTO_SOURCE_DIR = ROOT / "uploads" / "academic-mvp-seed-photos"
MANIFEST_PATH = PHOTO_SOURCE_DIR / "manifest.json"
DEFAULT_RECEIPT_PATH = ROOT / "uploads" / ".final-demo-seed.json"
SYNTHETIC_NOTICE = "Synthetic academic demonstration data only."


@dataclass(frozen=True)
class ListingSpec:
    category: str
    title: str
    district: str
    locality: str
    province: str
    latitude: Decimal
    longitude: Decimal
    price: Decimal
    description: str
    source_photo: str
    extra: dict[str, Any]


DATASET: list[ListingSpec] = [
    # --- Homestays (5) ---
    ListingSpec(
        "homestay",
        "Galle Fort Courtyard Villa",
        "Galle",
        "Galle Fort",
        "Southern",
        Decimal("6.030000"),
        Decimal("80.217000"),
        Decimal("14500.00"),
        "Restored colonial courtyard homestay inside Galle Fort with shaded veranda and home-cooked Sri Lankan breakfast.",
        "homestay_001.jpg",
        {"property_type": "villa", "address": "18 Lighthouse Lane, Galle Fort (Demo)"},
    ),
    ListingSpec(
        "homestay",
        "Ella Mist Tea Bungalow",
        "Badulla",
        "Ella",
        "Uva",
        Decimal("6.866700"),
        Decimal("81.046600"),
        Decimal("11500.00"),
        "Hillside family bungalow overlooking tea estates and Ella Gap with fresh highland meals.",
        "homestay_002.jpg",
        {"property_type": "bungalow", "address": "42 Passara Ridge Road, Ella (Demo)"},
    ),
    ListingSpec(
        "homestay",
        "Kandy Lakefront Heritage Home",
        "Kandy",
        "Kandy",
        "Central",
        Decimal("7.290600"),
        Decimal("80.633700"),
        Decimal("12500.00"),
        "Quiet lakeside residence a short walk from Kandy city center and cultural attractions.",
        "homestay_003.jpg",
        {"property_type": "house", "address": "9 Sangaraja Mawatha, Kandy (Demo)"},
    ),
    ListingSpec(
        "homestay",
        "Jaffna Palmyrah Rest",
        "Jaffna",
        "Nallur",
        "Northern",
        Decimal("9.674400"),
        Decimal("80.029400"),
        Decimal("8500.00"),
        "Warm northern family homestay near Nallur featuring shaded palmyrah gardens and traditional hospitality.",
        "homestay_004.jpg",
        {"property_type": "guesthouse", "address": "25 Temple Cross Road, Nallur, Jaffna (Demo)"},
    ),
    ListingSpec(
        "homestay",
        "Sigiriya Forest Edge Cottage",
        "Matale",
        "Sigiriya",
        "Central",
        Decimal("7.957000"),
        Decimal("80.760300"),
        Decimal("10500.00"),
        "Peaceful eco-cottage bordering Sigiriya woodland with morning birdlife and open-air dining.",
        "homestay_005.jpg",
        {"property_type": "cottage", "address": "71 Kimbissa Forest Track, Sigiriya (Demo)"},
    ),
    # --- Bike Rentals (5) ---
    ListingSpec(
        "bike",
        "Colombo Coastal Scooter",
        "Colombo",
        "Galle Face",
        "Western",
        Decimal("6.927100"),
        Decimal("79.861200"),
        Decimal("2800.00"),
        "Fuel-efficient 110cc city scooter ideal for Colombo coastal drives, includes two helmets.",
        "bike_001.jpg",
        {"subtype": "scooter", "transmission": "automatic", "seating_capacity": 2, "fuel_type": "petrol"},
    ),
    ListingSpec(
        "bike",
        "Galle Fort Touring Scooter",
        "Galle",
        "Unawatuna",
        "Southern",
        Decimal("6.017400"),
        Decimal("80.248900"),
        Decimal("3000.00"),
        "Well-maintained automatic scooter for exploring Galle, Unawatuna, and southern beaches.",
        "bike_002.jpg",
        {"subtype": "scooter", "transmission": "automatic", "seating_capacity": 2, "fuel_type": "petrol"},
    ),
    ListingSpec(
        "bike",
        "Ella Hill-Country Motorbike",
        "Badulla",
        "Ella",
        "Uva",
        Decimal("6.872200"),
        Decimal("81.044500"),
        Decimal("3800.00"),
        "Reliable 150cc commuter motorbike tuned for hill-country gradients around Ella and Haputale.",
        "bike_003.jpg",
        {"subtype": "motorcycle", "transmission": "manual", "seating_capacity": 2, "fuel_type": "petrol"},
    ),
    ListingSpec(
        "bike",
        "Trincomalee Beach Cruiser",
        "Trincomalee",
        "Nilaveli",
        "Eastern",
        Decimal("8.683300"),
        Decimal("81.192500"),
        Decimal("3200.00"),
        "Easy-handling coastal scooter for Nilaveli and Uppuveli beach hops with phone mount.",
        "bike_004.jpg",
        {"subtype": "scooter", "transmission": "automatic", "seating_capacity": 2, "fuel_type": "petrol"},
    ),
    ListingSpec(
        "bike",
        "Jaffna Peninsula Motorbike",
        "Jaffna",
        "Jaffna Town",
        "Northern",
        Decimal("9.661500"),
        Decimal("80.025500"),
        Decimal("3400.00"),
        "Comfortable 125cc motorbike suited for causeway rides across the Jaffna Peninsula.",
        "bike_001.jpg",  # Reuses bike_001.jpg (manifest contains 4 bike photos)
        {"subtype": "motorcycle", "transmission": "manual", "seating_capacity": 2, "fuel_type": "petrol"},
    ),
    # --- Bicycle Rentals (5) ---
    ListingSpec(
        "bicycle",
        "Polonnaruwa Ancient City Hybrid Bike",
        "Polonnaruwa",
        "Polonnaruwa",
        "North Central",
        Decimal("7.940300"),
        Decimal("81.018800"),
        Decimal("1200.00"),
        "Lightweight geared hybrid bicycle perfect for touring Polonnaruwa's ancient archaeological park.",
        "bicycle_001.jpg",
        {"subtype": "hybrid", "transmission": "manual", "seating_capacity": 1, "fuel_type": None},
    ),
    ListingSpec(
        "bicycle",
        "Sigiriya Village Trail Cycle",
        "Matale",
        "Sigiriya",
        "Central",
        Decimal("7.954100"),
        Decimal("80.754700"),
        Decimal("1350.00"),
        "Sturdy trail bicycle with basket and helmet for village tank and paddy-field paths.",
        "bicycle_002.jpg",
        {"subtype": "mountain", "transmission": "manual", "seating_capacity": 1, "fuel_type": None},
    ),
    ListingSpec(
        "bicycle",
        "Galle Ramparts City Bicycle",
        "Galle",
        "Galle Fort",
        "Southern",
        Decimal("6.026700"),
        Decimal("80.217800"),
        Decimal("1100.00"),
        "Classic step-through city bicycle for sunset rides along Galle Fort ramparts and lanes.",
        "bicycle_003.jpg",
        {"subtype": "city", "transmission": "single_speed", "seating_capacity": 1, "fuel_type": None},
    ),
    ListingSpec(
        "bicycle",
        "Kandy Peradeniya Leisure Bike",
        "Kandy",
        "Peradeniya",
        "Central",
        Decimal("7.269900"),
        Decimal("80.593800"),
        Decimal("1300.00"),
        "Comfortable leisure bicycle for Mahaweli riverside and Peradeniya neighborhood loops.",
        "bicycle_004.jpg",
        {"subtype": "city", "transmission": "manual", "seating_capacity": 1, "fuel_type": None},
    ),
    ListingSpec(
        "bicycle",
        "Jaffna Island Causeway Cycle",
        "Jaffna",
        "Kayts",
        "Northern",
        Decimal("9.699700"),
        Decimal("79.873600"),
        Decimal("1000.00"),
        "Flat-bar commuter bicycle tuned for breezy island causeways and coastal fishing villages.",
        "bicycle_005.jpg",
        {"subtype": "city", "transmission": "single_speed", "seating_capacity": 1, "fuel_type": None},
    ),
    # --- Adventure / Experiences / Eco-Tourism (5) ---
    ListingSpec(
        "adventure",
        "Kitulgala River Adventure",
        "Kegalle",
        "Kitulgala",
        "Sabaragamuwa",
        Decimal("6.989600"),
        Decimal("80.417800"),
        Decimal("6500.00"),
        "Guided Grade II-III Kelani River white-water rafting session with certified safety gear.",
        "adventure_001.jpg",
        {"activity_category": "water-activities", "duration_minutes": 180},
    ),
    ListingSpec(
        "adventure",
        "Mirissa Marine Eco-Tour",
        "Matara",
        "Mirissa",
        "Southern",
        Decimal("5.948300"),
        Decimal("80.471600"),
        Decimal("8500.00"),
        "Responsible early-morning coastal marine observation cruise following whale-watching guidelines.",
        "adventure_002.jpg",
        {"activity_category": "nature-eco", "duration_minutes": 240},
    ),
    ListingSpec(
        "adventure",
        "Knuckles Cloud Forest Experience",
        "Matale",
        "Riverston",
        "Central",
        Decimal("7.526000"),
        Decimal("80.735000"),
        Decimal("5500.00"),
        "Guided cloud-forest nature trek through Knuckles viewpoints, streams, and endemic flora.",
        "adventure_003.jpg",
        {"activity_category": "hiking-trekking", "duration_minutes": 240},
    ),
    ListingSpec(
        "adventure",
        "Batticaloa Lagoon Experience",
        "Batticaloa",
        "Batticaloa",
        "Eastern",
        Decimal("7.710200"),
        Decimal("81.692400"),
        Decimal("4200.00"),
        "Sunrise mangrove kayaking and birdwatching paddle across calm Batticaloa Lagoon channels.",
        "adventure_004.jpg",
        {"activity_category": "nature-eco", "duration_minutes": 150},
    ),
    ListingSpec(
        "adventure",
        "Sri Lankan Spice & Clay-Pot Cooking Experience",
        "Kandy",
        "Kandy",
        "Central",
        Decimal("7.295500"),
        Decimal("80.635600"),
        Decimal("4800.00"),
        "Hands-on village spice garden walk and traditional clay-pot rice-and-curry cooking session.",
        "adventure_005.jpg",
        {"activity_category": "food-cooking", "duration_minutes": 180},
    ),
    # --- Tour Guides (5) ---
    ListingSpec(
        "guide",
        "Kandy Cultural Heritage Guide",
        "Kandy",
        "Kandy",
        "Central",
        Decimal("7.293600"),
        Decimal("80.641300"),
        Decimal("7500.00"),
        "Knowledgeable cultural guide covering Kandy sacred temples, royal palace history, and crafts.",
        "guide_001.jpg",
        {"years_of_experience": 7},
    ),
    ListingSpec(
        "guide",
        "Galle Dutch Fort Heritage Guide",
        "Galle",
        "Galle Fort",
        "Southern",
        Decimal("6.028900"),
        Decimal("80.216800"),
        Decimal("6500.00"),
        "Architectural and maritime history walking guide inside UNESCO-listed Galle Fort.",
        "guide_002.jpg",
        {"years_of_experience": 6},
    ),
    ListingSpec(
        "guide",
        "Jaffna Northern History & Temple Guide",
        "Jaffna",
        "Nallur",
        "Northern",
        Decimal("9.674000"),
        Decimal("80.029000"),
        Decimal("7000.00"),
        "Trilingual local guide introducing Jaffna Fort, Nallur heritage, and northern culinary traditions.",
        "guide_003.jpg",
        {"years_of_experience": 8},
    ),
    ListingSpec(
        "guide",
        "Ella Highlands Tea & Waterfall Guide",
        "Badulla",
        "Ella",
        "Uva",
        Decimal("6.868500"),
        Decimal("81.045200"),
        Decimal("6800.00"),
        "Scenic trail guide for Nine Arch Bridge, Little Adam's Peak, and tea estate walks.",
        "guide_004.jpg",
        {"years_of_experience": 5},
    ),
    ListingSpec(
        "guide",
        "Anuradhapura Sacred City Heritage Guide",
        "Anuradhapura",
        "Anuradhapura",
        "North Central",
        Decimal("8.311400"),
        Decimal("80.403700"),
        Decimal("8000.00"),
        "Ancient irrigation and stupa heritage specialist guiding full-day Anuradhapura circuits.",
        "guide_005.jpg",
        {"years_of_experience": 9},
    ),
    # --- Artisans (5 — covering all 5 required demo states) ---
    ListingSpec(
        "artisan",
        "Ambalangoda Traditional Mask Carving Studio",
        "Galle",
        "Ambalangoda",
        "Southern",
        Decimal("6.235500"),
        Decimal("80.053800"),
        Decimal("2500.00"),
        "Appointment-only traditional Kolam & Raksha wooden mask carving workshop and gallery.",
        "artisan_001.jpg",
        {"craft_category": "Wood Carving & Masks", "artisan_state": "appointment_unused"},
    ),
    ListingSpec(
        "artisan",
        "Pilimathalawa Brassware Studio",
        "Kandy",
        "Pilimathalawa",
        "Central",
        Decimal("7.269200"),
        Decimal("80.556700"),
        Decimal("3200.00"),
        "Walk-in traditional Kandyan brass lamp and ceremonial metalwork showroom.",
        "artisan_002.jpg",
        {"craft_category": "Brassware & Metalcraft", "artisan_state": "walk_in_trial"},
    ),
    ListingSpec(
        "artisan",
        "Dumbara Handloom Weaving Studio",
        "Kandy",
        "Thalagune",
        "Central",
        Decimal("7.344200"),
        Decimal("80.785000"),
        Decimal("2800.00"),
        "Combined walk-in gallery and scheduled loom-weaving demonstration studio.",
        "artisan_003.jpg",
        {"craft_category": "Handloom Textiles", "artisan_state": "both_trial"},
    ),
    ListingSpec(
        "artisan",
        "Batticaloa Terracotta Pottery Studio",
        "Batticaloa",
        "Batticaloa",
        "Eastern",
        Decimal("7.721000"),
        Decimal("81.695500"),
        Decimal("1800.00"),
        "Appointment-based earthenware pottery wheel studio demonstrating final free trial slot (2/3 used).",
        "artisan_004.jpg",
        {"craft_category": "Pottery & Ceramics", "artisan_state": "appointment_2_of_3"},
    ),
    ListingSpec(
        "artisan",
        "Ratnapura Gem Craft Studio",
        "Ratnapura",
        "Ratnapura",
        "Sabaragamuwa",
        Decimal("6.682800"),
        Decimal("80.399200"),
        Decimal("4500.00"),
        "Combined walk-in and appointment lapidary workshop with active LKR 500 30-day listing subscription.",
        "artisan_005.jpg",
        {"craft_category": "Gem Cutting & Jewellery", "artisan_state": "both_paid_active"},
    ),
]


def verify_target(conn, *, allow_test_db: bool = False) -> tuple[str, str]:
    dialect = conn.dialect.name
    if dialect == "sqlite":
        if not allow_test_db:
            raise RuntimeError("SQLite requires --allow-test-db for isolated testing.")
        return "sqlite", "isolated_test_db"
    srv, db = conn.execute(text("SELECT @@SERVERNAME, DB_NAME()")).fetchone()
    if db != "CeylonGoDB" and not allow_test_db:
        raise RuntimeError(f"Refusing to run against unexpected database: {srv}/{db}")
    return str(srv), str(db)


def resolve_provider_email(args: argparse.Namespace, *, required: bool = True) -> str:
    raw = ""
    if getattr(args, "email", ""):
        raw = args.email
    elif getattr(args, "email_env", ""):
        raw = os.environ.get(args.email_env, "")
    elif sys.stdin.isatty() and required:
        raw = input("Enter CeylonGo Demo Provider email: ")
    elif not required:
        return ""
    else:
        raise RuntimeError("Provide --email or --email-env in non-interactive execution.")
    email = raw.strip().lower()
    if "@" not in email or "." not in email.split("@", 1)[1]:
        raise RuntimeError("Invalid provider email format.")
    return email


def resolve_password(args: argparse.Namespace) -> str:
    if args.password_env:
        pw = os.environ.get(args.password_env, "")
        if len(pw) < 8:
            raise RuntimeError(f"Environment variable {args.password_env} must contain a password >= 8 chars.")
        return pw
    if not sys.stdin.isatty():
        raise RuntimeError("Use --password-env <VAR> in non-interactive execution.")
    pw = getpass.getpass("Enter NEW CeylonGo account password for CeylonGo Demo Services (not Gmail password): ")
    if len(pw) < 8:
        raise RuntimeError("Password must be at least 8 characters.")
    return pw


def validate_dataset() -> None:
    if len(DATASET) != 30:
        raise RuntimeError(f"Expected 30 listings, got {len(DATASET)}")
    titles = [s.title for s in DATASET]
    if len(set(titles)) != 30:
        raise RuntimeError("Duplicate titles in DATASET")
    counts: dict[str, int] = {}
    for spec in DATASET:
        counts[spec.category] = counts.get(spec.category, 0) + 1
        src = PHOTO_SOURCE_DIR / spec.source_photo
        if not src.is_file():
            raise FileNotFoundError(f"Missing staged photo: {src}")
    for cat in ("homestay", "bike", "bicycle", "adventure", "guide", "artisan"):
        if counts.get(cat) != 5:
            raise RuntimeError(f"Category {cat} has {counts.get(cat)} listings (expected 5)")


def copy_photo(src: Path, dest_dir: Path, dest_name: str, created_files: list[Path]) -> str:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = (dest_dir / dest_name).resolve()
    if not dest.is_relative_to(dest_dir.resolve()):
        raise RuntimeError(f"Unsafe destination path: {dest}")
    if not dest.exists():
        shutil.copyfile(src, dest)
        created_files.append(dest)
    return f"{lv.PHOTO_PREFIX}{dest_name}"


def _synthetic_evidence(
    kind: str, label: str, now_dt: datetime, *, unit_id: int | None = None
) -> dict[str, Any]:
    digest = hashlib.sha256(f"{SEED_TAG}:{kind}:{label}".encode()).hexdigest()
    item: dict[str, Any] = {
        "id": digest[:16],
        "kind": kind,
        "original_name": f"synthetic_{kind}.pdf",
        "sha256": digest,
        "note": SYNTHETIC_NOTICE,
        "review_status": "verified",
        "reviewed_by": 1,
        "reviewed_at": now_dt.isoformat(),
    }
    if unit_id is not None:
        item["unit_id"] = unit_id
    return item


def _build_default_business_hours() -> list[dict[str, Any]]:
    hours = []
    for day in range(6):  # Mon-Sat
        hours.append({"day_of_week": day, "is_closed": False, "open_time": "09:00:00", "close_time": "17:30:00"})
    hours.append({"day_of_week": 6, "is_closed": True, "open_time": None, "close_time": None})
    return hours


def seed_database(
    db: Session,
    *,
    provider_email: str,
    password_plain: str,
    upload_dir: Path,
    receipt_path: Path,
    now_dt: datetime | None = None,
    base_day: date | None = None,
) -> dict[str, Any]:
    validate_dataset()
    provider_email = provider_email.strip().lower()
    if "@" not in provider_email or "." not in provider_email.split("@", 1)[1]:
        raise RuntimeError("Invalid provider_email.")
    now_dt = now_dt or utc_naive(datetime.now(UTC))
    sl_now = datetime.now(SRI_LANKA).replace(tzinfo=None)
    base_day = base_day or (sl_now.date() + timedelta(days=2))
    created_files: list[Path] = []

    # 1. Provider User & Profile (idempotent + consistency guarded)
    user = db.scalar(select(MVPUser).where(MVPUser.email == provider_email))
    created_provider = False
    if user is None:
        user = MVPUser(
            email=provider_email,
            full_name=PROVIDER_BUSINESS_NAME,
            phone=PROVIDER_PHONE,
            role="provider",
            hashed_password=hash_password(password_plain),
            is_active=True,
            created_at=now_dt,
            updated_at=now_dt,
        )
        db.add(user)
        db.flush()
        created_provider = True
    elif user.role != "provider":
        raise RuntimeError(f"Existing account for {provider_email} has role '{user.role}' (is_active={user.is_active}); aborting without modification.")

    prof = db.scalar(select(MVPProviderProfile).where(MVPProviderProfile.user_id == user.id))
    if prof is None:
        prof = MVPProviderProfile(
            user_id=user.id,
            business_name=PROVIDER_BUSINESS_NAME,
            phone=PROVIDER_PHONE,
            district=PROVIDER_DISTRICT,
            verification_status="approved",
            submitted_at=now_dt,
            decided_at=now_dt,
            registration_details=json.dumps({"seed_tag": SEED_TAG, "synthetic_demo": True}),
            created_at=now_dt,
            updated_at=now_dt,
        )
        db.add(prof)
        db.flush()
    elif prof.business_name != PROVIDER_BUSINESS_NAME:
        raise RuntimeError(f"Provider business_name mismatch: '{prof.business_name}' != '{PROVIDER_BUSINESS_NAME}'")

    # 2. Wallet initialization + LKR 5,000 simulated credit (idempotent via request_key)
    wallet = mvp_wallet.initialize(db, prof.id)
    funded_now = False
    existing_topup = db.scalar(
        select(WalletTransaction).where(
            WalletTransaction.wallet_id == wallet.id,
            WalletTransaction.request_key == WALLET_TOPUP_KEY,
        )
    )
    if existing_topup is None:
        mvp_wallet.top_up(db, wallet, WALLET_OPENING_CREDIT, WALLET_TOPUP_KEY, "success")
        funded_now = True

    # 3. Ensure synthetic visitor user for Artisan #4 (2/3 completed free bookings)
    visitor = db.scalar(select(MVPUser).where(MVPUser.email == ARTISAN_VISITOR_EMAIL))
    if visitor is None:
        visitor = MVPUser(
            email=ARTISAN_VISITOR_EMAIL,
            full_name="Demo Artisan Visitor",
            phone="+94770002027",
            role="traveler",
            hashed_password=hash_password(secrets.token_urlsafe(24) + "A1!"),
            is_active=True,
            created_at=now_dt,
            updated_at=now_dt,
        )
        db.add(visitor)
        db.flush()

    # 4. Create 30 Listings
    created_listings: list[int] = []
    all_listing_ids: list[int] = []
    cat_counters: dict[str, int] = {}

    for spec in DATASET:
        cat_counters[spec.category] = cat_counters.get(spec.category, 0) + 1
        idx = cat_counters[spec.category]

        existing_listing = db.scalar(
            select(MVPListing).where(MVPListing.title == spec.title)
        )
        if existing_listing is not None:
            if existing_listing.provider_id != prof.id or existing_listing.category != spec.category:
                raise RuntimeError(
                    f"Existing listing '{spec.title}' (id={existing_listing.id}) has inconsistent ownership/category"
                )
            all_listing_ids.append(existing_listing.id)
            continue

        homestay_meta_json = (
            HomestayMetadata(property_type=spec.extra["property_type"]).model_dump_json()
            if spec.category == "homestay"
            else None
        )

        listing = MVPListing(
            provider_id=prof.id,
            category=spec.category,
            title=spec.title,
            description=spec.description,
            district=spec.district,
            locality=spec.locality,
            latitude=spec.latitude,
            longitude=spec.longitude,
            price=spec.price,
            currency="LKR",
            approval_status="approved",
            is_active=True,
            submitted_at=now_dt,
            decided_at=now_dt,
            homestay_metadata=homestay_meta_json,
            created_at=now_dt,
            updated_at=now_dt,
        )
        db.add(listing)
        db.flush()

        # Media upload
        dest_name = f"final_demo_{spec.category}_{idx:02d}.jpg"
        storage_key = copy_photo(PHOTO_SOURCE_DIR / spec.source_photo, upload_dir, dest_name, created_files)
        db.add(
            MVPListingMedia(
                listing_id=listing.id,
                storage_key=storage_key,
                sort_order=0,
                alt_text=f"{spec.title} preview photo"[:160],
                is_visible=True,
                created_at=now_dt,
            )
        )

        ver_details: dict[str, Any] = {
            "files": [],
            "seed_tag": SEED_TAG,
            "synthetic_demo": True,
        }

        if spec.category == "homestay":
            ver_details.update(
                {
                    "province": spec.province,
                    "address": spec.extra["address"],
                    "house_rules": "Check-in 14:00, Check-out 11:00. Quiet hours after 22:00.",
                    "check_in_time": "14:00",
                    "check_out_time": "11:00",
                    "contact": PROVIDER_PHONE,
                    "homestay": {"amenities": ["Wi-Fi", "Breakfast", "Air Conditioning", "Parking"]},
                }
            )
            for room_no in (1, 2):
                room_cap = 2 if room_no == 1 else 4
                unit = MVPInventoryUnit(
                    listing_id=listing.id,
                    provider_id=prof.id,
                    label=f"Suite {room_no}" if room_no == 2 else "Deluxe Room 1",
                    capacity=room_cap,
                    is_active=True,
                    room_metadata=json.dumps({"nightly_price": str(spec.price + (room_no - 1) * 2000), "beds": room_no}),
                )
                db.add(unit)
                db.flush()
                hs_start_day = sl_now.date() + timedelta(days=1)
                hs_end_day = hs_start_day + timedelta(days=31)
                db.add(
                    MVPAvailabilitySlot(
                        listing_id=listing.id,
                        unit_id=unit.id,
                        starts_at=utc_naive(datetime.combine(hs_start_day, time(0, 0), SRI_LANKA)),
                        ends_at=utc_naive(datetime.combine(hs_end_day, time(23, 59), SRI_LANKA)),
                        capacity=room_cap,
                        is_open=True,
                    )
                )

        elif spec.category in ("bike", "bicycle"):
            ver_details["rental"] = RentalMetadata(
                subtype=spec.extra["subtype"],
                transmission=spec.extra["transmission"],
                seating_capacity=spec.extra["seating_capacity"],
                fuel_type=spec.extra["fuel_type"],
                pickup_name=f"{spec.locality} Demo Hub",
            ).model_dump(mode="json")
            unit = MVPInventoryUnit(
                listing_id=listing.id,
                provider_id=prof.id,
                label=f"{spec.category.title()} Unit 1",
                capacity=1,
                is_active=True,
            )
            db.add(unit)
            db.flush()
            ver_details["files"].append(_synthetic_evidence("ownership", spec.title, now_dt))
            if spec.category == "bike":
                ver_details["files"].append(
                    _synthetic_evidence("revenue_license", spec.title, now_dt, unit_id=unit.id)
                )
                ver_details["files"].append(
                    _synthetic_evidence("insurance", spec.title, now_dt, unit_id=unit.id)
                )
            db.add(
                MVPAvailabilitySlot(
                    listing_id=listing.id,
                    unit_id=unit.id,
                    starts_at=datetime.combine(base_day, time(0, 0)),
                    ends_at=datetime.combine(base_day + timedelta(days=90), time(23, 59)),
                    capacity=1,
                    is_open=True,
                )
            )

        elif spec.category == "adventure":
            ver_details["activity"] = ActivityMetadata(
                category=spec.extra["activity_category"],
                meeting_point=f"{spec.locality}, {spec.district}",
                duration_minutes=spec.extra["duration_minutes"],
                min_participants=1,
                max_participants=8,
                safety_instructions="Certified guide briefing and safety equipment included prior to departure.",
            ).model_dump(mode="json")
            ver_details["files"].append(_synthetic_evidence("safety", spec.title, now_dt))
            unit = MVPInventoryUnit(
                listing_id=listing.id,
                provider_id=prof.id,
                label="Experience Group",
                capacity=8,
                is_active=True,
            )
            db.add(unit)
            db.flush()
            for d_off in range(30):
                s_day = base_day + timedelta(days=d_off)
                db.add(
                    MVPAvailabilitySlot(
                        listing_id=listing.id,
                        unit_id=unit.id,
                        starts_at=datetime.combine(s_day, time(8, 30)),
                        ends_at=datetime.combine(s_day, time(11, 30)),
                        capacity=8,
                        is_open=True,
                    )
                )

        elif spec.category == "guide":
            ver_details["guide"] = GuideProfile(
                years_of_experience=spec.extra["years_of_experience"],
                categories=["cultural_heritage", "adventure_nature"],
                languages=[
                    {"language_code": "en", "language_name": "English", "proficiency_level": "fluent", "is_primary": True},
                    {"language_code": "si", "language_name": "Sinhala", "proficiency_level": "native", "is_primary": False},
                ],
                service_areas=[{"province": spec.province, "district": spec.district, "city": spec.locality, "is_primary": True}],
            ).model_dump(mode="json")
            ver_details["files"].append(_synthetic_evidence("credentials", spec.title, now_dt))
            for p_idx, (ptype, mult) in enumerate([("per_person", Decimal("1")), ("per_group", Decimal("1.6"))], start=1):
                pkg_title = f"{spec.district} {'Full-Day' if p_idx == 1 else 'Private Group'} Tour"
                pkg_obj = GuidePackage(
                    title=pkg_title,
                    description=f"Curated {spec.district} tour around {spec.locality}.",
                    duration_hours=8,
                    pricing_type=ptype,
                    price=spec.price * mult,
                    max_people=6,
                    meeting_point=f"{spec.locality} Center",
                )
                unit = MVPInventoryUnit(
                    listing_id=listing.id,
                    provider_id=prof.id,
                    label=pkg_title,
                    capacity=6,
                    is_active=True,
                    room_metadata=json.dumps(
                        {"guide_package": pkg_obj.model_dump(mode="json", exclude={"title", "max_people", "is_active"})}
                    ),
                )
                db.add(unit)
                db.flush()
                for d_off in range(30):
                    s_day = base_day + timedelta(days=d_off)
                    db.add(
                        MVPAvailabilitySlot(
                            listing_id=listing.id,
                            unit_id=unit.id,
                            starts_at=datetime.combine(s_day, time(8, 0)),
                            ends_at=datetime.combine(s_day, time(16, 0)),
                            capacity=1,
                            is_open=True,
                        )
                    )

        elif spec.category == "artisan":
            a_state = spec.extra["artisan_state"]
            visit_mode = {
                "appointment_unused": "appointment",
                "walk_in_trial": "walk_in",
                "both_trial": "both",
                "appointment_2_of_3": "appointment",
                "both_paid_active": "both",
            }[a_state]
            b_hours = _build_default_business_hours() if visit_mode in ("walk_in", "both") else []
            ver_details["artisan"] = ArtisanBusiness(
                craft_category=spec.extra["craft_category"],
                business_type="Artisan Workshop & Studio",
                phone=PROVIDER_PHONE,
                business_hours=b_hours,
            ).model_dump(mode="json")
            ver_details["products"] = [
                {"id": 1, "title": f"{spec.title} Signature Craft", "price_lkr": str(spec.price), "is_available": True}
            ]
            ver_details["files"].append(_synthetic_evidence("workshop", spec.title, now_dt))

        db.add(MVPListingVerification(listing_id=listing.id, details=json.dumps(ver_details)))
        db.flush()

        if spec.category == "artisan":
            a_state = spec.extra["artisan_state"]
            visit_mode = {
                "appointment_unused": "appointment",
                "walk_in_trial": "walk_in",
                "both_trial": "both",
                "appointment_2_of_3": "appointment",
                "both_paid_active": "both",
            }[a_state]
            settings = ArtisanListingSettings(
                listing_id=listing.id,
                visit_mode=visit_mode,
                opening_days="Mon,Tue,Wed,Thu,Fri,Sat" if visit_mode in ("walk_in", "both") else None,
                opening_time="09:00" if visit_mode in ("walk_in", "both") else None,
                closing_time="17:30" if visit_mode in ("walk_in", "both") else None,
                visitor_instructions=(
                    "Please arrive 10 minutes before your scheduled workshop session."
                    if visit_mode != "walk_in"
                    else "Walk-in visitors welcome during studio hours."
                ),
                trial_started_at=sl_now,
                trial_expires_at=(sl_now + timedelta(days=30)) if visit_mode in ("walk_in", "both") else None,
                trial_appointments_completed=2 if a_state == "appointment_2_of_3" else 0,
            )
            db.add(settings)
            db.flush()

            if visit_mode in ("appointment", "both"):
                unit = MVPInventoryUnit(
                    listing_id=listing.id,
                    provider_id=prof.id,
                    label="Workshop Appointment Slot",
                    capacity=6,
                    is_active=True,
                )
                db.add(unit)
                db.flush()
                for d_off in range(14):
                    s_day = base_day + timedelta(days=d_off)
                    db.add(
                        MVPAvailabilitySlot(
                            listing_id=listing.id,
                            unit_id=unit.id,
                            starts_at=datetime.combine(s_day, time(10, 0)),
                            ends_at=datetime.combine(s_day, time(11, 30)),
                            capacity=6,
                            is_open=True,
                        )
                    )
                if a_state == "appointment_2_of_3":
                    # 2 completed $0 historical appointments so trial shows 2/3 used
                    for h_off in (4, 2):
                        past_day = sl_now.date() - timedelta(days=h_off)
                        p_start = datetime.combine(past_day, time(10, 0))
                        p_end = datetime.combine(past_day, time(11, 30))
                        p_slot = MVPAvailabilitySlot(
                            listing_id=listing.id,
                            unit_id=unit.id,
                            starts_at=p_start,
                            ends_at=p_end,
                            capacity=6,
                            is_open=True,
                        )
                        db.add(p_slot)
                        db.flush()
                        bk = MVPBooking(
                            listing_id=listing.id,
                            traveler_id=visitor.id,
                            request_key=str(uuid5(NAMESPACE_DNS, f"{SEED_TAG}:booking:{listing.id}:{h_off}")),
                            request_hash=hashlib.sha256(f"{SEED_TAG}:booking:{listing.id}:{h_off}".encode()).digest(),
                            status="completed",
                            starts_at=p_start,
                            ends_at=p_end,
                            quantity=2,
                            total_amount=Decimal("0.00"),
                            currency="LKR",
                            created_at=p_start - timedelta(days=1),
                            updated_at=p_end,
                        )
                        db.add(bk)
                        db.flush()
                        db.add(
                            MVPBookingAllocation(
                                booking_id=bk.id,
                                slot_id=p_slot.id,
                                listing_id=listing.id,
                                quantity=2,
                            )
                        )
                        db.add(
                            MVPBookingStatusHistory(
                                booking_id=bk.id,
                                actor_user_id=user.id,
                                from_status="confirmed",
                                to_status="completed",
                                occurred_at=p_end,
                            )
                        )

            if a_state == "both_paid_active":
                db.refresh(listing)
                mvp_artisan_subscription.pay_artisan_subscription(
                    db,
                    provider_id=prof.id,
                    listing=listing,
                    request_key=uuid5(NAMESPACE_DNS, f"{SEED_TAG}:artisan-sub:{listing.id}"),
                    confirm_payment=True,
                )

        # Validate compliance with existing submission/motorbike rules
        db.refresh(listing)
        lv.validate_submission(db, listing)
        lv.require_motorbike_compliance(db, listing)

        created_listings.append(listing.id)
        all_listing_ids.append(listing.id)

    db.refresh(wallet)
    receipt = {
        "seed_tag": SEED_TAG,
        "provider_email": provider_email,
        "provider_profile_id": prof.id,
        "provider_user_id": user.id,
        "visitor_user_id": visitor.id,
        "listing_ids": all_listing_ids,
        "wallet_id": wallet.id,
        "wallet_balance": str(wallet.balance),
        "created_media_files": [str(p) for p in created_files],
        "seeded_at_utc": now_dt.isoformat(),
    }
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")

    return {
        "created_provider": created_provider,
        "created_listings_count": len(created_listings),
        "total_dataset_listings": len(all_listing_ids),
        "funded_now": funded_now,
        "wallet_balance": str(wallet.balance),
        "listing_ids": all_listing_ids,
        "receipt_path": str(receipt_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed CeylonGo Demo Services (30 listings).")
    parser.add_argument("--apply", action="store_true", help="Persist changes (default is dry-run).")
    parser.add_argument("--allow-test-db", action="store_true", help="Allow isolated test DBs.")
    parser.add_argument("--email", default="", help="Provider account email (runtime input).")
    parser.add_argument("--email-env", default="", help="Env var holding provider email.")
    parser.add_argument("--password-env", default="", help="Env var holding CeylonGo account password.")
    parser.add_argument("--receipt", default=str(DEFAULT_RECEIPT_PATH), help="Receipt JSON path.")
    args = parser.parse_args(argv)

    validate_dataset()
    provider_email = resolve_provider_email(args, required=args.apply)
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    with engine.connect() as conn:
        srv, db_name = verify_target(conn, allow_test_db=args.allow_test_db)
        existing_prov = (
            conn.execute(
                text("SELECT id, role, is_active FROM users WHERE LOWER(email) = LOWER(:e)"),
                {"e": provider_email},
            ).fetchone()
            if provider_email
            else None
        )
        existing_titles = conn.execute(
            text(
                "SELECT COUNT(1) FROM listings WHERE title IN ("
                + ",".join(f":t{i}" for i in range(len(DATASET)))
                + ")"
            ),
            {f"t{i}": s.title for i, s in enumerate(DATASET)},
        ).scalar()

    if not args.apply:
        print(
            json.dumps(
                {
                    "mode": "DRY_RUN",
                    "server": srv,
                    "database": db_name,
                    "dataset_total": len(DATASET),
                    "provider_email_supplied": bool(provider_email),
                    "existing_account_for_email": (
                        {"role": existing_prov[1], "is_active": bool(existing_prov[2])}
                        if existing_prov is not None
                        else None
                    ),
                    "existing_matching_listings": existing_titles,
                    "wallet_plan": {
                        "opening_credit_lkr": "5000.00",
                        "artisan_subscription_deduction_lkr": "500.00",
                        "expected_final_balance_lkr": "4500.00",
                    },
                    "changes_persisted": False,
                },
                indent=2,
            )
        )
        return 0

    pw = resolve_password(args)
    upload_dir = Path(get_upload_directory()).resolve()
    with engine.execution_options(isolation_level="SERIALIZABLE").begin() as conn:
        verify_target(conn, allow_test_db=args.allow_test_db)
        with Session(bind=conn) as db:
            summary = seed_database(
                db,
                provider_email=provider_email,
                password_plain=pw,
                upload_dir=upload_dir,
                receipt_path=Path(args.receipt),
            )
    print(json.dumps({"mode": "APPLIED", **summary}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
