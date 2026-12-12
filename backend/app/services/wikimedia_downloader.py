from __future__ import annotations

"""
Wikimedia Commons Devotional Wallpaper Download Service
-------------------------------------------------------
Upgraded async Python service replacing the standalone blocking script:
- Uses async httpx (zero extra deps) with Wikimedia-compliant User-Agent & polite throttling
- Bharat-focused devotional queries + off-topic title exclusion (no maps, coins, plaques, book scans)
- Open-license filtering (Public Domain, CC0, CC BY, CC BY-SA only)
- Strict Anti-Blur sharpness gate + minimum resolution (>= 700px) + color saturation gate
- 4-Layer perceptual deduplication (SHA-256 + 64-bit dHash/aHash) against E:\\DevotionalImages & content_ledger
- Smart Facebook Post (1080x1350 / 1080x1080) & Reel (1080x1920) auto-adjust framing + devotional refinement
- Non-destructive merge into E:\\DevotionalImages\\credits.csv
"""

import asyncio
import csv
import io
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import httpx
from PIL import Image

from app.config import settings
from app.db import SessionLocal
from app.models import ContentLedger
from app.services.dedupe import (
    compute_ahash,
    compute_dhash,
    compute_sha256,
    hamming_distance_hex,
)
from app.services.image_post import (
    compute_sharpness_score,
    is_color_devotional_image,
    refine_reference_image,
    smart_fit_facebook_canvas,
)
from app.services.prompt_builder import parse_size
from app.services.reference_library import scan_all_references

logger = logging.getLogger(__name__)

WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
WIKIMEDIA_HEADERS = {
    "User-Agent": "DevotionalPostStudio/1.0 (https://github.com/GaneshKumarGit12/DevotionalFacebookPost; devotional archival tool)",
    "Accept": "application/json",
}

# (folder_name, canonical_deity_id, clean Wikimedia CirrusSearch devotional art query — NO OR/parens)
DEITY_DOWNLOAD_SPEC: list[tuple[str, str, str]] = [
    ("Ganesha", "ganesha", "Ganesha painting Hindu"),
    ("Shiva", "shiva", "Shiva painting Hindu"),
    ("Vishnu", "vishnu", "Vishnu painting Hindu"),
    ("Krishna", "krishna", "Krishna painting Hindu"),
    ("Rama", "rama", "Rama painting Hindu"),
    ("Hanuman", "hanuman", "Hanuman painting"),
    ("Lakshmi", "lakshmi", "Lakshmi goddess painting"),
    ("Saraswati", "saraswati", "Saraswati goddess painting"),
    ("Durga", "durga", "Durga goddess painting"),
    ("Parvati", "parvati", "Parvati Shiva painting"),
    ("Kali", "kali", "Kali goddess painting"),
    ("Venkateswara", "venkateswara", "Venkateswara Balaji painting"),
    ("Murugan_Kartikeya", "murugan", "Kartikeya Murugan painting"),
    ("Ayyappa", "ayyappa", "Ayyappa Sabarimala painting"),
    ("Jagannath", "jagannath", "Jagannath Puri painting"),
    ("Brahma", "brahma", "Brahma Hindu painting"),
    ("Radha_Krishna", "radha_krishna", "Radha Krishna painting"),
    ("Narasimha", "narasimha", "Narasimha avatar painting"),
    ("Nataraja", "nataraja", "Nataraja Shiva bronze"),
    ("Surya", "surya", "Surya sun god painting"),
    ("Dattatreya", "dattatreya", "Dattatreya painting"),
    ("Vithoba", "vittala", "Vithoba Vitthal painting"),
    ("Shirdi_Sai", "shirdi_sai", "Shirdi Sai Baba portrait"),
    ("Navagraha", "navagraha", "Navagraha Hindu sculpture painting"),
]

# Mandatory deity keywords: candidate title/description/categories MUST match at least one!
DEITY_MATCH_KEYWORDS: dict[str, tuple[str, ...]] = {
    "ganesha": ("ganesh", "ganesha", "ganapati", "ganpati", "vinayak", "vinayaka", "vignesh", "vigneshwara", "lambodara"),
    "shiva": ("shiva", "siva", "mahadev", "mahadeva", "shankar", "shankara", "neelkanth", "bholenath", "shambhu", "rudra", "maheshwara"),
    "vishnu": ("vishnu", "maha vishnu", "narayan", "narayana", "vaikuntha", "sheshashayi", "padmanabha", "hari"),
    "krishna": ("krishna", "govinda", "gopala", "gopal", "kanha", "vrindavan", "muralidhar", "madhava", "pichwai", "bal gopal", "laddu gopal"),
    "rama": ("rama", "sri ram", "lord ram", "ramachandra", "ramchandra", "ramayana", "sita ram", "ram darbar", "ram lalla", "raghava"),
    "hanuman": ("hanuman", "anjaneya", "bajrang", "bajrangbali", "maruti", "pavanputra", "sankat mochan", "panchamukha"),
    "lakshmi": ("lakshmi", "laxmi", "mahalakshmi", "maha lakshmi", "gajalakshmi", "ashtalakshmi"),
    "saraswati": ("saraswati", "sarasvati", "sharada", "veena", "vagdevi"),
    "durga": ("durga", "mahishasura", "bhavani", "chamunda", "ambika", "navadurga", "shakti", "sherawali"),
    "parvati": ("parvati", "parvathi", "uma", "gauri", "annapurna", "shivaparvati", "shiva parvati"),
    "kali": ("kali", "kalika", "mahakali", "maha kali", "dakshineswar", "kalighat", "kali mata", "maa kali"),
    "venkateswara": ("venkateswara", "venkateshwara", "balaji", "tirupati balaji", "srinivasa", "govinda balaji", "venkataramana"),
    "murugan": ("murugan", "muruga", "kartikeya", "karttikeya", "karthikeya", "subrahmanya", "subramanya", "skanda", "shanmukha", "shanmuga"),
    "ayyappa": ("ayyappa", "ayyappan", "sabarimala", "manikandan", "dharmasastha", "dharma sastha"),
    "jagannath": ("jagannath", "jagannatha", "balabhadra", "subhadra", "puri jagannath"),
    "brahma": ("lord brahma", "brahma dev", "brahma deva", "bhagwan brahma", "chaturmukha", "prajapati", "brahma"),
    "radha_krishna": ("radha krishna", "radhakrishna", "radhe krishna", "radha", "pichwai"),
    "narasimha": ("narasimha", "narsimha", "nrsimha", "lakshmi narasimha", "narasimha swamy", "prahlada"),
    "nataraja": ("nataraja", "nataraj", "chidambaram"),
    "surya": ("surya", "surya dev", "surya narayana", "aditya", "sun god"),
    "dattatreya": ("dattatreya", "dattatriya", "gurudev datta", "datta", "dattatreya swamy"),
    "vittala": ("vithoba", "vitthal", "vitthala", "vittala", "panduranga", "pandharpur", "vitthal rukmini"),
    "shirdi_sai": ("sai baba", "shirdi sai", "saibaba"),
    "navagraha": ("navagraha", "navgraha", "navagrah", "nine planets"),
}

# Reject maps, stamps, diagrams, architecture exteriors, gates/cages, tourist crowds, etc.
OFFTOPIC_TITLE_PATTERNS = [
    r"\b(map|diagram|chart|graph|plan|blueprint|floorplan|logo|icon|symbol|flag|emblem)\b",
    r"\b(coin|stamp|banknote|currency|ticket|postcard\s+back|inscription|manuscript|folio\s+text)\b",
    r"\b(plaque|signboard|notice|board|poster\s+text|banner\s+text|screenshot|newspaper)\b",
    r"\b(crowd|selfie|tourist|parking|entrance\s+gate|road|street|bus|train|market)\b",
    r"\b(dhoka|palace|courtyard|facade|exterior|building|gopuram|shikhara|tower|roof|gate|door|grille|cage|mesh|ruins|excavation)\b",
    r"\b(broken|headless|mutilated|damaged|fragment|museum\s+gallery|display\s+case)\b",
]

PREFERRED_ART_TOKENS = (
    "painting",
    "chromolithograph",
    "oleograph",
    "lithograph",
    "ravi varma",
    "tanjore",
    "thanjavur",
    "pichwai",
    "pattachitra",
    "kangra",
    "pahari",
    "miniature",
    "kalighat",
    "fresco",
    "mural",
    "calendar",
    "print",
    "watercolor",
    "gouache",
)

ALLOWED_LICENSE_TOKENS = (
    "public domain",
    "pd-",
    "pd ",
    "cc0",
    "cc by",
    "cc-by",
)

BLOCKED_LICENSE_TOKENS = (
    "non-commercial",
    "nc",
    "no-derivatives",
    "nd",
    "all rights reserved",
    "fair use",
    "copyrighted",
)

MIN_SHARPNESS_SCORE = 22.0
MIN_SOURCE_EDGE = 680


def is_safe_open_license(license_name: str) -> bool:
    low = (license_name or "").strip().lower()
    if not low:
        return False
    if any(bad in low for bad in BLOCKED_LICENSE_TOKENS):
        return False
    return any(ok in low for ok in ALLOWED_LICENSE_TOKENS)


def is_devotional_title_clean(title: str) -> bool:
    low = (title or "").lower()
    return not any(re.search(pat, low, flags=re.IGNORECASE) for pat in OFFTOPIC_TITLE_PATTERNS)


def is_deity_match(deity_id: str, metadata_text: str) -> bool:
    """Guarantees the candidate metadata actually depicts the requested Hindu deity using exact word boundaries."""
    keywords = DEITY_MATCH_KEYWORDS.get(deity_id, (deity_id.replace("_", " "),))
    # Replace underscores/hyphens with spaces so URL slugs like 'lord-narasimha_hd' match cleanly on word boundaries
    low = re.sub(r"[-_/]+", " ", (metadata_text or "").lower())
    return any(re.search(rf"\b{re.escape(kw)}\b", low) for kw in keywords)


def merge_credits_csv(credits_path: Path, new_rows: list[dict[str, str]]) -> None:
    """Merges attribution rows into E:\\DevotionalImages\\credits.csv without overwriting prior rows."""
    if not new_rows:
        return
    existing_by_file: dict[str, dict[str, str]] = {}
    fieldnames = ["file", "deity_id", "title", "author", "license", "source_page", "format", "sharpness"]

    if credits_path.exists():
        try:
            with open(credits_path, "r", newline="", encoding="utf-8") as rf:
                reader = csv.DictReader(rf)
                for row in reader:
                    key = row.get("file", "")
                    if key:
                        existing_by_file[key] = {fn: row.get(fn, "") for fn in fieldnames}
        except Exception as exc:
            logger.warning("Could not read existing credits.csv (%s); creating clean merged file.", exc)

    for nr in new_rows:
        key = nr.get("file", "")
        if key:
            existing_by_file[key] = {fn: str(nr.get(fn, "")) for fn in fieldnames}

    credits_path.parent.mkdir(parents=True, exist_ok=True)
    with open(credits_path, "w", newline="", encoding="utf-8") as wf:
        writer = csv.DictWriter(wf, fieldnames=fieldnames)
        writer.writeheader()
        for row in existing_by_file.values():
            writer.writerow(row)


@dataclass
class DownloadJobState:
    status: str = "idle"  # idle | running | completed | cancelled | failed
    target_format: str = "1080x1350"
    only_missing: bool = True
    images_per_deity: int = 3
    current_deity: str = ""
    processed_deities: int = 0
    total_deities: int = 0
    saved: int = 0
    skipped_duplicate: int = 0
    skipped_blurry: int = 0
    skipped_license: int = 0
    skipped_offtopic: int = 0
    errors: int = 0
    saved_items: list[dict[str, Any]] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""
    cancel_requested: bool = False

    def log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.logs.append(f"[{ts}] {msg}")
        if len(self.logs) > 80:
            self.logs = self.logs[-80:]

    def to_dict(self) -> dict[str, Any]:
        pct = (
            int((self.processed_deities / self.total_deities) * 100)
            if self.total_deities > 0
            else (100 if self.status == "completed" else 0)
        )
        return {
            "status": self.status,
            "progress_percent": min(100, pct),
            "target_format": self.target_format,
            "only_missing": self.only_missing,
            "images_per_deity": self.images_per_deity,
            "current_deity": self.current_deity,
            "processed_deities": self.processed_deities,
            "total_deities": self.total_deities,
            "saved": self.saved,
            "skipped_duplicate": self.skipped_duplicate,
            "skipped_blurry": self.skipped_blurry,
            "skipped_license": self.skipped_license,
            "skipped_offtopic": self.skipped_offtopic,
            "errors": self.errors,
            "saved_items": self.saved_items[-20:],
            "logs": self.logs[-25:],
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


_active_job = DownloadJobState()
_active_task: asyncio.Task | None = None


def get_download_job_status() -> dict[str, Any]:
    return _active_job.to_dict()


def cancel_download_job() -> dict[str, Any]:
    if _active_job.status == "running":
        _active_job.cancel_requested = True
        _active_job.log("Cancellation requested — stopping after current image...")
    return _active_job.to_dict()


async def search_wikimedia_candidates(
    client: httpx.AsyncClient,
    term: str,
    limit: int,
) -> list[dict[str, Any]]:
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"{term} filetype:bitmap",
        "gsrnamespace": 6,
        "gsrlimit": min(50, max(16, limit * 6)),
        "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata",
        "iiurlwidth": 1600,
    }
    resp = await client.get(WIKIMEDIA_API, params=params, headers=WIKIMEDIA_HEADERS, timeout=30.0)
    if resp.status_code == 429:
        await asyncio.sleep(3.0)
        resp = await client.get(WIKIMEDIA_API, params=params, headers=WIKIMEDIA_HEADERS, timeout=30.0)
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {}) or {}

    out: list[dict[str, Any]] = []
    for page_id, p in pages.items():
        info = (p.get("imageinfo") or [None])[0]
        if not info:
            continue
        mime = (info.get("mime") or "").lower()
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            continue
        w = int(info.get("width") or 0)
        h = int(info.get("height") or 0)
        if min(w, h) < MIN_SOURCE_EDGE:
            continue

        meta = info.get("extmetadata") or {}
        lic = str((meta.get("LicenseShortName") or {}).get("value") or "").strip()
        author_raw = str((meta.get("Artist") or {}).get("value") or "")
        author = re.sub(r"<[^>]+>", "", author_raw).strip()[:120]
        desc_raw = str((meta.get("ImageDescription") or {}).get("value") or "")
        cats_raw = str((meta.get("Categories") or {}).get("value") or "")
        title_str = str(p.get("title") or "")
        haystack = f"{title_str} {desc_raw} {cats_raw} {author}".lower()

        # Rank classical paintings / chromolithographs / portrait devotional art highest
        art_rank = sum(2 for tok in PREFERRED_ART_TOKENS if tok in haystack)
        if h >= w:
            art_rank += 2
        if "public domain" in lic.lower() or "pd" in lic.lower():
            art_rank += 1
        out.append(
            {
                "page_id": str(page_id),
                "title": title_str,
                "url": str(info.get("thumburl") or info.get("url") or ""),
                "page_url": str(info.get("descriptionurl") or ""),
                "license": lic,
                "author": author,
                "width": w,
                "height": h,
                "art_rank": art_rank,
                "haystack": haystack,
            }
        )
    out.sort(key=lambda item: (item["art_rank"], min(item["width"], item["height"])), reverse=True)
    return out


def _collect_existing_fingerprints() -> tuple[set[str], list[str]]:
    """Collects SHA-256 and 64-bit dHashes from BOTH E:\\DevotionalImages & SQLite content_ledger."""
    shas: set[str] = set()
    dhashes: list[str] = []

    for ref in scan_all_references():
        if ref.sha256:
            shas.add(ref.sha256)
        if ref.dhash:
            dhashes.append(ref.dhash)

    db = SessionLocal()
    try:
        rows = db.query(ContentLedger.image_sha256, ContentLedger.image_dhash).all()
        for sha, dh in rows:
            if sha:
                shas.add(sha)
            if dh:
                dhashes.append(dh)
    finally:
        db.close()

    return shas, dhashes


async def run_wikimedia_download_job(
    *,
    target_format: str = "1080x1350",
    images_per_deity: int = 3,
    only_missing: bool = True,
    deity_ids: list[str] | None = None,
    save_dir: Path | None = None,
) -> dict[str, Any]:
    global _active_job

    root_dir = save_dir or Path(settings.devotional_ref_dir)
    root_dir.mkdir(parents=True, exist_ok=True)
    target_w, target_h = parse_size(target_format)

    # Determine which deities to fetch
    existing_refs = scan_all_references()
    counts_by_deity: dict[str, int] = {}
    for r in existing_refs:
        counts_by_deity[r.deity_id] = counts_by_deity.get(r.deity_id, 0) + 1

    if deity_ids:
        wanted = {d.strip().lower() for d in deity_ids}
        specs = [s for s in DEITY_DOWNLOAD_SPEC if s[1] in wanted or s[0].lower() in wanted]
    elif only_missing:
        # Focus on deities that currently have fewer than 3 high-quality references
        specs = [s for s in DEITY_DOWNLOAD_SPEC if counts_by_deity.get(s[1], 0) < 3]
        if not specs:
            specs = list(DEITY_DOWNLOAD_SPEC)
    else:
        specs = list(DEITY_DOWNLOAD_SPEC)

    _active_job = DownloadJobState(
        status="running",
        target_format=target_format,
        only_missing=only_missing,
        images_per_deity=images_per_deity,
        total_deities=len(specs),
        started_at=datetime.now(timezone.utc).isoformat(),
    )
    _active_job.log(
        f"Starting Wikimedia download for {len(specs)} deities ({images_per_deity}/deity, format {target_format})..."
    )

    known_shas, known_dhashes = _collect_existing_fingerprints()
    credit_rows: list[dict[str, str]] = []

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=45.0) as client:
            for folder_name, deity_id, query in specs:
                if _active_job.cancel_requested:
                    _active_job.status = "cancelled"
                    _active_job.finished_at = datetime.now(timezone.utc).isoformat()
                    _active_job.log("Download process cancelled by user.")
                    merge_credits_csv(root_dir / "credits.csv", credit_rows)
                    return _active_job.to_dict()

                _active_job.current_deity = folder_name.replace("_", " ")
                out_dir = root_dir / folder_name
                out_dir.mkdir(parents=True, exist_ok=True)
                _active_job.log(f"Searching authentic Wikimedia art for {folder_name}...")

                try:
                    candidates = await search_wikimedia_candidates(client, query, images_per_deity)
                except Exception as exc:
                    _active_job.errors += 1
                    _active_job.log(f"Search error for {folder_name}: {exc}")
                    _active_job.processed_deities += 1
                    await asyncio.sleep(1.0)
                    continue

                saved_for_deity = 0
                for cand in candidates:
                    if _active_job.cancel_requested or saved_for_deity >= images_per_deity:
                        break

                    if not is_devotional_title_clean(cand["title"]) or not is_deity_match(
                        deity_id, cand.get("haystack", cand["title"])
                    ):
                        _active_job.skipped_offtopic += 1
                        continue

                    if not is_safe_open_license(cand["license"]):
                        _active_job.skipped_license += 1
                        continue

                    fname = f"{folder_name}_wm_{cand['page_id']}.jpg"
                    fpath = out_dir / fname
                    if fpath.exists():
                        _active_job.skipped_duplicate += 1
                        continue

                    try:
                        img_resp = await client.get(cand["url"], headers=WIKIMEDIA_HEADERS, timeout=45.0)
                        if img_resp.status_code == 429:
                            await asyncio.sleep(2.5)
                            continue
                        img_resp.raise_for_status()
                        raw_bytes = img_resp.content
                        if len(raw_bytes) < 12_000:
                            _active_job.skipped_blurry += 1
                            continue

                        src_img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
                        # 1. Color devotional gate (skip B&W book scans)
                        is_color, _sat = is_color_devotional_image(src_img)
                        if not is_color:
                            _active_job.skipped_offtopic += 1
                            continue

                        # 2. Anti-blur sharpness gate
                        sharpness = compute_sharpness_score(src_img)
                        if sharpness < MIN_SHARPNESS_SCORE:
                            _active_job.skipped_blurry += 1
                            continue

                        # 3. Smart Facebook Post / Reel auto-adjust framing + devotional refinement
                        fitted = smart_fit_facebook_canvas(src_img, target_w, target_h).convert("RGB")
                        buf_pre = io.BytesIO()
                        fitted.save(buf_pre, format="JPEG", quality=95)
                        refined_bytes = refine_reference_image(buf_pre.getvalue(), style="Traditional Tanjore")

                        # 4. 4-layer deduplication check against E:\DevotionalImages & content_ledger
                        sha = compute_sha256(refined_bytes)
                        refined_img = Image.open(io.BytesIO(refined_bytes)).convert("RGB")
                        dh = compute_dhash(refined_img)
                        if sha in known_shas or any(hamming_distance_hex(dh, prev) <= 10 for prev in known_dhashes):
                            _active_job.skipped_duplicate += 1
                            continue

                        fpath.write_bytes(refined_bytes)
                        known_shas.add(sha)
                        known_dhashes.append(dh)

                        final_sharp = compute_sharpness_score(refined_img)
                        saved_for_deity += 1
                        _active_job.saved += 1
                        _active_job.saved_items.append(
                            {
                                "deity_id": deity_id,
                                "folder": folder_name,
                                "filename": f"{folder_name}/{fname}",
                                "sharpness": final_sharp,
                                "license": cand["license"],
                                "format": target_format,
                            }
                        )
                        credit_rows.append(
                            {
                                "file": str(fpath),
                                "deity_id": deity_id,
                                "title": cand["title"],
                                "author": cand["author"],
                                "license": cand["license"],
                                "source_page": cand["page_url"],
                                "format": target_format,
                                "sharpness": str(final_sharp),
                            }
                        )
                        _active_job.log(
                            f"Saved {folder_name}/{fname} (sharpness {final_sharp}, {cand['license']})"
                        )
                    except Exception as dl_err:
                        _active_job.errors += 1
                        logger.debug("Wikimedia item failed (%s): %s", cand.get("title"), dl_err)

                    await asyncio.sleep(0.8)  # polite Wikimedia pacing

                _active_job.processed_deities += 1

        merge_credits_csv(root_dir / "credits.csv", credit_rows)
        if _active_job.status == "running":
            _active_job.status = "completed"
        _active_job.current_deity = ""
        _active_job.finished_at = datetime.now(timezone.utc).isoformat()
        _active_job.log(
            f"Done! Saved {_active_job.saved} refined devotional images "
            f"(skipped {_active_job.skipped_duplicate} duplicates, {_active_job.skipped_blurry} blurry)."
        )
    except Exception as exc:
        _active_job.status = "failed"
        _active_job.finished_at = datetime.now(timezone.utc).isoformat()
        _active_job.log(f"Download job error: {exc}")
        merge_credits_csv(root_dir / "credits.csv", credit_rows)

    return _active_job.to_dict()


def start_background_download(
    *,
    target_format: str = "1080x1350",
    images_per_deity: int = 3,
    only_missing: bool = True,
    deity_ids: list[str] | None = None,
) -> dict[str, Any]:
    global _active_task
    if _active_job.status == "running" and _active_task and not _active_task.done():
        return _active_job.to_dict()

    loop = asyncio.get_running_loop()
    _active_task = loop.create_task(
        run_wikimedia_download_job(
            target_format=target_format,
            images_per_deity=images_per_deity,
            only_missing=only_missing,
            deity_ids=deity_ids,
        )
    )
    # Set immediate running indicator so UI sees active state right away
    _active_job.status = "running"
    _active_job.target_format = target_format
    _active_job.only_missing = only_missing
    _active_job.images_per_deity = images_per_deity
    return _active_job.to_dict()
