"""Additive, idempotent Phase 02 demo seeder for CeylonGoDB V1.0.10."""

import argparse
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import sys
from uuid import NAMESPACE_DNS, uuid4, uuid5

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.database.connection import DATABASE_URL
from app.models.mvp import (
    MVPAvailabilitySlot,
    MVPBooking,
    MVPBookingAllocation,
    MVPBookingPayment,
    MVPBookingStatusHistory,
    MVPCommunityComment,
    MVPCommunityPost,
    MVPCommunityPostLike,
    MVPCommunityPostMedia,
    MVPCommunityReport,
    MVPCommunitySavedPost,
    MVPInventoryUnit,
    MVPListing,
    MVPListingMedia,
    MVPListingVerification,
    MVPProviderProfile,
    MVPUser,
)
from app.models.mvp_account import TravelerSettings
from app.models.mvp_recommendations import TravelerActivityEvent
from app.models.mvp_wallet import ProviderWallet, WalletTransaction
from app.schemas.mvp_activity import ActivityMetadata
from app.schemas.mvp_artisan import ArtisanBusiness
from app.schemas.mvp_guide import GuidePackage, GuideProfile
from app.schemas.mvp_rental import RentalMetadata
from app.routers.provider_registration import get_upload_directory
from app.services import mvp_wallet
from app.services.community_posts import get_community_upload_dir
from app.services.mvp_homestay import SRI_LANKA, utc_naive
from app.services.mvp_listing_verification import PHOTO_PREFIX
from scripts.seed_academic_mvp import verify_target

PHOTO_SOURCE_DIR = ROOT / "uploads" / "academic-mvp-seed-photos"
MANIFEST_PATH = PHOTO_SOURCE_DIR / "manifest.json"
RECEIPT_PATH = ROOT / "uploads" / ".complete-demo-seed.json"
NOTICE = "Academic demo only. No real business verification or reservation is implied."

# All 25 Sri Lankan districts with accurate coordinates (Northern & Eastern prioritized)
LOCATIONS = {
    "Jaffna": [
        ("Jaffna Town", 9.6615, 80.0255),
        ("Nallur", 9.6744, 80.0294),
        ("Point Pedro", 9.8167, 80.2333),
        ("Kayts", 9.6997, 79.8736),
    ],
    "Kilinochchi": [("Kilinochchi", 9.3961, 80.3982), ("Iranamadu", 9.3167, 80.4333)],
    "Mannar": [("Mannar", 8.9770, 79.9090), ("Talaimannar", 9.1047, 79.7261)],
    "Mullaitivu": [("Mullaitivu", 9.2671, 80.8143), ("Nayaru", 9.1464, 80.8614)],
    "Vavuniya": [("Vavuniya", 8.7514, 80.4971), ("Omanthai", 8.8478, 80.4925)],
    "Trincomalee": [
        ("Trincomalee", 8.5778, 81.2289),
        ("Nilaveli", 8.6833, 81.1925),
        ("Uppuveli", 8.6119, 81.2147),
    ],
    "Batticaloa": [
        ("Batticaloa", 7.7102, 81.6924),
        ("Pasikudah", 7.9261, 81.5639),
        ("Kallady", 7.7131, 81.7111),
    ],
    "Ampara": [("Arugam Bay", 6.8414, 81.8364), ("Kalmunai", 7.4167, 81.8167)],
    "Colombo": [("Colombo 03", 6.9147, 79.8543), ("Mount Lavinia", 6.8301, 79.8636)],
    "Gampaha": [("Negombo", 7.2083, 79.8358)],
    "Kalutara": [("Bentota", 6.4259, 79.9957)],
    "Kandy": [("Kandy", 7.2906, 80.6337), ("Peradeniya", 7.2698, 80.5938)],
    "Matale": [("Sigiriya", 7.9570, 80.7603), ("Dambulla", 7.8731, 80.6517)],
    "Nuwara Eliya": [("Nuwara Eliya", 6.9497, 80.7891)],
    "Galle": [("Galle Fort", 6.0269, 80.2170), ("Unawatuna", 6.0174, 80.2489)],
    "Matara": [("Mirissa", 5.9483, 80.4716), ("Weligama", 5.9750, 80.4297)],
    "Hambantota": [("Tissamaharama", 6.2833, 81.2833)],
    "Kurunegala": [("Kurunegala", 7.4863, 80.3623)],
    "Puttalam": [("Kalpitiya", 8.2333, 79.7667)],
    "Anuradhapura": [("Anuradhapura", 8.3122, 80.4131)],
    "Polonnaruwa": [("Polonnaruwa", 7.9403, 81.0188)],
    "Badulla": [("Ella", 6.8667, 81.0466), ("Bandarawela", 6.8329, 80.9855)],
    "Monaragala": [("Wellawaya", 6.7369, 81.1028)],
    "Ratnapura": [("Ratnapura", 6.6828, 80.3992)],
    "Kegalle": [("Kitulgala", 6.9892, 80.4178)],
}

# 97 new listings distributed across all 25 districts (Northern & Eastern prioritized)
DISTRICT_PLAN = [
    # 13 previously empty districts first (guaranteed >= 1 each)
    "Gampaha", "Kalutara", "Matale", "Nuwara Eliya", "Matara", "Hambantota",
    "Kurunegala", "Puttalam", "Polonnaruwa", "Monaragala", "Ratnapura", "Kegalle", "Badulla",
    # Northern & Eastern priority wave (~55 listings)
    "Jaffna", "Jaffna", "Jaffna", "Jaffna", "Jaffna", "Jaffna", "Jaffna", "Jaffna",
    "Jaffna", "Jaffna", "Kilinochchi", "Kilinochchi", "Kilinochchi", "Kilinochchi", "Kilinochchi",
    "Mannar", "Mannar", "Mannar", "Mannar", "Mannar", "Mullaitivu", "Mullaitivu",
    "Mullaitivu", "Mullaitivu", "Mullaitivu", "Vavuniya", "Vavuniya", "Vavuniya", "Vavuniya", "Vavuniya",
    "Trincomalee", "Trincomalee", "Trincomalee", "Trincomalee", "Trincomalee", "Trincomalee",
    "Trincomalee", "Trincomalee", "Batticaloa", "Batticaloa", "Batticaloa", "Batticaloa",
    "Batticaloa", "Batticaloa", "Batticaloa", "Batticaloa", "Ampara", "Ampara",
    "Ampara", "Ampara", "Ampara", "Ampara", "Ampara", "Ampara",
    # Secondary tourist hubs
    "Matale", "Nuwara Eliya", "Matara", "Hambantota", "Puttalam", "Polonnaruwa",
    "Gampaha", "Kalutara", "Badulla", "Kandy", "Kandy", "Galle", "Galle",
    "Colombo", "Colombo", "Anuradhapura", "Anuradhapura", "Kurunegala", "Ratnapura", "Kegalle",
    "Jaffna", "Trincomalee", "Batticaloa", "Ampara", "Mannar", "Kilinochchi",
    "Mullaitivu", "Vavuniya", "Jaffna", "Trincomalee", "Batticaloa", "Ampara",
    "Matara", "Matale", "Nuwara Eliya", "Badulla",
]

CATEGORY_COUNTS = [
    ("homestay", 23),
    ("adventure", 18),
    ("guide", 9),
    ("bike", 4),
    ("bicycle", 14),
    ("artisan", 29),
]

TITLES = {
    "homestay": [
        "Palmyrah Courtyard Stay", "Lagoon Breeze Villa", "Heritage Veranda House",
        "Coral Coast Guest Cottage", "Mango Grove Homestay", "Hillside Tea Bungalow",
        "Fort Lane Residence", "Paddy View Family Home", "Kite Bay Eco Lodge",
        "Ancient Tankside Retreat", "Spice Garden Homestay", "Riverbend Timber Cabin",
        "Lotus Pond Rest", "Harbour View Quarters", "Cinnamon Estate Villa",
        "Coconut Grove Cottage", "Misty Peak Homestay", "Sandy Bay Residence",
        "Emerald Valley Lodge", "Sunlit Courtyard Home", "Banyan Shade Guesthouse",
        "Surfside Timber Stay", "Temple Walk Homestay",
    ],
    "adventure": [
        "Mangrove Lagoon Kayaking", "Sunrise Lagoon Paddle", "Coral Reef Snorkel Safari",
        "Surf Lesson at Arugam", "Horton Cloud Forest Hike", "Knuckles Ridge Trek",
        "Yala Dawn Wildlife Drive", "Kitulgala Whitewater Rafting", "Kalpitiya Dolphin Watch",
        "Pigeon Island Reef Dive", "Paddy Trail Camping Night", "Sigiriya Countryside Cycle",
        "Kandy Spice & Tea Walk", "Polonnaruwa Heritage Trail", "Batticaloa Boat Excursion",
        "Mannar Birding Expedition", "Ella Rock Guided Ascent", "Waterfall Abseil Adventure",
    ],
    "guide": [
        "Northern Heritage Specialist", "Eastern Coast Eco Guide", "Cultural Triangle Historian",
        "Galle Fort Walking Guide", "Highland Tea & Trail Guide", "Wildlife & Birding Escort",
        "Jaffna Culinary & Temple Guide", "Lagoon & Island Explorer", "Kandy Royal Heritage Guide",
    ],
    "bike": [
        "Honda Dio 110 Scooter", "Bajaj Pulsar 150 Touring", "TVS Ntorq 125 City",
        "Yamaha FZ-S 150 Cruiser",
    ],
    "bicycle": [
        "TrailBlazer 29er Mountain", "Coastal City Step-Through", "Hybrid Commuter 21-Speed",
        "Touring Gravel Bicycle", "Lagoon Cruiser Single", "Fort Heritage Dutch Bike",
        "Hill Climb MTB Pro", "Lightweight Alloy Road", "Pannier Touring 27.5",
        "Eco Village Comfort Bike", "Beachfront Fat-Tire", "Sunrise Trail Hardtail",
        "Urban Folding Commuter", "Heritage Basket Bicycle",
    ],
    "artisan": [
        "Palmyrah Leaf Craft Studio", "Red Clay Pottery Workshop", "Handloom Cotton Weavers",
        "Ceylon Batik Dye House", "Brass Lamp Foundry", "Mask & Wood Carving Guild",
        "Coconut Shell Art Collective", "Cinnamon & Spice Mill", "Reed Mat Weaving House",
        "Terracotta Planter Kiln", "Jaffna Palmyrah Treacle Co-op", "Kandyan Silver Craft",
        "Natural Indigo Textile Hub", "Bamboo Basketry Studio", "Lacquerware Artisan Shop",
        "Coir Rope & Mat Works", "Stoneware Tea Set Studio", "Herbal Oil Press Collective",
        "Sea Shell Jewelry Craft", "Traditional Drum Makers", "Palm Jaggery Kitchen",
        "Hand-Painted Ceramic Tiles", "Woven Cane Furniture Hub", "Artisan Batik Sarong House",
        "Clay Lamp & Urn Kiln", "Ceylon Woodcraft Gallery", "Handspun Cotton Studio",
        "Village Spice & Pickle Co-op", "Copper & Brassware Guild",
    ],
}

PRICES = {
    "homestay": [6500, 7800, 9200, 11500, 14000, 8500, 10500, 12800],
    "adventure": [3500, 4800, 6200, 7500, 9000, 5500, 8200],
    "guide": [5000, 6500, 8000, 9500],
    "bike": [2800, 3500, 3200, 4200],
    "bicycle": [900, 1100, 1400, 1600, 1200],
    "artisan": [1800, 2500, 3400, 4500, 2200, 3900],
}

COMMUNITY_CAPTIONS = [
    "[DEMO-P2] Morning breeze by Jaffna Fort walls — peaceful heritage walk before the sun peaks. #Jaffna #CeylonGo",
    "[DEMO-P2] Crystal clear water off Nilaveli Beach today. Great visibility for snorkeling! #Trincomalee #SriLanka",
    "[DEMO-P2] Kayaking through calm Batticaloa mangrove channels at sunrise. #Batticaloa #EcoTravel",
    "[DEMO-P2] Freshly thrown terracotta pots drying in the courtyard in Vavuniya. #SriLankanCrafts #Artisan",
    "[DEMO-P2] Watching the train cross Nine Arch Bridge in Ella — always worth the early hike. #Ella #HillCountry",
    "[DEMO-P2] Golden hour from Galle Fort ramparts looking over the lighthouse. #GalleFort #SouthernCoast",
    "[DEMO-P2] Cycling past lotus tanks in Anuradhapura on a quiet morning loop. #Anuradhapura #SlowTravel",
    "[DEMO-P2] Migratory birds resting along Mannar island causeway. #Mannar #NorthernProvince",
    "[DEMO-P2] Handloom cotton weavers in Batticaloa crafting vibrant sarongs. #Handloom #SupportLocal",
    "[DEMO-P2] Cool mist rolling across Nuwara Eliya tea slopes after afternoon rain. #NuwaraEliya #TeaCountry",
    "[DEMO-P2] Surfing clean morning swells at Arugam Bay before breakfast. #ArugamBay #Ampara",
    "[DEMO-P2] Exploring ancient stone carvings at Polonnaruwa with a local historian. #Polonnaruwa #Heritage",
    "[DEMO-P2] Lagoon crab curry and freshly pressed palmyrah juice in Jaffna Town. #JaffnaFood #CeylonGo",
    "[DEMO-P2] Sunset catamaran sails anchored off Kalpitiya peninsula. #Kalpitiya #Puttalam",
    "[DEMO-P2] Spotted elephants near the tank edge at dawn in Tissamaharama. #Yala #Wildlife",
    "[DEMO-P2] Traditional wood carving workshop outside Kandy — incredible detail. #Kandy #Artisan",
    "[DEMO-P2] Calm turquoise coves along Pasikudah bay — ideal for family swims. #Pasikudah #EasternCoast",
    "[DEMO-P2] Hiking through Kitulgala rainforest trails after breakfast. #Kitulgala #Adventure",
    "[DEMO-P2] Quiet coastal roads in Mullaitivu — perfect for a morning bicycle ride. #Mullaitivu #NorthernSriLanka",
    "[DEMO-P2] Spice garden tour in Matale learning how Ceylon cinnamon is cured. #Matale #CeylonSpice",
    "[DEMO-P2] Afternoon stroll through Bentota riverbanks and palm groves. #Bentota #Kalutara",
    "[DEMO-P2] Kilinochchi tank sunset reflecting soft orange skies. #Kilinochchi #TravelSriLanka",
    "[DEMO-P2] Negombo lagoon fish market buzzing at sunrise. #Negombo #Gampaha",
    "[DEMO-P2] Gem-cutting and heritage stories in Ratnapura town. #Ratnapura #Sabaragamuwa",
    "[DEMO-P2] Peaceful paddy fields along Wellawaya countryside lanes. #Monaragala #Uva",
    "[DEMO-P2] Climbing Kurunegala rock viewpoint for panoramic town views. #Kurunegala #NorthWestern",
    "[DEMO-P2] Mirissa headland walk with ocean spray and sea breeze. #Mirissa #Matara",
]


def load_unique_images() -> dict[str, list[dict]]:
    if not MANIFEST_PATH.is_file():
        raise RuntimeError(f"Missing image manifest: {MANIFEST_PATH}")
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_cat: dict[str, list[dict]] = {}
    seen_hashes: set[str] = set()
    for fname, meta in sorted(manifest.items()):
        fpath = PHOTO_SOURCE_DIR / fname
        if not fpath.is_file():
            raise RuntimeError(f"Missing staged image: {fpath}")
        with Image.open(fpath) as im:
            im.verify()
        digest = hashlib.sha256(fpath.read_bytes()).hexdigest()
        if digest in seen_hashes:
            raise RuntimeError(f"Duplicate SHA-256 detected in staged images: {fname}")
        seen_hashes.add(digest)
        cat = meta["category"]
        by_cat.setdefault(cat, []).append({"filename": fname, "path": fpath, "sha256": digest})
    for cat, needed in CATEGORY_COUNTS:
        have = len(by_cat.get(cat, []))
        if have < needed:
            raise RuntimeError(f"Insufficient unique images for {cat}: have {have}, need {needed}")
    if len(by_cat.get("community", [])) < 27:
        raise RuntimeError(
            f"Insufficient unique images for community: have {len(by_cat.get('community', []))}, need 27"
        )
    return by_cat


def copy_image(src: Path, dest_dir: Path, dest_name: str, created_files: list[Path]) -> str:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = (dest_dir / dest_name).resolve()
    if not dest.is_relative_to(dest_dir.resolve()):
        raise RuntimeError(f"Unsafe destination path: {dest}")
    if not dest.exists():
        shutil.copyfile(src, dest)
        created_files.append(dest)
    return dest_name


def _ensure_wallet(db: Session, provider_id: int, now_dt: datetime) -> ProviderWallet:
    wallet = mvp_wallet.get_wallet(db, provider_id, lock=True)
    if wallet is None:
        wallet = ProviderWallet(
            provider_id=provider_id,
            balance=Decimal("0.00"),
            free_bookings_used=0,
            created_at=now_dt,
            updated_at=now_dt,
        )
        db.add(wallet)
        db.flush()
    return wallet


def run(apply: bool) -> None:
    images_by_cat = load_unique_images()
    print(
        "Validated unique staged images:",
        {k: len(v) for k, v in images_by_cat.items()},
    )
    if not apply:
        print("Dry run complete. Use --apply to seed CeylonGoDB.")
        return

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    created_files: list[Path] = []
    now_dt = utc_naive(datetime.now(UTC))
    base_day = datetime.now(SRI_LANKA).date() + timedelta(days=3)

    upload_dir = Path(get_upload_directory()).resolve()
    comm_dir = Path(get_community_upload_dir()).resolve()
    demo_pw_hash = hash_password(secrets.token_urlsafe(16) + "A1!")

    try:
        with engine.execution_options(isolation_level="SERIALIZABLE").begin() as conn:
            verify_target(conn)
            with Session(bind=conn) as db:
                # 1. Seed 8 new demo Service Providers (provider16..provider23)
                provider_specs = [
                    ("ceylongo.provider16@example.com", "[DEMO] Jaffna Heritage Ventures", "Jaffna", "approved"),
                    ("ceylongo.provider17@example.com", "[DEMO] Trinco Coastal Stays", "Trincomalee", "approved"),
                    ("ceylongo.provider18@example.com", "[DEMO] Batticaloa Lagoon Tours", "Batticaloa", "approved"),
                    ("ceylongo.provider19@example.com", "[DEMO] Highland Trail Collective", "Nuwara Eliya", "approved"),
                    ("ceylongo.provider20@example.com", "[DEMO] Southern Craft & Cycle", "Matara", "approved"),
                    ("ceylongo.provider21@example.com", "[DEMO] Cultural Triangle Guides", "Matale", "approved"),
                    ("ceylongo.provider22@example.com", "[DEMO] Mannar Island Rentals (Pending)", "Mannar", "pending"),
                    ("ceylongo.provider23@example.com", "[DEMO] Sabaragamuwa Gem Tours (Rejected)", "Ratnapura", "rejected"),
                ]
                approved_providers: list[MVPProviderProfile] = []
                for idx, (email, bname, dist, vstatus) in enumerate(provider_specs, start=16):
                    user = db.scalar(select(MVPUser).where(MVPUser.email == email))
                    if user is None:
                        user = MVPUser(
                            email=email,
                            full_name=f"Demo Provider {idx}",
                            role="provider",
                            hashed_password=demo_pw_hash,
                            is_active=True,
                            created_at=now_dt,
                            updated_at=now_dt,
                        )
                        db.add(user)
                        db.flush()
                    prof = db.scalar(select(MVPProviderProfile).where(MVPProviderProfile.user_id == user.id))
                    if prof is None:
                        reg_details = json.dumps(
                            {
                                "provider_type": "homestay" if idx % 2 == 0 else "adventure",
                                "business_district": dist,
                                "synthetic_demo": True,
                            }
                        )
                        prof = MVPProviderProfile(
                            user_id=user.id,
                            business_name=bname,
                            phone=f"077{1000000 + idx}",
                            district=dist,
                            verification_status=vstatus,
                            submitted_at=now_dt,
                            decided_at=now_dt if vstatus != "pending" else None,
                            decision_reason=(
                                "[DEMO] Incomplete business registration details"
                                if vstatus == "rejected"
                                else None
                            ),
                            registration_details=reg_details,
                            created_at=now_dt,
                            updated_at=now_dt,
                        )
                        db.add(prof)
                        db.flush()
                    if vstatus == "approved":
                        approved_providers.append(prof)
                        wallet = _ensure_wallet(db, prof.id, now_dt)
                        if wallet.balance == Decimal("0.00"):
                            mvp_wallet.top_up(
                                db,
                                wallet,
                                Decimal("5000.00"),
                                str(uuid5(NAMESPACE_DNS, f"p2-topup-{prof.id}")),
                                "success",
                            )

                # Include existing approved providers for broad booking/listing distribution
                all_approved_providers = db.scalars(
                    select(MVPProviderProfile).where(MVPProviderProfile.verification_status == "approved")
                ).all()
                all_travelers = db.scalars(
                    select(MVPUser).where(
                        MVPUser.role == "traveler",
                        MVPUser.email.like("%@example.com"),
                        MVPUser.is_active == True,  # noqa: E712
                    )
                ).all()

                # 2. Seed 97 new Listings + Units + Slots + Verification + Unique Media
                dist_cursor = 0
                new_listings: list[MVPListing] = []
                loc_counters: dict[str, int] = {}
                for cat, count in CATEGORY_COUNTS:
                    cat_imgs = images_by_cat[cat]
                    cat_titles = TITLES[cat]
                    cat_prices = PRICES[cat]
                    for i in range(count):
                        district = DISTRICT_PLAN[dist_cursor % len(DISTRICT_PLAN)]
                        dist_cursor += 1
                        spots = LOCATIONS[district]
                        spot_idx = loc_counters.get(district, 0)
                        loc_counters[district] = spot_idx + 1
                        locality, lat, lon = spots[spot_idx % len(spots)]
                        # Slight deterministic jitter so map pins in same town don't stack identically
                        lat_v = Decimal(f"{lat + (spot_idx % 5) * 0.0021:.6f}")
                        lon_v = Decimal(f"{lon + (spot_idx % 4) * 0.0019:.6f}")

                        title = f"[DEMO-P2] {district} {cat_titles[i]}"
                        existing_l = db.scalar(select(MVPListing).where(MVPListing.title == title))
                        if existing_l is not None:
                            new_listings.append(existing_l)
                            continue

                        prov = approved_providers[i % len(approved_providers)]
                        price = Decimal(str(cat_prices[i % len(cat_prices)]))

                        # Admin listing verification scenarios: 2 pending, 1 rejected
                        approval_status = "approved"
                        is_active = True
                        decision_reason = None
                        if cat == "homestay" and i == count - 1:
                            approval_status, is_active = "pending", False
                        elif cat == "artisan" and i == count - 1:
                            approval_status, is_active = "pending", False
                        elif cat == "adventure" and i == count - 1:
                            approval_status, is_active = "rejected", False
                            decision_reason = "[DEMO] Safety equipment checklist incomplete."

                        listing = MVPListing(
                            provider_id=prov.id,
                            category=cat,
                            title=title,
                            description=f"{cat_titles[i]} in {locality}, {district}. {NOTICE}",
                            district=district,
                            locality=locality,
                            latitude=lat_v,
                            longitude=lon_v,
                            price=price,
                            currency="LKR",
                            approval_status=approval_status,
                            is_active=is_active,
                            submitted_at=now_dt,
                            decided_at=now_dt if approval_status != "pending" else None,
                            decision_reason=decision_reason,
                            homestay_metadata=(
                                json.dumps({"amenities": ["Wi-Fi", "Breakfast", "Parking"], "max_guests": 4})
                                if cat == "homestay"
                                else None
                            ),
                            created_at=now_dt,
                            updated_at=now_dt,
                        )
                        db.add(listing)
                        db.flush()

                        # Unique image copied to identity_documents/seed_demo_<cat>_<i+1>.jpg
                        src_img = cat_imgs[i]["path"]
                        dest_name = f"seed_demo_{cat}_{i + 1:03d}.jpg"
                        copy_image(src_img, upload_dir, dest_name, created_files)
                        db.add(
                            MVPListingMedia(
                                listing_id=listing.id,
                                storage_key=f"{PHOTO_PREFIX}{dest_name}",
                                sort_order=0,
                                alt_text=f"Demo photo for {title}"[:160],
                                is_visible=True,
                                created_at=now_dt,
                            )
                        )

                        # Category-specific inventory, slots, and verification metadata
                        ver_details: dict = {"files": []}
                        if cat == "homestay":
                            ver_details["homestay"] = {
                                "amenities": ["Wi-Fi", "Breakfast", "Garden"],
                                "house_rules": "Check-in 2 PM, Check-out 11 AM",
                            }
                            for r_idx in range(1, 3):
                                unit = MVPInventoryUnit(
                                    listing_id=listing.id,
                                    provider_id=prov.id,
                                    label=f"Room {r_idx}",
                                    capacity=2 if r_idx == 1 else 4,
                                    is_active=True,
                                    room_metadata=json.dumps(
                                        {"nightly_price": str(price + (r_idx - 1) * 1500), "beds": r_idx}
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
                                            starts_at=datetime.combine(s_day, time(14, 0)),
                                            ends_at=datetime.combine(s_day + timedelta(days=1), time(11, 0)),
                                            capacity=1,
                                            is_open=True,
                                        )
                                    )
                        elif cat == "adventure":
                            activity_categories = [
                                "hiking-trekking",
                                "wildlife-safari",
                                "water-activities",
                                "adventure-sports",
                                "cycling",
                                "cultural-village",
                                "food-cooking",
                                "nature-eco",
                            ]
                            ver_details["activity"] = ActivityMetadata(
                                category=activity_categories[i % len(activity_categories)],
                                meeting_point=f"{locality}, {district}",
                                duration_minutes=180,
                                min_participants=1,
                                max_participants=8,
                            ).model_dump(mode="json")
                            unit = MVPInventoryUnit(
                                listing_id=listing.id,
                                provider_id=prov.id,
                                label="Activity group",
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
                        elif cat == "guide":
                            ver_details["guide"] = GuideProfile(
                                years_of_experience=4 + (i % 6),
                                categories=["cultural_heritage", "adventure_nature"],
                                languages=[
                                    {"language_code": "en", "language_name": "English", "proficiency_level": "fluent", "is_primary": True},
                                    {"language_code": "ta", "language_name": "Tamil", "proficiency_level": "conversational", "is_primary": False},
                                    {"language_code": "si", "language_name": "Sinhala", "proficiency_level": "native", "is_primary": False},
                                ],
                                service_areas=[
                                    {"province": district, "district": district, "city": locality, "is_primary": True}
                                ],
                            ).model_dump(mode="json")
                            for p_idx, (ptype, mult) in enumerate(
                                [("per_person", Decimal("1")), ("per_group", Decimal("1.5"))], start=1
                            ):
                                pkg_title = f"{district} {'Full-Day' if p_idx == 1 else 'Group'} Tour"
                                pkg_obj = GuidePackage(
                                    title=pkg_title,
                                    description=f"Guided {district} itinerary around {locality}.",
                                    duration_hours=8,
                                    pricing_type=ptype,
                                    price=price * mult,
                                    max_people=6,
                                    meeting_point=f"{locality} center (demo meeting point)",
                                )
                                pkg = {
                                    "guide_package": pkg_obj.model_dump(
                                        mode="json", exclude={"title", "max_people", "is_active"}
                                    )
                                }
                                unit = MVPInventoryUnit(
                                    listing_id=listing.id,
                                    provider_id=prov.id,
                                    label=pkg_title,
                                    capacity=6,
                                    is_active=True,
                                    room_metadata=json.dumps(pkg),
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
                                            ends_at=datetime.combine(s_day, time(17, 0)),
                                            capacity=1,
                                            is_open=True,
                                        )
                                    )
                        elif cat in ("bike", "bicycle"):
                            ver_details["rental"] = RentalMetadata(
                                subtype="scooter" if cat == "bike" and i % 2 == 0 else ("motorcycle" if cat == "bike" else "city"),
                                transmission="automatic" if cat == "bike" and i % 2 == 0 else ("manual" if cat == "bike" else "single_speed"),
                                seating_capacity=2 if cat == "bike" else 1,
                                fuel_type="petrol" if cat == "bike" else None,
                                pickup_name=f"{locality} {'Motorbike' if cat == 'bike' else 'Bicycle'} Hub",
                            ).model_dump(mode="json")
                            unit = MVPInventoryUnit(
                                listing_id=listing.id,
                                provider_id=prov.id,
                                label=f"{cat.title()} Unit 1",
                                capacity=1,
                                is_active=True,
                            )
                            db.add(unit)
                            db.flush()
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
                        elif cat == "artisan":
                            ver_details["artisan"] = ArtisanBusiness(
                                craft_category="Local Handicraft",
                                business_type="Artisan Workshop & Store",
                            ).model_dump(mode="json")
                            ver_details["products"] = [
                                {
                                    "id": 1,
                                    "title": f"{cat_titles[i]} Signature Piece",
                                    "price_lkr": str(price),
                                    "is_available": True,
                                }
                            ]

                        db.add(MVPListingVerification(listing_id=listing.id, details=json.dumps(ver_details)))
                        db.flush()
                        new_listings.append(listing)

                # 3. Seed 27 Visible Community Posts + Comments + Likes + Saves + 3 Moderation Reports
                comm_imgs = images_by_cat["community"]
                seeded_posts: list[MVPCommunityPost] = []
                for idx in range(27):
                    body = COMMUNITY_CAPTIONS[idx]
                    existing_p = db.scalar(select(MVPCommunityPost).where(MVPCommunityPost.body == body))
                    if existing_p is not None:
                        seeded_posts.append(existing_p)
                        continue
                    author = all_travelers[idx % len(all_travelers)]
                    post = MVPCommunityPost(
                        author_id=author.id,
                        body=body,
                        visibility="visible",
                        created_at=now_dt - timedelta(hours=idx + 1),
                        updated_at=now_dt - timedelta(hours=idx + 1),
                    )
                    db.add(post)
                    db.flush()
                    dest_name = f"seed_demo_post_{idx + 1:03d}.jpg"
                    copy_image(comm_imgs[idx]["path"], comm_dir, dest_name, created_files)
                    db.add(
                        MVPCommunityPostMedia(
                            post_id=post.id,
                            storage_key=f"community/{dest_name}",
                            media_type="image",
                            content_type="image/jpeg",
                            alt_text=f"Sri Lanka travel scene {idx + 1}",
                            display_order=0,
                            is_visible=True,
                            created_at=now_dt,
                        )
                    )
                    commenter = all_travelers[(idx + 1) % len(all_travelers)]
                    db.add(
                        MVPCommunityComment(
                            post_id=post.id,
                            author_id=commenter.id,
                            body="[DEMO-P2] Great recommendation! Adding this stop to our itinerary.",
                            visibility="visible",
                            created_at=now_dt,
                            updated_at=now_dt,
                        )
                    )
                    for l_off in range(2):
                        liker = all_travelers[(idx + l_off + 2) % len(all_travelers)]
                        db.add(MVPCommunityPostLike(post_id=post.id, user_id=liker.id, created_at=now_dt))
                    if idx < 15:
                        saver = all_travelers[(idx + 4) % len(all_travelers)]
                        db.add(MVPCommunitySavedPost(user_id=saver.id, post_id=post.id, created_at=now_dt))
                    seeded_posts.append(post)

                if db.scalar(text("SELECT COUNT(*) FROM community_reports")) == 0 and len(seeded_posts) >= 3:
                    admin_user = db.scalar(select(MVPUser).where(MVPUser.role.in_(("admin", "super_admin"))))
                    rep_specs = [
                        (seeded_posts[0].id, "spam", "pending", None),
                        (seeded_posts[1].id, "misleading", "dismissed", "[DEMO] Verified as harmless travel tip"),
                        (seeded_posts[2].id, "inappropriate", "resolved", "[DEMO] Reviewed and warning issued"),
                    ]
                    for r_idx, (pid, rsn, rst, rnote) in enumerate(rep_specs):
                        db.add(
                            MVPCommunityReport(
                                reporter_id=all_travelers[(r_idx + 5) % len(all_travelers)].id,
                                entity_type="post",
                                entity_id=pid,
                                reason=rsn,
                                description=f"[DEMO-P2] Synthetic moderation test report ({rst}).",
                                status=rst,
                                reviewed_by=admin_user.id if admin_user and rst != "pending" else None,
                                review_notes=rnote,
                                reviewed_at=now_dt if rst != "pending" else None,
                                created_at=now_dt,
                            )
                        )

                # 4. Seed 82 Bookings across all statuses + Payments + Wallet Commissions
                bookable_listings = db.scalars(
                    select(MVPListing).where(
                        MVPListing.approval_status == "approved",
                        MVPListing.is_active == True,  # noqa: E712
                        MVPListing.category != "artisan",
                    )
                ).all()
                # Status plan for 82 bookings: 20 pending, 26 confirmed, 18 completed, 10 cancelled, 8 rejected
                status_plan = (
                    ["pending"] * 20
                    + ["confirmed"] * 26
                    + ["completed"] * 18
                    + ["cancelled"] * 10
                    + ["rejected"] * 8
                )
                for b_idx, target_status in enumerate(status_plan):
                    req_key = str(uuid5(NAMESPACE_DNS, f"p2-seed-booking-{b_idx + 1:03d}"))
                    existing_b = db.scalar(select(MVPBooking).where(MVPBooking.request_key == req_key))
                    if existing_b is not None:
                        continue
                    listing = bookable_listings[b_idx % len(bookable_listings)]
                    traveler = all_travelers[b_idx % len(all_travelers)]
                    slot = db.scalar(
                        select(MVPAvailabilitySlot).where(MVPAvailabilitySlot.listing_id == listing.id)
                    )
                    if slot is None:
                        continue
                    starts = slot.starts_at + timedelta(days=(b_idx % 20))
                    ends = starts + timedelta(days=1)
                    amount = listing.price if listing.price and listing.price > 0 else Decimal("5000.00")

                    # Ensure provider wallet has enough balance for 10% commission if past 3 free bookings
                    wallet = _ensure_wallet(db, listing.provider_id, now_dt)
                    if target_status in ("confirmed", "completed", "cancelled") and wallet.balance < Decimal("2000.00"):
                        mvp_wallet.top_up(
                            db,
                            wallet,
                            Decimal("5000.00"),
                            str(uuid5(NAMESPACE_DNS, f"p2-auto-topup-{listing.provider_id}-{b_idx}")),
                            "success",
                        )

                    booking = MVPBooking(
                        listing_id=listing.id,
                        traveler_id=traveler.id,
                        request_key=req_key,
                        request_hash=hashlib.sha256(req_key.encode()).digest(),
                        starts_at=starts,
                        ends_at=ends,
                        quantity=1,
                        total_amount=amount,
                        currency="LKR",
                        status="pending",
                        created_at=now_dt,
                        updated_at=now_dt,
                    )
                    db.add(booking)
                    db.flush()

                    db.add(
                        MVPBookingAllocation(
                            booking_id=booking.id,
                            slot_id=slot.id,
                            listing_id=listing.id,
                            quantity=1,
                            reserved_at=now_dt,
                            released_at=now_dt if target_status in ("cancelled", "rejected") else None,
                        )
                    )
                    db.add(
                        MVPBookingStatusHistory(
                            booking_id=booking.id,
                            actor_user_id=traveler.id,
                            from_status=None,
                            to_status="pending",
                            reason="[DEMO-P2] Booking created",
                            occurred_at=now_dt,
                        )
                    )

                    prov_user_id = listing.provider.user_id
                    if target_status in ("confirmed", "completed"):
                        mvp_wallet.charge(db, booking, wallet)
                        booking.status = "confirmed"
                        db.add(
                            MVPBookingStatusHistory(
                                booking_id=booking.id,
                                actor_user_id=prov_user_id,
                                from_status="pending",
                                to_status="confirmed",
                                reason="[DEMO-P2] Provider confirmed",
                                occurred_at=now_dt,
                            )
                        )
                        if target_status == "completed":
                            booking.status = "completed"
                            db.add(
                                MVPBookingStatusHistory(
                                    booking_id=booking.id,
                                    actor_user_id=prov_user_id,
                                    from_status="confirmed",
                                    to_status="completed",
                                    reason="[DEMO-P2] Stay/service completed",
                                    occurred_at=now_dt,
                                )
                            )
                        # Payment: mix simulated & at_location
                        method = "simulated" if b_idx % 2 == 0 else "at_location"
                        p_status = "demo_succeeded" if method == "simulated" else "unpaid"
                        pkey = str(uuid5(NAMESPACE_DNS, f"p2-pay-{booking.id}"))
                        db.add(
                            MVPBookingPayment(
                                booking_id=booking.id,
                                request_key=pkey,
                                request_hash=hashlib.sha256(pkey.encode()).digest(),
                                attempt_no=1,
                                method=method,
                                status=p_status,
                                display_amount=amount,
                                currency="LKR",
                                created_at=now_dt,
                                resolved_at=now_dt if method == "simulated" else None,
                            )
                        )
                    elif target_status == "cancelled":
                        # Alternate pre-confirm vs post-confirm cancellation (testing commission refund)
                        if b_idx % 2 == 0:
                            mvp_wallet.charge(db, booking, wallet)
                            booking.status = "confirmed"
                            db.add(
                                MVPBookingStatusHistory(
                                    booking_id=booking.id,
                                    actor_user_id=prov_user_id,
                                    from_status="pending",
                                    to_status="confirmed",
                                    reason="[DEMO-P2] Provider confirmed",
                                    occurred_at=now_dt,
                                )
                            )
                            mvp_wallet.refund(db, booking)
                        prev = booking.status
                        booking.status = "cancelled"
                        db.add(
                            MVPBookingStatusHistory(
                                booking_id=booking.id,
                                actor_user_id=traveler.id,
                                from_status=prev,
                                to_status="cancelled",
                                reason="[DEMO-P2] Traveler cancelled",
                                occurred_at=now_dt,
                            )
                        )
                    elif target_status == "rejected":
                        booking.status = "rejected"
                        db.add(
                            MVPBookingStatusHistory(
                                booking_id=booking.id,
                                actor_user_id=prov_user_id,
                                from_status="pending",
                                to_status="rejected",
                                reason="[DEMO-P2] Unavailable dates",
                                occurred_at=now_dt,
                            )
                        )

                # 5. Personalized Recommendation activity events for opted-in demo travelers only
                # Ensure 3 demo (@example.com) travelers have behavioral_personalization=True
                for demo_t in all_travelers[:3]:
                    ts = db.get(TravelerSettings, demo_t.id)
                    if ts is None:
                        db.add(
                            TravelerSettings(
                                user_id=demo_t.id,
                                behavioral_personalization=True,
                            )
                        )
                db.flush()

                opted_in_rows = db.scalars(
                    select(TravelerSettings).where(TravelerSettings.behavioral_personalization == True)  # noqa: E712
                ).all()
                opted_in_ids = {
                    row.user_id
                    for row in opted_in_rows
                    if any(t.id == row.user_id for t in all_travelers)
                }
                if db.scalar(text("SELECT COUNT(*) FROM traveler_activity_events")) == 0 and opted_in_ids:
                    opted_list = sorted(opted_in_ids)
                    active_listings = [l for l in new_listings if l.is_active]
                    for e_idx in range(30):
                        tid = opted_list[e_idx % len(opted_list)]
                        sample_l = active_listings[e_idx % len(active_listings)]
                        if e_idx % 2 == 0:
                            fp = hashlib.sha256(f"p2-view-{tid}-{sample_l.id}".encode()).digest()
                            db.add(
                                TravelerActivityEvent(
                                    traveler_id=tid,
                                    event_type="view",
                                    listing_id=sample_l.id,
                                    category=sample_l.category,
                                    search_query=None,
                                    district=sample_l.district,
                                    destination=sample_l.locality,
                                    fingerprint=fp,
                                    created_at=now_dt - timedelta(minutes=e_idx),
                                )
                            )
                        else:
                            q_text = f"{sample_l.district} {sample_l.category}"
                            fp = hashlib.sha256(f"p2-search-{tid}-{q_text}".encode()).digest()
                            db.add(
                                TravelerActivityEvent(
                                    traveler_id=tid,
                                    event_type="search",
                                    listing_id=None,
                                    category=sample_l.category,
                                    search_query=q_text,
                                    district=sample_l.district,
                                    destination=sample_l.locality,
                                    fingerprint=fp,
                                    created_at=now_dt - timedelta(minutes=e_idx),
                                )
                            )

                db.flush()

        RECEIPT_PATH.write_text(
            json.dumps(
                {
                    "seeded_at": now_dt.isoformat(),
                    "created_files": [str(p) for p in created_files],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"SUCCESS: Phase 02 demo seeding committed. New image files written: {len(created_files)}")
    except Exception:
        for p in created_files:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Apply Phase 02 additive demo seed.")
    args = parser.parse_args()
    run(apply=args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
