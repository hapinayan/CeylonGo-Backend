"""Download and optimize unique public-domain/CC-licensed Wikimedia Commons demo images."""

import hashlib
import io
import json
import pathlib
import time
import urllib.parse
import urllib.request

from PIL import Image, ImageOps

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "uploads" / "academic-mvp-seed-photos"
OUT_DIR.mkdir(parents=True, exist_ok=True)
MANIFEST_PATH = OUT_DIR / "manifest.json"

ALLOWED_LICENSES = ("CC0", "CC BY", "CC-BY", "Public domain", "PD")
HEADERS = {"User-Agent": "CeylonGoAcademicSeeder/1.0 (https://github.com/hapinayan/CeylonGo-Backend)"}

TARGETS = {
    "homestay": (
        23,
        [
            "tropical bungalow house garden",
            "traditional Sri Lanka house veranda",
            "wooden cottage homestay bedroom",
            "palm tree villa courtyard",
            "tea plantation bungalow Sri Lanka",
            "beachfront cottage tropical",
            "tropical villa garden",
            "hotel room interior bed",
            "Sri Lanka resort cottage",
            "wooden cabin veranda",
            "guesthouse courtyard",
            "eco lodge bungalow",
        ],
    ),
    "adventure": (
        18,
        [
            "kayaking mangrove lagoon",
            "hiking mountain trail Sri Lanka",
            "camping tent forest",
            "scuba diving coral reef",
            "surfing ocean wave",
            "elephant wildlife safari Sri Lanka",
            "whale watching boat ocean",
            "waterfall trekking Sri Lanka",
        ],
    ),
    "guide": (
        9,
        [
            "Sigiriya Sri Lanka travel",
            "Anuradhapura stupa Sri Lanka",
            "Polonnaruwa ruins Sri Lanka",
            "Galle Fort Sri Lanka street",
            "Kandy Temple of the Tooth",
            "Dambulla cave temple Sri Lanka",
        ],
    ),
    "bike": (
        4,
        [
            "motor scooter parked street",
            "touring motorcycle road",
            "150cc motorcycle India",
            "classic motorcycle street",
        ],
    ),
    "bicycle": (
        14,
        [
            "mountain bike outdoor",
            "city bicycle parked",
            "touring bicycle panniers",
            "road bicycle cycling",
            "vintage bicycle basket",
        ],
    ),
    "artisan": (
        29,
        [
            "pottery wheel clay hands",
            "handloom weaving textile",
            "batik fabric craft",
            "basket weaving palm leaf",
            "wood carving mask Sri Lanka",
            "brass lamp handicraft",
            "cinnamon sticks spice Sri Lanka",
            "coconut shell craft",
            "Ceylon tea leaves basket",
        ],
    ),
    "community": (
        27,
        [
            "Jaffna Sri Lanka fort temple",
            "Trincomalee beach Sri Lanka",
            "Batticaloa Sri Lanka lagoon",
            "Ella Nine Arch Bridge Sri Lanka",
            "Mirissa beach Sri Lanka",
            "Nuwara Eliya tea estate",
            "Yala National Park Sri Lanka",
            "Pigeon Island Trincomalee",
            "Mannar Sri Lanka island",
            "Horton Plains Sri Lanka",
        ],
    ),
}


def search_commons(query: str, limit: int = 25):
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "generator": "search",
            "gsrsearch": query,
            "gsrnamespace": "6",
            "gsrlimit": str(limit),
            "prop": "imageinfo",
            "iiprop": "url|mime|extmetadata",
            "iiurlwidth": "1200",
            "format": "json",
        }
    )
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read().decode())
    pages = data.get("query", {}).get("pages", {})
    results = []
    for p in pages.values():
        infos = p.get("imageinfo", [])
        if not infos:
            continue
        info = infos[0]
        mime = info.get("mime", "")
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            continue
        meta = info.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if not any(lic.startswith(ok) or ok in lic for ok in ALLOWED_LICENSES):
            continue
        thumb = info.get("thumburl") or info.get("url")
        author = meta.get("Artist", {}).get("value", "Wikimedia contributor")
        author = author.replace("\n", " ")[:120]
        results.append(
            {
                "title": p.get("title", ""),
                "url": thumb,
                "source": info.get("descriptionurl", ""),
                "license": lic,
                "author": author,
            }
        )
    return results


def download_and_optimize(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read(10 * 1024 * 1024)
    with Image.open(io.BytesIO(raw)) as img:
        img.verify()
    with Image.open(io.BytesIO(raw)) as img:
        if getattr(img, "is_animated", False):
            return None
        if min(img.size) < 300:
            return None
        clean = ImageOps.exif_transpose(img).convert("RGB")
        clean.thumbnail((1280, 1280))
        clean.info.clear()
        out = io.BytesIO()
        clean.save(out, format="JPEG", quality=82, optimize=True)
        return out.getvalue()


def main() -> None:
    seen_hashes = set()
    id_dir = ROOT / "uploads" / "identity_documents"
    if id_dir.exists():
        for p in id_dir.iterdir():
            if p.is_file():
                seen_hashes.add(hashlib.sha256(p.read_bytes()).hexdigest())

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    for v in manifest.values():
        if isinstance(v, dict) and v.get("sha256"):
            seen_hashes.add(v["sha256"])

    used_titles = {v.get("title") for v in manifest.values() if isinstance(v, dict)}

    for cat, (needed, queries) in TARGETS.items():
        existing = [k for k in manifest if k.startswith(f"{cat}_") and (OUT_DIR / k).is_file()]
        idx = len(existing)
        if idx >= needed:
            print(f"[{cat}] already have {idx}/{needed}")
            continue
        print(f"[{cat}] need {needed - idx} more (have {idx}/{needed})...")
        for q in queries:
            if idx >= needed:
                break
            try:
                candidates = search_commons(q, limit=25)
            except Exception as e:
                print(f"  query '{q}' failed: {e}")
                continue
            for c in candidates:
                if idx >= needed:
                    break
                if c["title"] in used_titles:
                    continue
                try:
                    jpg = download_and_optimize(c["url"])
                    if not jpg:
                        continue
                    digest = hashlib.sha256(jpg).hexdigest()
                    if digest in seen_hashes:
                        continue
                    idx += 1
                    fname = f"{cat}_{idx:03d}.jpg"
                    (OUT_DIR / fname).write_bytes(jpg)
                    seen_hashes.add(digest)
                    used_titles.add(c["title"])
                    manifest[fname] = {
                        "category": cat,
                        "title": c["title"],
                        "source": c["source"],
                        "license": c["license"],
                        "size_bytes": len(jpg),
                        "sha256": digest,
                    }
                    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
                    time.sleep(0.15)
                except Exception:
                    continue
        print(f"[{cat}] final count: {idx}/{needed}")

    print("Total manifest images:", len(manifest))


if __name__ == "__main__":
    main()
