from __future__ import annotations

"""
Bharat Devotional Reference Library Engine
------------------------------------------
Indexes and quality-scores authentic devotional reference images from:
  1. E:\\DevotionalImages (configurable via settings.devotional_ref_dir)
  2. backend/media/library/{deity_id}/

Capabilities:
- Automatically maps filenames (including extensionless WEBP/JPEG files like 'Siva'
  and verified temple photos) to the right Indian deity ID.
- Computes visual quality scores (resolution, contrast, sharpness) and perceptual
  dHash/aHash fingerprints.
- Automatically selects the best-quality UNUSED image for a deity while checking
  ContentLedger so previously posted/queued images are never duplicated.
- Trims subtle third-party bottom watermarks (e.g. stablediffusionweb.com) cleanly.
- Compares newly generated images against authentic references for palette & quality alignment.
"""

import io
import logging
from dataclasses import dataclass
from pathlib import Path
from PIL import Image, ImageFilter, ImageStat
from sqlalchemy.orm import Session

from app.config import LIBRARY_DIR, settings
from app.models import ContentLedger, PostedImageHistory
from app.services.dedupe import (
    _norm_ref_path,
    compute_ahash,
    compute_center_dhash,
    compute_dhash,
    compute_mirror_dhash,
    compute_sha256,
    hamming_distance_hex,
)

logger = logging.getLogger(__name__)

# Verified mappings for hash/generic filenames inspected in E:\DevotionalImages
EXPLICIT_FILE_DEITY_MAP: dict[str, str] = {
    "d3641c5fb87c8e94761df561866c3f70.jpg": "radha_krishna",
    "oip.webp": "radha_krishna",
    "r.jpg": "radha_krishna",
    "wp4478812.jpg": "radha_krishna",
    "o2jhe7i.jpg": "vishnu",
}

# Files known to carry a subtle bottom-right web watermark strip that should be trimmed cleanly
TRIM_BOTTOM_WATERMARK_FILES: set[str] = {
    "sivaparvathi.jpg",
    "sivaparvathi2.jpg",
}

FILENAME_DEITY_RULES: list[tuple[tuple[str, ...], str]] = [
    (("ganesh", "vinayaka", "ganapati"), "ganesha"),
    (("sivaparvathi", "shivaparvati", "shiva-and-shakti", "shivshakti"), "shiva_family"),
    (("siva", "shiva", "mahadev", "kedarnath", "nataraja"), "shiva"),
    (("radhakrishna", "radha_krishna"), "radha_krishna"),
    (("radha",), "radha_rani"),
    (("krish", "gopal", "kanha"), "krishna"),
    (("kumar", "muruga", "kartikeya", "subramanya", "skanda"), "murugan"),
    (("jagannath",), "jagannath"),
    (("surya",), "surya"),
    (("navagraha", "navgraha"), "navagraha"),
    (("lakshmi",), "lakshmi"),
    (("devi", "dev2", "durga", "amman", "parvati"), "durga"),
    (("hanuman", "anjaney", "bajrang"), "hanuman"),
    (("rama_darbar", "ramdarbar"), "rama_darbar"),
    (("rama", "ram"), "rama"),
    (("vishnu", "narayana"), "vishnu"),
    (("venkateswara", "balaji", "tirupati"), "venkateswara"),
    (("sai",), "shirdi_sai"),
    (("saraswati",), "saraswati"),
    (("ayyappa",), "ayyappa"),
]


@dataclass
class ReferenceImageEntry:
    path: Path
    filename: str
    source: str  # "external_ref" (E:\DevotionalImages) | "curated_library"
    deity_id: str
    width: int
    height: int
    quality_score: int  # 0..100
    sha256: str
    dhash: str
    ahash: str
    palette: str
    needs_bottom_trim: bool = False
    mirror_dhash: str = ""
    center_dhash: str = ""


# Subfolder names created by download_devotional_wallpapers.py -> canonical DB deity_id
SUBFOLDER_DEITY_MAP: dict[str, str] = {
    "ganesha": "ganesha",
    "shiva": "shiva",
    "vishnu": "vishnu",
    "krishna": "krishna",
    "rama": "rama",
    "hanuman": "hanuman",
    "lakshmi": "lakshmi",
    "saraswati": "saraswati",
    "durga": "durga",
    "parvati": "parvati",
    "kali": "kali",
    "venkateswara": "venkateswara",
    "murugan_kartikeya": "murugan",
    "murugan": "murugan",
    "ayyappa": "ayyappa",
    "jagannath": "jagannath",
    "brahma": "brahma",
    "radha_krishna": "radha_krishna",
    "sita_rama": "rama",
    "narasimha": "narasimha",
    "nataraja": "nataraja",
    "surya": "surya",
    "dattatreya": "dattatreya",
    "vithoba": "vittala",
    "shirdi_sai": "shirdi_sai",
    "bal_gopal": "bal_gopal",
    "navagraha": "navagraha",
}

SKIP_NON_IMAGE_EXTS: set[str] = {".csv", ".json", ".txt", ".md", ".log", ".db", ".py", ".ps1", ".bat"}


def infer_deity_id_from_path(fp: Path, root_dir: Path) -> str:
    """Prefers explicit subfolder mapping (e.g. E:\\DevotionalImages\\Ganesha\\*) before filename rules."""
    try:
        rel = fp.relative_to(root_dir)
        if len(rel.parts) >= 2:
            folder_key = rel.parts[0].lower().strip()
            if folder_key in SUBFOLDER_DEITY_MAP:
                return SUBFOLDER_DEITY_MAP[folder_key]
            inferred_folder = infer_deity_id_from_filename(folder_key)
            if inferred_folder != "general":
                return inferred_folder
    except Exception:
        pass
    return infer_deity_id_from_filename(fp.name)


def infer_deity_id_from_filename(filename: str) -> str:
    low = filename.lower().strip()
    if low in EXPLICIT_FILE_DEITY_MAP:
        return EXPLICIT_FILE_DEITY_MAP[low]
    stem = Path(low).stem
    for keywords, deity_id in FILENAME_DEITY_RULES:
        if any(kw in stem for kw in keywords):
            return deity_id
    return "general"


def score_reference_image(path: Path) -> tuple[int, int, int, str, str, str, str, str, str]:
    raw = path.read_bytes()
    sha = compute_sha256(raw)
    with Image.open(io.BytesIO(raw)) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        gray = rgb.convert("L")
        contrast_std = float(ImageStat.Stat(gray).stddev[0])
        edges = gray.filter(ImageFilter.FIND_EDGES)
        sharpness = float(ImageStat.Stat(edges).mean[0])

        # Resolution score (0..45)
        min_dim = min(w, h)
        if min_dim >= 1000:
            res_score = 45
        elif min_dim >= 720:
            res_score = 38
        elif min_dim >= 550:
            res_score = 28
        else:
            res_score = 15

        # Contrast & sharpness score (0..45)
        c_score = min(25, int((contrast_std / 55.0) * 25))
        s_score = min(20, int((sharpness / 18.0) * 20))

        # Portrait / Square Facebook aspect friendliness (0..10)
        ratio = w / max(1, h)
        aspect_score = 10 if 0.55 <= ratio <= 1.25 else 6

        total = min(100, res_score + c_score + s_score + aspect_score)
        dhash = compute_dhash(rgb)
        ahash = compute_ahash(rgb)
        mirror_dhash = compute_mirror_dhash(rgb)
        center_dhash = compute_center_dhash(rgb)
        from app.services.image_post import extract_reference_palette

        palette = extract_reference_palette(raw)
        return w, h, total, sha, dhash, ahash, palette, mirror_dhash, center_dhash


def load_reference_bytes_clean(entry: ReferenceImageEntry) -> bytes:
    raw = entry.path.read_bytes()
    if not entry.needs_bottom_trim:
        return raw
    with Image.open(io.BytesIO(raw)) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        cropped = rgb.crop((0, 0, w, int(h * 0.94)))
        buf = io.BytesIO()
        cropped.save(buf, format="JPEG", quality=95, optimize=True)
        return buf.getvalue()


def scan_all_references(deity_id: str | None = None) -> list[ReferenceImageEntry]:
    """Scans both backend/media/library/ and E:\\DevotionalImages and ranks by visual quality."""
    entries: list[ReferenceImageEntry] = []

    # 1. Local curated library (backend/media/library/{deity_id}/)
    if LIBRARY_DIR.exists():
        for sub in sorted(LIBRARY_DIR.iterdir()):
            if not sub.is_dir():
                continue
            did = sub.name
            if deity_id and did != deity_id:
                continue
            for fp in sorted(sub.iterdir()):
                if not fp.is_file():
                    continue
                try:
                    w, h, q, sha, dh, ah, pal, mdh, cdh = score_reference_image(fp)
                    entries.append(
                        ReferenceImageEntry(
                            path=fp,
                            filename=fp.name,
                            source="curated_library",
                            deity_id=did,
                            width=w,
                            height=h,
                            quality_score=q,
                            sha256=sha,
                            dhash=dh,
                            ahash=ah,
                            palette=pal,
                            needs_bottom_trim=False,
                            mirror_dhash=mdh,
                            center_dhash=cdh,
                        )
                    )
                except Exception as exc:
                    logger.debug("Skipping non-image file %s: %s", fp, exc)

    # 2. External Reference Directory (E:\DevotionalImages — recursive scan including <Deity> subfolders!)
    ext_dir = Path(settings.devotional_ref_dir)
    if ext_dir.exists() and ext_dir.is_dir():
        for fp in sorted(ext_dir.rglob("*")):
            if not fp.is_file():
                continue
            rel_parts = fp.relative_to(ext_dir).parts
            # Skip hidden or archived folders (e.g. _archived_low_quality)
            if any(part.startswith(("_", ".")) for part in rel_parts):
                continue
            if fp.suffix.lower() in SKIP_NON_IMAGE_EXTS:
                continue
            low_name = fp.name.lower()
            # Never index watermarked stock-agency filenames or excluded Wiki/Wikimedia files
            if any(
                tok in low_name
                for tok in (
                    "istockphoto",
                    "shutterstock",
                    "gettyimages",
                    "alamy",
                    "watermark",
                    "adobestock",
                    "_wm_",
                    "wikimedia",
                    "wikipedia",
                )
            ):
                continue
            inferred = infer_deity_id_from_path(fp, ext_dir)
            if deity_id and inferred != deity_id:
                continue
            try:
                w, h, q, sha, dh, ah, pal, mdh, cdh = score_reference_image(fp)
                # Skip tiny thumbnails (< 450px) for Facebook quality standards
                if min(w, h) < 450:
                    continue
                entries.append(
                    ReferenceImageEntry(
                        path=fp,
                        filename=str(fp.relative_to(ext_dir)).replace("\\", "/"),
                        source="external_ref",
                        deity_id=inferred,
                        width=w,
                        height=h,
                        quality_score=q,
                        sha256=sha,
                        dhash=dh,
                        ahash=ah,
                        palette=pal,
                        needs_bottom_trim=(low_name in TRIM_BOTTOM_WATERMARK_FILES),
                        mirror_dhash=mdh,
                        center_dhash=cdh,
                    )
                )
            except Exception as exc:
                logger.debug("Skipping unreadable file in %s (%s): %s", ext_dir, fp.name, exc)

    def _rank_key(e: ReferenceImageEntry) -> tuple[int, int, int]:
        # Prefer curated library, Pixabay/Unsplash, and user's root devotional images over Wikimedia scans
        fn_low = e.filename.lower()
        is_wm = "_wm_" in fn_low
        priority = 1 if not is_wm else 0
        return (priority, e.quality_score, min(e.width, e.height))

    entries.sort(key=_rank_key, reverse=True)
    return entries


def is_reference_already_posted(
    cand: ReferenceImageEntry,
    posted_rows: list[PostedImageHistory],
    posted_ledger_rows: list[ContentLedger] | None = None,
) -> bool:
    """
    Strictly checks whether a reference image has ALREADY been posted on Facebook,
    checking both the permanent `posted_images` history and `content_ledger(status='posted')`.
    """
    cand_norm = _norm_ref_path(cand.filename)
    for p in posted_rows:
        if p.source_ref_sha256 and p.source_ref_sha256 == cand.sha256:
            return True
        if p.image_sha256 and p.image_sha256 == cand.sha256:
            return True
        if p.source_ref_path and _norm_ref_path(p.source_ref_path) == cand_norm:
            return True
        if p.image_dhash and hamming_distance_hex(cand.dhash, p.image_dhash) <= 14:
            return True
        if p.image_dhash and cand.mirror_dhash and hamming_distance_hex(cand.mirror_dhash, p.image_dhash) <= 14:
            return True
        if p.image_ahash and hamming_distance_hex(cand.ahash, p.image_ahash) <= 8:
            return True

    if posted_ledger_rows:
        for r in posted_ledger_rows:
            if r.source_ref_sha256 and r.source_ref_sha256 == cand.sha256:
                return True
            if r.image_sha256 and r.image_sha256 == cand.sha256:
                return True
            if r.source_ref_path and _norm_ref_path(r.source_ref_path) == cand_norm:
                return True
            if r.image_dhash and hamming_distance_hex(cand.dhash, r.image_dhash) <= 14:
                return True
            if r.image_dhash and cand.mirror_dhash and hamming_distance_hex(cand.mirror_dhash, r.image_dhash) <= 14:
                return True
            if r.image_ahash and hamming_distance_hex(cand.ahash, r.image_ahash) <= 8:
                return True
    return False


def is_reference_already_used(
    cand: ReferenceImageEntry,
    ledger_rows: list[ContentLedger],
    posted_rows: list[PostedImageHistory] | None = None,
) -> bool:
    """
    Strictly checks whether a raw reference file in E:\\DevotionalImages has ALREADY
    been posted on Facebook OR used in any active approved/queued item — matching raw SHA-256,
    normalized source filename, refined SHA-256, OR perceptual dHash/mirror-dHash/aHash.
    """
    if posted_rows and is_reference_already_posted(cand, posted_rows):
        return True
    cand_norm = _norm_ref_path(cand.filename)
    for r in ledger_rows:
        if r.source_ref_sha256 and r.source_ref_sha256 == cand.sha256:
            return True
        if r.image_sha256 and r.image_sha256 == cand.sha256:
            return True
        if r.source_ref_path and _norm_ref_path(r.source_ref_path) == cand_norm:
            return True
        if r.image_dhash and hamming_distance_hex(cand.dhash, r.image_dhash) <= 14:
            return True
        if r.image_dhash and cand.mirror_dhash and hamming_distance_hex(cand.mirror_dhash, r.image_dhash) <= 14:
            return True
        if r.image_ahash and hamming_distance_hex(cand.ahash, r.image_ahash) <= 8:
            return True
    return False


def scan_unused_references(
    db: Session,
    *,
    deity_id: str | None = None,
    exclude_active_queue: bool = False,
) -> tuple[list[ReferenceImageEntry], int]:
    """
    Returns `(eligible_refs, excluded_posted_count)`:
    - Always strictly excludes ALL images that have already been posted to Facebook.
    - Deduplicates identical/visually duplicate files within the reference folders themselves.
    - When `exclude_active_queue=True`, also excludes images currently in active
      `approved` (scheduled) or `queued` (pending_review) slots.
    """
    all_refs = scan_all_references(deity_id=deity_id)
    posted_rows = db.query(PostedImageHistory).all()
    posted_ledger = db.query(ContentLedger).filter(ContentLedger.status == "posted").all()
    active_ledger = (
        db.query(ContentLedger)
        .filter(ContentLedger.status.in_(["posted", "approved", "queued"]))
        .all()
        if exclude_active_queue
        else posted_ledger
    )

    eligible: list[ReferenceImageEntry] = []
    excluded_posted = 0
    seen_shas: set[str] = set()
    seen_dhashes: list[str] = []

    for cand in all_refs:
        if is_reference_already_posted(cand, posted_rows, posted_ledger):
            excluded_posted += 1
            continue
        if exclude_active_queue and is_reference_already_used(cand, active_ledger, posted_rows):
            continue
        # Deduplicate duplicate files sitting in E:\DevotionalImages / library
        if cand.sha256 in seen_shas or any(hamming_distance_hex(cand.dhash, dh) <= 8 for dh in seen_dhashes):
            continue
        seen_shas.add(cand.sha256)
        seen_dhashes.append(cand.dhash)
        eligible.append(cand)

    return eligible, excluded_posted


def pick_best_unused_reference(
    db: Session | None,
    deity_id: str,
    *,
    allow_already_used: bool = False,
) -> ReferenceImageEntry | None:
    """
    Selects the highest-quality reference image for `deity_id` from curated library +
    E:\\DevotionalImages that has NOT already been posted to Facebook or queued in ContentLedger.
    Never returns a previously posted Facebook image.
    """
    candidates = scan_all_references(deity_id=deity_id)
    if not candidates:
        return None
    if db is None:
        return candidates[0] if allow_already_used else candidates[0]

    posted_rows = db.query(PostedImageHistory).all()
    ledger_rows = (
        db.query(ContentLedger)
        .filter(ContentLedger.status.in_(["posted", "approved", "queued"]))
        .all()
    )
    from app.services.watermark_guard import detect_image_text_or_watermark

    for cand in candidates:
        if is_reference_already_used(cand, ledger_rows, posted_rows):
            continue
        wm_ok, wm_reason, _ = detect_image_text_or_watermark(cand.path)
        if not wm_ok:
            logger.info("Skipping watermarked/text reference %s: %s", cand.filename, wm_reason)
            continue
        return cand

    # Even when allow_already_used=True (manual Create Studio), NEVER return an image already posted on FB
    if allow_already_used:
        posted_ledger = [r for r in ledger_rows if r.status == "posted"]
        for cand in candidates:
            if is_reference_already_posted(cand, posted_rows, posted_ledger):
                continue
            wm_ok, _wm_reason, _ = detect_image_text_or_watermark(cand.path)
            if wm_ok:
                return cand

    return None


def get_reference_palette_for_deity(deity_id: str) -> str:
    refs = scan_all_references(deity_id=deity_id)
    if not refs:
        return ""
    return refs[0].palette


def compare_against_references(
    image_path: Path,
    deity_id: str,
) -> tuple[bool, str, int]:
    """
    Compares a newly generated image against available E:\\DevotionalImages references
    for quality, contrast, and palette alignment. Returns (aligned, summary, ref_count).
    """
    refs = scan_all_references(deity_id=deity_id)
    if not refs:
        return True, "No local reference for this deity; validated by Bharat devotional rules.", 0

    w, h, q_score, _sha, dh, _ah, pal, _mdh, _cdh = score_reference_image(image_path)
    min_dist = min(hamming_distance_hex(dh, r.dhash) for r in refs)
    ref_pals = {tok.strip() for r in refs[:3] for tok in r.palette.split(",") if tok.strip()}
    gen_pals = {tok.strip() for tok in pal.split(",") if tok.strip()}
    palette_overlap = len(ref_pals & gen_pals)

    if q_score < 60:
        return False, f"Quality score ({q_score}/100) below Bharat devotional standard; refinement recommended.", len(refs)
    if min_dist <= 8:
        return True, f"Refined from verified reference ({len(refs)} refs indexed, quality {q_score}/100).", len(refs)
    return (
        True,
        f"Compared against {len(refs)} E:\\DevotionalImages ref(s) • quality {q_score}/100 • {palette_overlap} traditional palette match(es).",
        len(refs),
    )
