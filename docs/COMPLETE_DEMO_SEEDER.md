# Complete Demo Dataset Seeder (Phase 02)

Additive, idempotent demo dataset seeding for `CeylonGoDB` (`academic_mvp`), covering all 25 Sri Lankan districts with unique, license-verified Wikimedia Commons imagery.

## Scripts

1. `scripts/fetch_demo_images.py`
   - Downloads and optimizes unique JPEG images (`max 1280px`, EXIF stripped, SHA-256 deduplicated) from Wikimedia Commons (`CC0`, `CC BY`, `Public domain`) into `uploads/academic-mvp-seed-photos/`.
   - Records source URLs, titles, licenses, byte sizes, and SHA-256 checksums in `uploads/academic-mvp-seed-photos/manifest.json`.
   - The tracked attribution manifest is archived at `docs/demo-seed-image-manifest.json`.

2. `scripts/seed_complete_demo.py`
   - Additively seeds `[DEMO-P2]` service providers, homestays, adventures, tour guides, motorbikes, bicycles, artisans, visible community posts, bookings, simulated payments, provider wallets, and recommendation activity events.
   - Validates `listing_verification.details` payloads against `ActivityMetadata`, `GuideProfile`, `RentalMetadata`, and `ArtisanBusiness` Pydantic schemas.
   - Run with `--dry-run` first or `--apply` to commit to `CeylonGoDB`.

3. `scripts/fix_demo_listing_metadata.py`
   - Reusable script to normalize `[DEMO-P2]` `listing_verification.details` JSON records in `CeylonGoDB` against current Pydantic schemas without duplicating listings.

4. `scripts/verify_demo_seeder_images.py`
   - Read-only verification script checking local `uploads/` files, `listing_media` / `community_post_media` DB keys, and live HTTP `200 image/*` responses across all category APIs.
   - Use `--skip-api` for offline DB + file checks, or pass `--base-url http://127.0.0.1:8000` with a running FastAPI server.

## Image Attribution & Licensing

All 124 downloaded demo images (97 listing covers + 27 community post images) are sourced from Wikimedia Commons under `CC0`, `CC BY`, or `Public domain` licenses. Full per-file attribution, source URLs, and SHA-256 checksums are recorded in `docs/demo-seed-image-manifest.json`.
