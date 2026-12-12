from __future__ import annotations

"""
4-Layer Content Deduplication & Quality Validation Engine
---------------------------------------------------------
Prevents duplicate or visually similar Lord images, repeated captions,
and repeated hashtag sets from ever being scheduled or posted to Facebook.

Layers:
1. Exact SHA-256 file hash
2. Perceptual image hash (64-bit dHash + 64-bit aHash) with Hamming distance check
3. Normalized caption fingerprint + word-token Jaccard similarity
4. Hashtag set Jaccard overlap & recent deity diversity tracking
"""

import hashlib
import io
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image, ImageOps, ImageStat
from sqlalchemy.orm import Session

from app.config import GENERATED_DIR
from app.models import ContentLedger, Generation, Post, PostedImageHistory

logger = logging.getLogger(__name__)


def compute_sha256(raw_bytes: bytes) -> str:
    return hashlib.sha256(raw_bytes).hexdigest()


def compute_dhash(img: Image.Image, hash_size: int = 8) -> str:
    """64-bit difference hash (robust to minor resize, recompression, and brightness shifts)."""
    gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
    bits: list[str] = []
    for row in range(hash_size):
        row_start = row * (hash_size + 1)
        for col in range(hash_size):
            bits.append("1" if pixels[row_start + col] > pixels[row_start + col + 1] else "0")
    return f"{int(''.join(bits), 2):016x}"


def compute_ahash(img: Image.Image, hash_size: int = 8) -> str:
    """64-bit average hash (complementary global structure fingerprint)."""
    gray = img.convert("L").resize((hash_size, hash_size), Image.Resampling.LANCZOS)
    pixels = list(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
    avg = sum(pixels) / max(1, len(pixels))
    bits = ["1" if p >= avg else "0" for p in pixels]
    return f"{int(''.join(bits), 2):016x}"


def compute_mirror_dhash(img: Image.Image, hash_size: int = 8) -> str:
    """64-bit dHash of horizontally mirrored image (catches flipped duplicate reposts)."""
    return compute_dhash(ImageOps.mirror(img), hash_size=hash_size)


def compute_center_dhash(img: Image.Image, hash_size: int = 8) -> str:
    """64-bit dHash of central 64% subject crop (catches letterboxed/framed versions of same image)."""
    w, h = img.size
    if w < 64 or h < 64:
        return compute_dhash(img, hash_size=hash_size)
    crop = img.crop((int(w * 0.18), int(h * 0.18), int(w * 0.82), int(h * 0.82)))
    return compute_dhash(crop, hash_size=hash_size)


# Lightweight in-memory cache: image_path_name -> (mirror_dhash, center_dhash)
_POSTED_EXTRA_HASH_CACHE: dict[str, tuple[str, str]] = {}


def clear_hash_cache() -> None:
    _POSTED_EXTRA_HASH_CACHE.clear()


def _get_posted_extra_hashes(image_path: str) -> tuple[str, str]:
    key = Path(image_path).name if image_path else ""
    if not key:
        return "", ""
    if key in _POSTED_EXTRA_HASH_CACHE:
        return _POSTED_EXTRA_HASH_CACHE[key]
    fp = GENERATED_DIR / key
    if not fp.exists():
        return "", ""
    try:
        with Image.open(fp) as im:
            rgb = im.convert("RGB")
            res = (compute_mirror_dhash(rgb), compute_center_dhash(rgb))
            rgb.close()
            if len(_POSTED_EXTRA_HASH_CACHE) > 256:
                _POSTED_EXTRA_HASH_CACHE.clear()
            _POSTED_EXTRA_HASH_CACHE[key] = res
            return res
    except Exception:
        return "", ""


def hamming_distance_hex(h1: str, h2: str) -> int:
    if not h1 or not h2 or len(h1) != len(h2):
        return 64
    try:
        return (int(h1, 16) ^ int(h2, 16)).bit_count()
    except ValueError:
        return 64


def normalize_tokens(text: str) -> set[str]:
    cleaned = re.sub(r"[^\w\u0900-\u097F\u0C00-\u0C7F]+", " ", (text or "").lower())
    return {tok for tok in cleaned.split() if len(tok) >= 3}


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def caption_fingerprint(caption: str) -> str:
    norm = " ".join(sorted(normalize_tokens(caption)))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]


@dataclass
class ImageQualityReport:
    passed: bool
    width: int
    height: int
    contrast_std: float
    sha256: str
    dhash: str
    ahash: str
    issues: list[str]
    mirror_dhash: str = ""
    center_dhash: str = ""


def is_repeated_tile_collage(img: Image.Image) -> tuple[bool, str]:
    """
    Detects multi-panel tiled collages where the SAME sub-image is repeated 3–4 times
    within a single frame (2x2 grid, 1x3 / 3x1 strips, or 1x4 / 4x1 strips).
    Uses directional dHash (NOT mirror-invariant) so natural left-right temple symmetry
    is never falsely flagged, while identical repeated copies match with distance <= 5.
    """
    rgb = img.convert("RGB")
    w, h = rgb.size
    if w < 300 or h < 300:
        return False, ""

    def _tile_hashes(cols: int, rows: int) -> list[tuple[str, float]]:
        tw = w // cols
        th = h // rows
        if tw < 80 or th < 80:
            return []
        tiles: list[tuple[str, float]] = []
        # Inset each tile slightly (4%) to ignore thin divider borders between collage panels
        px = max(2, int(tw * 0.04))
        py = max(2, int(th * 0.04))
        for r in range(rows):
            for c in range(cols):
                x0 = c * tw + px
                y0 = r * th + py
                x1 = (c + 1) * tw - px
                y1 = (r + 1) * th - py
                if x1 - x0 < 40 or y1 - y0 < 40:
                    continue
                crop = rgb.crop((x0, y0, x1, y1))
                std = float(ImageStat.Stat(crop.convert("L")).stddev[0] or 0.0)
                tiles.append((compute_dhash(crop), std))
        return tiles

    def _max_similar_cluster(tiles: list[tuple[str, float]], dist_limit: int = 5) -> int:
        # Only count non-blank tiles (stddev >= 16) so uniform solid backgrounds don't trigger
        valid = [dh for dh, std in tiles if std >= 16.0]
        if len(valid) < 3:
            return 0
        best = 0
        for i in range(len(valid)):
            cnt = 1
            for j in range(len(valid)):
                if i != j and hamming_distance_hex(valid[i], valid[j]) <= dist_limit:
                    cnt += 1
            if cnt > best:
                best = cnt
        return best

    for cols, rows, label in (
        (2, 2, "2x2 repeated collage"),
        (3, 1, "1x3 repeated strip"),
        (1, 3, "3x1 repeated strip"),
        (4, 1, "1x4 repeated strip"),
        (1, 4, "4x1 repeated strip"),
    ):
        tiles = _tile_hashes(cols, rows)
        if not tiles:
            continue
        cluster = _max_similar_cluster(tiles, dist_limit=5)
        if cluster >= 3:
            return True, f"Image contains {cluster} repeated copies ({label}); single unique deity artwork required."

    return False, ""


def validate_image_quality(image_path: Path) -> ImageQualityReport:
    raw = image_path.read_bytes()
    sha = compute_sha256(raw)
    issues: list[str] = []

    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception as exc:
        return ImageQualityReport(
            passed=False,
            width=0,
            height=0,
            contrast_std=0.0,
            sha256=sha,
            dhash="",
            ahash="",
            issues=[f"Unreadable image: {exc}"],
        )

    w, h = img.size
    if w < 600 or h < 600:
        issues.append(f"Low resolution ({w}x{h}); minimum 600x600 required for Facebook.")

    stat = ImageStat.Stat(img.convert("L"))
    contrast_std = float(stat.stddev[0]) if stat.stddev else 0.0
    if contrast_std < 12.0:
        issues.append(f"Image appears flat or blank (contrast stddev={contrast_std:.1f}).")

    is_collage, collage_reason = is_repeated_tile_collage(img)
    if is_collage:
        issues.append(collage_reason)

    dhash = compute_dhash(img)
    ahash = compute_ahash(img)
    mirror_dhash = compute_mirror_dhash(img)
    center_dhash = compute_center_dhash(img)
    return ImageQualityReport(
        passed=len(issues) == 0,
        width=w,
        height=h,
        contrast_std=round(contrast_std, 2),
        sha256=sha,
        dhash=dhash,
        ahash=ahash,
        issues=issues,
        mirror_dhash=mirror_dhash,
        center_dhash=center_dhash,
    )


@dataclass
class DedupeCheckResult:
    is_unique: bool
    min_visual_distance: int  # 0..64 (higher = more unique; <= 10 considered similar)
    uniqueness_score: int     # 0..100
    max_caption_similarity: float
    max_hashtag_overlap: float
    reasons: list[str]
    already_posted: bool = False


def _norm_ref_path(path_str: str) -> str:
    return (path_str or "").strip().replace("\\", "/").lower()


def record_posted_image(
    db: Session,
    *,
    post_id: int | None = None,
    generation_id: int | None = None,
    deity_id: str = "",
    image_path: str = "",
    sha256: str = "",
    dhash: str = "",
    ahash: str = "",
    source_ref_sha256: str = "",
    source_ref_path: str = "",
    fb_post_id: str = "",
    posted_at: datetime | None = None,
) -> PostedImageHistory:
    """
    Permanently records a Facebook-posted image in `posted_images` so it can NEVER
    reappear in the scheduler candidate gallery, review queue, or future posts.
    """
    # Inherit source_ref metadata from ContentLedger if not passed explicitly
    if generation_id is not None and (not source_ref_sha256 or not source_ref_path or not sha256 or not dhash):
        ledger = db.query(ContentLedger).filter(ContentLedger.generation_id == generation_id).first()
        if ledger:
            sha256 = sha256 or ledger.image_sha256 or ""
            dhash = dhash or ledger.image_dhash or ""
            ahash = ahash or ledger.image_ahash or ""
            source_ref_sha256 = source_ref_sha256 or ledger.source_ref_sha256 or ""
            source_ref_path = source_ref_path or ledger.source_ref_path or ""

    # Compute fingerprints from disk if still missing
    if image_path and (not sha256 or not dhash or not ahash):
        fp = GENERATED_DIR / Path(image_path).name
        if fp.exists():
            try:
                raw = fp.read_bytes()
                sha256 = sha256 or compute_sha256(raw)
                with Image.open(io.BytesIO(raw)) as im:
                    rgb = im.convert("RGB")
                    dhash = dhash or compute_dhash(rgb)
                    ahash = ahash or compute_ahash(rgb)
            except Exception as exc:
                logger.debug("Could not hash posted image %s: %s", fp, exc)

    existing = None
    if post_id is not None:
        existing = db.query(PostedImageHistory).filter(PostedImageHistory.post_id == post_id).first()
    if existing is None and generation_id is not None:
        existing = db.query(PostedImageHistory).filter(PostedImageHistory.generation_id == generation_id).first()

    if existing:
        if post_id and not existing.post_id:
            existing.post_id = post_id
        if deity_id:
            existing.deity_id = deity_id
        if image_path:
            existing.image_path = Path(image_path).name
        if sha256:
            existing.image_sha256 = sha256
        if dhash:
            existing.image_dhash = dhash
        if ahash:
            existing.image_ahash = ahash
        if source_ref_sha256:
            existing.source_ref_sha256 = source_ref_sha256
        if source_ref_path:
            existing.source_ref_path = source_ref_path
        if fb_post_id:
            existing.fb_post_id = fb_post_id
        if posted_at:
            existing.posted_at = posted_at
        db.commit()
        db.refresh(existing)
        return existing

    row = PostedImageHistory(
        post_id=post_id,
        generation_id=generation_id,
        deity_id=deity_id,
        image_path=Path(image_path).name if image_path else "",
        image_sha256=sha256,
        image_dhash=dhash,
        image_ahash=ahash,
        source_ref_sha256=source_ref_sha256,
        source_ref_path=source_ref_path,
        fb_post_id=fb_post_id,
        posted_at=posted_at or datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def is_image_already_posted(
    db: Session,
    *,
    sha256: str = "",
    dhash: str = "",
    ahash: str = "",
    mirror_dhash: str = "",
    center_dhash: str = "",
    source_ref_sha256: str = "",
    source_ref_path: str = "",
    generation_id: int | None = None,
    dhash_threshold: int = 12,
    ahash_threshold: int = 6,
) -> tuple[bool, str]:
    """
    Strictly checks ALL permanently recorded posted Facebook images (`posted_images` AND
    `content_ledger` where status='posted' AND `posts` where status='posted') with NO row limit.
    Checks exact SHA-256, source reference path/SHA, full dHash/aHash, horizontally mirrored dHash,
    and center-crop dHash (catching framed or letterbox-padded duplicates).
    """
    if generation_id is not None:
        already = (
            db.query(Post)
            .filter(Post.generation_id == generation_id, Post.status == "posted")
            .first()
        )
        if already is not None:
            return True, f"Generation #{generation_id} was already posted to Facebook (Post #{already.id})."

    norm_src = _norm_ref_path(source_ref_path)

    posted_rows = db.query(PostedImageHistory).all()
    for p in posted_rows:
        if generation_id is not None and p.generation_id == generation_id:
            return True, f"Generation #{generation_id} is already in posted Facebook history."
        if sha256 and (sha256 == p.image_sha256 or sha256 == p.source_ref_sha256):
            return True, f"Exact SHA-256 match with already-posted {p.deity_id} Facebook post (gen #{p.generation_id})."
        if source_ref_sha256 and (source_ref_sha256 == p.source_ref_sha256 or source_ref_sha256 == p.image_sha256):
            return True, f"Source reference already posted on Facebook (gen #{p.generation_id})."
        if norm_src and p.source_ref_path and _norm_ref_path(p.source_ref_path) == norm_src:
            return True, f"Reference file '{p.source_ref_path}' was already posted on Facebook (gen #{p.generation_id})."
        if dhash and p.image_dhash:
            d_dist = hamming_distance_hex(dhash, p.image_dhash)
            if d_dist <= dhash_threshold:
                return True, f"Visually matches already-posted {p.deity_id} Facebook post (gen #{p.generation_id}, distance={d_dist}/64)."
            if mirror_dhash and hamming_distance_hex(mirror_dhash, p.image_dhash) <= dhash_threshold:
                return True, f"Mirrored visual duplicate of already-posted {p.deity_id} Facebook post (gen #{p.generation_id})."
            if ahash and p.image_ahash:
                a_dist = hamming_distance_hex(ahash, p.image_ahash)
                if d_dist <= 16 and a_dist <= ahash_threshold:
                    return True, f"Perceptually matches already-posted {p.deity_id} Facebook post (gen #{p.generation_id}, d={d_dist}, a={a_dist})."
        if center_dhash and p.image_path:
            p_mirror, p_center = _get_posted_extra_hashes(p.image_path)
            if p_center and hamming_distance_hex(center_dhash, p_center) <= 10:
                return True, f"Cropped/framed visual match with already-posted {p.deity_id} Facebook post (gen #{p.generation_id})."
            if mirror_dhash and p_mirror and hamming_distance_hex(mirror_dhash, p_mirror) <= dhash_threshold:
                return True, f"Mirrored match with already-posted {p.deity_id} Facebook post (gen #{p.generation_id})."

    # Secondary check against ContentLedger status='posted' in case any row was written directly
    posted_ledger = db.query(ContentLedger).filter(ContentLedger.status == "posted").all()
    for r in posted_ledger:
        if generation_id is not None and r.generation_id == generation_id:
            return True, f"Generation #{generation_id} is marked posted in content ledger."
        if sha256 and (sha256 == r.image_sha256 or sha256 == r.source_ref_sha256):
            return True, f"Exact match with posted {r.deity_id} image (gen #{r.generation_id})."
        if source_ref_sha256 and (source_ref_sha256 == r.source_ref_sha256 or source_ref_sha256 == r.image_sha256):
            return True, f"Source image already posted in gen #{r.generation_id}."
        if norm_src and r.source_ref_path and _norm_ref_path(r.source_ref_path) == norm_src:
            return True, f"Source file '{r.source_ref_path}' already posted in gen #{r.generation_id}."
        if dhash and r.image_dhash:
            d_dist = hamming_distance_hex(dhash, r.image_dhash)
            if d_dist <= dhash_threshold:
                return True, f"Visually matches posted {r.deity_id} image (gen #{r.generation_id}, distance={d_dist}/64)."
            if mirror_dhash and hamming_distance_hex(mirror_dhash, r.image_dhash) <= dhash_threshold:
                return True, f"Mirrored visual duplicate of posted {r.deity_id} image (gen #{r.generation_id})."
            if ahash and r.image_ahash and d_dist <= 16 and hamming_distance_hex(ahash, r.image_ahash) <= ahash_threshold:
                return True, f"Perceptually matches posted {r.deity_id} image (gen #{r.generation_id})."

    return False, ""


def check_content_uniqueness(
    db: Session,
    *,
    sha256: str,
    dhash: str,
    ahash: str,
    caption: str,
    hashtags: list[str],
    mirror_dhash: str = "",
    center_dhash: str = "",
    source_ref_sha256: str = "",
    source_ref_path: str = "",
    exclude_generation_id: int | None = None,
    visual_threshold: int = 10,
    caption_threshold: float = 0.78,
    hashtag_threshold: float = 0.80,
) -> DedupeCheckResult:
    reasons: list[str] = []
    min_dist = 64
    max_cap_sim = 0.0
    max_tag_sim = 0.0
    already_posted = False

    # 0. STRICT FULL-HISTORY CHECK against ALL permanently recorded posted Facebook images (NO LIMIT!)
    posted_hit, posted_reason = is_image_already_posted(
        db,
        sha256=sha256,
        dhash=dhash,
        ahash=ahash,
        mirror_dhash=mirror_dhash,
        center_dhash=center_dhash,
        source_ref_sha256=source_ref_sha256,
        source_ref_path=source_ref_path,
        generation_id=None,  # exclude_generation_id doesn't bypass an already-posted match
        dhash_threshold=max(12, visual_threshold),
    )
    if posted_hit:
        already_posted = True
        min_dist = 0
        reasons.append(posted_reason)

    # Check ALL active ContentLedger rows (posted, approved, queued — NEVER rejected/cancelled)
    # with NO .limit(250) truncation on visual fingerprints!
    q = db.query(ContentLedger).filter(ContentLedger.status.in_(["posted", "approved", "queued"]))
    if exclude_generation_id is not None:
        q = q.filter(ContentLedger.generation_id != exclude_generation_id)
    active_history = q.order_by(ContentLedger.id.desc()).all()

    cap_tokens = normalize_tokens(caption)
    tag_set = {t.lower().strip() for t in hashtags if t.strip()}
    norm_src = _norm_ref_path(source_ref_path)

    for idx, item in enumerate(active_history):
        # 1. Exact SHA-256 / source_ref check
        if sha256 and item.image_sha256 and sha256 == item.image_sha256:
            min_dist = 0
            reasons.append(f"Exact duplicate image of generation #{item.generation_id} ({item.status}).")
            if item.status == "posted":
                already_posted = True
            break

        if source_ref_sha256 and item.source_ref_sha256 and source_ref_sha256 == item.source_ref_sha256:
            min_dist = 0
            reasons.append(f"Duplicate source reference of generation #{item.generation_id} ({item.status}).")
            if item.status == "posted":
                already_posted = True
            break

        if norm_src and item.source_ref_path and _norm_ref_path(item.source_ref_path) == norm_src:
            min_dist = 0
            reasons.append(f"Reference '{item.source_ref_path}' already used in generation #{item.generation_id} ({item.status}).")
            if item.status == "posted":
                already_posted = True
            break

        # 2. Perceptual hash distance (combined dHash, mirrored dHash & aHash)
        d_dist = hamming_distance_hex(dhash, item.image_dhash)
        if mirror_dhash and item.image_dhash:
            d_dist = min(d_dist, hamming_distance_hex(mirror_dhash, item.image_dhash))
        a_dist = hamming_distance_hex(ahash, item.image_ahash)
        combined = min(d_dist, int((d_dist + a_dist) / 2))
        if combined < min_dist:
            min_dist = combined
        if combined <= visual_threshold:
            reasons.append(
                f"Visually similar to previous {item.deity_id} image (generation #{item.generation_id}, distance={combined}/64)."
            )
            if item.status == "posted":
                already_posted = True

        # 3 & 4. Caption & hashtag freshness over the most recent 200 active items
        if idx < 200:
            if item.caption_text:
                sim = jaccard_similarity(cap_tokens, normalize_tokens(item.caption_text))
                if sim > max_cap_sim:
                    max_cap_sim = sim

            if item.hashtags_json:
                try:
                    prev_tags = {str(x).lower().strip() for x in json.loads(item.hashtags_json)}
                except Exception:
                    prev_tags = set()
                tsim = jaccard_similarity(tag_set, prev_tags)
                if tsim > max_tag_sim:
                    max_tag_sim = tsim

    if max_cap_sim >= caption_threshold:
        reasons.append(f"Caption too similar to recent post ({int(max_cap_sim * 100)}% word overlap).")
    if max_tag_sim >= hashtag_threshold:
        reasons.append(f"Hashtag set overlaps too closely with a recent post ({int(max_tag_sim * 100)}%).")

    if already_posted or min_dist == 0:
        uniqueness_score = 0
    elif min_dist <= visual_threshold:
        uniqueness_score = max(10, int((min_dist / max(1, visual_threshold)) * 45))
    elif min_dist <= 14:
        uniqueness_score = 55 + (min_dist - visual_threshold) * 5
    else:
        # With 300+ posted images, a genuinely distinct image typically has min_dist 16..28/64
        uniqueness_score = min(100, 75 + int((min_dist - 14) * 2.5))
    return DedupeCheckResult(
        is_unique=len(reasons) == 0,
        min_visual_distance=min_dist,
        uniqueness_score=uniqueness_score,
        max_caption_similarity=round(max_cap_sim, 3),
        max_hashtag_overlap=round(max_tag_sim, 3),
        reasons=reasons,
        already_posted=already_posted,
    )


def record_in_ledger(
    db: Session,
    *,
    generation_id: int,
    deity_id: str,
    quality: ImageQualityReport,
    caption: str,
    hashtags: list[str],
    status: str = "queued",
    source_ref_sha256: str = "",
    source_ref_path: str = "",
) -> ContentLedger:
    existing = db.query(ContentLedger).filter(ContentLedger.generation_id == generation_id).first()
    if existing:
        existing.image_sha256 = quality.sha256
        existing.image_dhash = quality.dhash
        existing.image_ahash = quality.ahash
        if source_ref_sha256:
            existing.source_ref_sha256 = source_ref_sha256
        if source_ref_path:
            existing.source_ref_path = source_ref_path
        existing.caption_hash = caption_fingerprint(caption)
        existing.caption_text = caption
        existing.hashtags_json = json.dumps(hashtags, ensure_ascii=False)
        # Never downgrade a permanently posted ledger entry back to queued/rejected
        if existing.status != "posted" or status == "posted":
            existing.status = status
        db.commit()
        db.refresh(existing)
        return existing

    entry = ContentLedger(
        generation_id=generation_id,
        deity_id=deity_id,
        image_sha256=quality.sha256,
        image_dhash=quality.dhash,
        image_ahash=quality.ahash,
        source_ref_sha256=source_ref_sha256,
        source_ref_path=source_ref_path,
        caption_hash=caption_fingerprint(caption),
        caption_text=caption,
        hashtags_json=json.dumps(hashtags, ensure_ascii=False),
        status=status,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def reconcile_posted_history_and_ledger(db: Session) -> dict[str, int]:
    """
    Idempotent startup & maintenance reconciliation:
      1. Backfills `posted_images` from every `Post(status='posted')` & `Generation(status='posted')`.
      2. Syncs `ContentLedger.status='posted'` for posted generations and frees stale
         `ContentLedger.status='approved'` rows whose posts were all cancelled/failed.
      3. Purges any `pending_review` items or `scheduled` posts whose images match
         previously posted Facebook images or duplicate another active item.
    """
    backfilled_posted = 0
    freed_cancelled_ledger = 0
    purged_pending_dupes = 0
    cancelled_scheduled_dupes = 0

    # 1. Backfill PostedImageHistory from all posted Post rows
    posted_posts = db.query(Post).filter(Post.status == "posted").order_by(Post.id.asc()).all()
    posted_gen_ids: set[int] = set()
    existing_post_ids = {r[0] for r in db.query(PostedImageHistory.post_id).filter(PostedImageHistory.post_id.isnot(None)).all()}
    existing_gen_ids = {r[0] for r in db.query(PostedImageHistory.generation_id).filter(PostedImageHistory.generation_id.isnot(None)).all()}

    for post in posted_posts:
        posted_gen_ids.add(post.generation_id)
        gen = db.get(Generation, post.generation_id)
        if not gen:
            continue
        ledger = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
        if ledger and ledger.status != "posted":
            ledger.status = "posted"
        if post.id not in existing_post_ids and gen.id not in existing_gen_ids:
            record_posted_image(
                db,
                post_id=post.id,
                generation_id=gen.id,
                deity_id=gen.deity_id,
                image_path=gen.image_path,
                fb_post_id=post.fb_post_id or "",
                posted_at=post.posted_at,
            )
            existing_post_ids.add(post.id)
            existing_gen_ids.add(gen.id)
            backfilled_posted += 1

    # Also backfill any Generation marked status='posted' even if Post row was deleted
    posted_gens = db.query(Generation).filter(Generation.status == "posted").all()
    for gen in posted_gens:
        posted_gen_ids.add(gen.id)
        if gen.id not in existing_gen_ids:
            record_posted_image(
                db,
                post_id=None,
                generation_id=gen.id,
                deity_id=gen.deity_id,
                image_path=gen.image_path,
                posted_at=gen.created_at,
            )
            existing_gen_ids.add(gen.id)
            backfilled_posted += 1

    db.commit()

    # 2. Free stale ContentLedger rows stuck in 'approved' or 'queued' when their posts were cancelled/rejected
    active_sched_gen_ids = {
        r[0] for r in db.query(Post.generation_id).filter(Post.status == "scheduled").all()
    }
    active_pending_gen_ids = {
        r[0]
        for r in db.query(Generation.id)
        .filter(Generation.approval_status == "pending_review")
        .all()
    }
    stale_ledgers = (
        db.query(ContentLedger)
        .filter(ContentLedger.status.in_(["approved", "queued"]))
        .all()
    )
    for row in stale_ledgers:
        if row.generation_id in posted_gen_ids:
            row.status = "posted"
        elif row.generation_id not in active_sched_gen_ids and row.generation_id not in active_pending_gen_ids:
            gen = db.get(Generation, row.generation_id)
            # Only keep draft generations in ledger if they are not rejected/cancelled
            has_cancelled_post = (
                db.query(Post.id)
                .filter(Post.generation_id == row.generation_id, Post.status.in_(["cancelled", "failed"]))
                .first()
                is not None
            )
            if gen is None or gen.approval_status == "rejected" or has_cancelled_post:
                row.status = "cancelled"
                freed_cancelled_ledger += 1
    db.commit()

    # Helper to compute/fetch fingerprints for a Generation
    def _gen_hashes(g: Generation) -> tuple[str, str, str, str, str]:
        led = db.query(ContentLedger).filter(ContentLedger.generation_id == g.id).first()
        sha = led.image_sha256 if led else ""
        dh = led.image_dhash if led else ""
        ah = led.image_ahash if led else ""
        src_sha = led.source_ref_sha256 if led else ""
        src_path = led.source_ref_path if led else ""
        if (not sha or not dh) and g.image_path:
            fp = GENERATED_DIR / Path(g.image_path).name
            if fp.exists():
                try:
                    raw = fp.read_bytes()
                    sha = sha or compute_sha256(raw)
                    with Image.open(io.BytesIO(raw)) as im:
                        rgb = im.convert("RGB")
                        dh = dh or compute_dhash(rgb)
                        ah = ah or compute_ahash(rgb)
                except Exception:
                    pass
        return sha, dh, ah, src_sha, src_path

    # 3. Cancel any scheduled posts whose image was ALREADY posted on Facebook or duplicates an earlier scheduled post
    sched_posts = (
        db.query(Post)
        .filter(Post.status == "scheduled")
        .order_by(Post.scheduled_at.asc(), Post.id.asc())
        .all()
    )
    seen_sched_shas: set[str] = set()
    seen_sched_dhashes: list[str] = []
    seen_sched_refs: set[str] = set()
    for p in sched_posts:
        gen = db.get(Generation, p.generation_id)
        if not gen:
            continue
        sha, dh, ah, src_sha, src_path = _gen_hashes(gen)
        is_dup, reason = is_image_already_posted(
            db,
            sha256=sha,
            dhash=dh,
            ahash=ah,
            source_ref_sha256=src_sha,
            source_ref_path=src_path,
            generation_id=gen.id,
        )
        if not is_dup:
            norm_p = _norm_ref_path(src_path)
            if (sha and sha in seen_sched_shas) or (norm_p and norm_p in seen_sched_refs) or (
                dh and any(hamming_distance_hex(dh, prev_d) <= 10 for prev_d in seen_sched_dhashes)
            ):
                is_dup = True
                reason = "Duplicate of another already-scheduled Facebook post."

        if is_dup:
            p.status = "cancelled"
            p.error = f"Auto-excluded duplicate: {reason}"
            gen.approval_status = "rejected"
            gen.status = "draft"
            led = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
            if led and led.status != "posted":
                led.status = "cancelled"
            cancelled_scheduled_dupes += 1
        else:
            if sha:
                seen_sched_shas.add(sha)
            if dh:
                seen_sched_dhashes.append(dh)
            if src_path:
                seen_sched_refs.add(_norm_ref_path(src_path))
    db.commit()

    # 4. Purge any pending_review items whose image matches PostedImageHistory or an active scheduled/pending item
    pending_gens = (
        db.query(Generation)
        .filter(Generation.approval_status == "pending_review")
        .order_by(Generation.id.desc())
        .all()
    )
    seen_pending_shas = set(seen_sched_shas)
    seen_pending_dhashes = list(seen_sched_dhashes)
    seen_pending_refs = set(seen_sched_refs)
    for gen in pending_gens:
        sha, dh, ah, src_sha, src_path = _gen_hashes(gen)
        is_dup, reason = is_image_already_posted(
            db,
            sha256=sha,
            dhash=dh,
            ahash=ah,
            source_ref_sha256=src_sha,
            source_ref_path=src_path,
            generation_id=gen.id,
        )
        if not is_dup:
            norm_p = _norm_ref_path(src_path)
            if (sha and sha in seen_pending_shas) or (norm_p and norm_p in seen_pending_refs) or (
                dh and any(hamming_distance_hex(dh, prev_d) <= 10 for prev_d in seen_pending_dhashes)
            ):
                is_dup = True
                reason = "Duplicate of an image already in the review or scheduled queue."

        if is_dup:
            gen.approval_status = "rejected"
            gen.status = "draft"
            gen.uniqueness_score = 0
            gen.compliance_notes = f"Excluded by strict deduplication: {reason}"
            led = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
            if led and led.status != "posted":
                led.status = "rejected"
            purged_pending_dupes += 1
        else:
            if sha:
                seen_pending_shas.add(sha)
            if dh:
                seen_pending_dhashes.append(dh)
            if src_path:
                seen_pending_refs.add(_norm_ref_path(src_path))
    db.commit()

    # 5. Release orphaned never-posted ledger rows whose generation failed or whose scheduled post was deleted
    #    (strictly NEVER touches status == 'posted' rows!)
    orphaned_ledger = (
        db.query(ContentLedger)
        .filter(ContentLedger.status.in_(["approved", "queued"]))
        .all()
    )
    released_orphans = 0
    for led in orphaned_ledger:
        gen = db.get(Generation, led.generation_id)
        if gen is None or gen.status == "failed":
            led.status = "cancelled"
            released_orphans += 1
            continue
        if gen.status == "scheduled":
            has_active_post = (
                db.query(Post)
                .filter(Post.generation_id == gen.id, Post.status == "scheduled")
                .first()
                is not None
            )
            if not has_active_post:
                gen.status = "draft"
                led.status = "cancelled"
                released_orphans += 1
    if released_orphans:
        db.commit()

    # 6. Auto-clean stale pending_review / scheduled rows whose temporary generated file was wiped on redeploy
    stale_missing = 0
    for gen in (
        db.query(Generation)
        .filter(Generation.approval_status == "pending_review", Generation.image_path != "")
        .all()
    ):
        fp = GENERATED_DIR / Path(gen.image_path).name
        if not fp.exists():
            gen.approval_status = "rejected"
            gen.status = "draft"
            led = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
            if led and led.status != "posted":
                led.status = "cancelled"
            stale_missing += 1

    for post in db.query(Post).filter(Post.status == "scheduled").all():
        gen = post.generation
        if gen and gen.image_path:
            fp = GENERATED_DIR / Path(gen.image_path).name
            if not fp.exists():
                post.status = "cancelled"
                post.error = "Temporary image file cleared after server redeploy"
                gen.status = "draft"
                led = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
                if led and led.status != "posted":
                    led.status = "cancelled"
                stale_missing += 1

    if stale_missing:
        db.commit()

    return {
        "backfilled_posted": backfilled_posted,
        "freed_cancelled_ledger": freed_cancelled_ledger,
        "purged_pending_dupes": purged_pending_dupes,
        "cancelled_scheduled_dupes": cancelled_scheduled_dupes,
    }
