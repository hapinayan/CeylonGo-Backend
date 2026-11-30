"""Read-only verification of Phase 02 demo seed files, DB media keys, and live HTTP image URLs."""

import argparse
import hashlib
import json
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text
from app.database.mvp_session import MVPSessionLocal


def fetch_json(base_url: str, path: str) -> dict:
    with urllib.request.urlopen(base_url + path, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_all(base_url: str, base_ep: str) -> list[dict]:
    items = []
    before_id = None
    offset = 0
    page = 1
    for _ in range(15):
        sep = "&" if "?" in base_ep else "?"
        if before_id is not None:
            url = f"{base_ep}{sep}limit=50&before_id={before_id}"
        elif page > 1:
            url = f"{base_ep}{sep}limit=50&page={page}"
        elif offset > 0:
            url = f"{base_ep}{sep}limit=50&offset={offset}"
        else:
            url = f"{base_ep}{sep}limit=50"
        data = fetch_json(base_url, url)
        batch = data.get("items") or []
        items.extend(batch)
        if data.get("next_before_id") is not None:
            before_id = data["next_before_id"]
        elif data.get("next_offset") is not None:
            offset = data["next_offset"]
        elif "page" in data and len(batch) > 0 and len(items) < (data.get("total") or 0):
            page += 1
        elif len(batch) == 50 and "page" not in data:
            offset += 50
        else:
            break
        if not batch:
            break
    return items


def check_local_storage() -> None:
    uploads = ROOT / "uploads"
    id_dir = uploads / "identity_documents"
    comm_dir = uploads / "community"
    new_id = [p for p in id_dir.iterdir() if p.is_file() and p.name.startswith("seed_demo_")] if id_dir.exists() else []
    new_comm = [p for p in comm_dir.iterdir() if p.is_file() and p.name.startswith("seed_demo_")] if comm_dir.exists() else []
    all_new = new_id + new_comm
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in all_new]
    dup_count = len(hashes) - len(set(hashes))
    print(f"Seed image files: listings={len(new_id)}, community={len(new_comm)}, duplicate_hashes={dup_count}")

    db = MVPSessionLocal()
    try:
        lm_keys = [r[0] for r in db.execute(text("SELECT storage_key FROM listing_media")).fetchall()]
        missing_lm = [k for k in lm_keys if k.startswith("mvp-photo/") and not (id_dir / k[len("mvp-photo/"):]).is_file()]
        cm_keys = [r[0] for r in db.execute(text("SELECT storage_key FROM community_post_media")).fetchall()]
        missing_cm = [k for k in cm_keys if k.startswith("community/") and not (comm_dir / k[len("community/"):]).is_file()]
        print(f"DB media refs: listing_media={len(lm_keys)} (missing={len(missing_lm)}), community_post_media={len(cm_keys)} (missing={len(missing_cm)})")
    finally:
        db.close()


def check_live_api(base_url: str) -> int:
    endpoints = [
        ("homestay", "/api/v1/homestays", lambda x: [m.get("image_url") for m in (x.get("media") or [])], lambda x: x.get("title", "")),
        ("adventure", "/api/v1/activities", lambda x: [p.get("image_url") for p in (x.get("photos") or [])], lambda x: x.get("title", "")),
        ("guide", "/api/v1/tour-guides", lambda x: [m.get("image_url") for m in ((x.get("listing") or {}).get("media") or [])], lambda x: (x.get("listing") or {}).get("title", "")),
        ("rental", "/api/v1/rental-vehicles", lambda x: [x.get("primary_image_url")] if x.get("primary_image_url") else [], lambda x: x.get("vehicle_name") or x.get("title", "")),
        ("artisan", "/api/v1/artisan-listings", lambda x: [img.get("image_url") for img in (x.get("images") or [])], lambda x: x.get("title", "")),
    ]

    failures = []
    total_listings = 0
    total_ok = 0

    for cat, ep, get_urls, get_title in endpoints:
        items = fetch_all(base_url, ep)
        p2_items = [it for it in items if (get_title(it) or "").startswith("[DEMO-P2]")]
        cat_ok = 0
        for it in p2_items:
            urls = get_urls(it)
            if not urls:
                failures.append((cat, get_title(it), "NO_IMAGE_URL"))
                continue
            url = urls[0]
            full_url = url if url.startswith("http") else base_url + url
            try:
                with urllib.request.urlopen(full_url, timeout=10) as r:
                    ctype = r.headers.get("content-type", "")
                    if r.status == 200 and ctype.startswith("image/"):
                        cat_ok += 1
                    else:
                        failures.append((cat, get_title(it), f"BAD_RESP {r.status} {ctype}"))
            except Exception as exc:
                failures.append((cat, get_title(it), str(exc)))
        total_listings += len(p2_items)
        total_ok += cat_ok
        print(f"{cat}: p2_count={len(p2_items)}, ok={cat_ok}")

    comm_p2 = []
    page = 1
    while True:
        cdata = fetch_json(base_url, f"/api/v1/community/posts?page_size=50&page={page}")
        citems = cdata.get("items") or []
        if not citems:
            break
        for it in citems:
            if "[DEMO-P2]" in (it.get("body") or ""):
                comm_p2.append(it)
        if page >= (cdata.get("total_pages") or 1):
            break
        page += 1

    comm_ok = 0
    for it in comm_p2:
        media = it.get("media") or []
        url = media[0].get("image_url") if media else None
        if not url:
            failures.append(("community", it.get("id"), "NO_IMAGE_URL"))
            continue
        full_url = url if url.startswith("http") else base_url + url
        try:
            with urllib.request.urlopen(full_url, timeout=10) as r:
                ctype = r.headers.get("content-type", "")
                if r.status == 200 and ctype.startswith("image/"):
                    comm_ok += 1
                else:
                    failures.append(("community", it.get("id"), f"BAD_RESP {r.status} {ctype}"))
        except Exception as exc:
            failures.append(("community", it.get("id"), str(exc)))

    print(f"community: p2_count={len(comm_p2)}, ok={comm_ok}")
    print(f"TOTAL listings={total_ok}/{total_listings}, community={comm_ok}/{len(comm_p2)}, failures={len(failures)}")
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify Phase 02 demo seeder media and API responses.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Running FastAPI base URL")
    parser.add_argument("--skip-api", action="store_true", help="Only verify local files and DB media keys")
    args = parser.parse_args()

    check_local_storage()
    if not args.skip_api:
        sys.exit(check_live_api(args.base_url.rstrip("/")))


if __name__ == "__main__":
    main()
