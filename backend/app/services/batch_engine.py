from __future__ import annotations

"""
10-Post Unique Lord Batch Generator, IST Slot Scheduler & Continuous Daily Engine.

Exact IST (Asia/Kolkata, UTC+05:30) Active Scheduler Window:
  10:00 PM IST to Next Day 10:00 AM IST (12-hour overnight & morning window)
  1. Night          : 10:00 PM – 02:00 AM IST
  2. Brahma Muhurta : 02:00 AM – 06:00 AM IST
  3. Morning        : 06:00 AM – 10:00 AM IST
"""

import json
import logging
import random
import uuid
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from sqlalchemy.orm import Session

from app.config import GENERATED_DIR
from app.models import ContentLedger, Deity, FbPage, Generation, Occasion, Post, PostedImageHistory, Setting
from app.services.caption import generate_caption_and_hashtags
from app.services.compliance import validate_auto_approval, validate_facebook_compliance
from app.services.dedupe import (
    _norm_ref_path,
    check_content_uniqueness,
    hamming_distance_hex,
    is_image_already_posted,
    reconcile_posted_history_and_ledger,
    record_in_ledger,
    validate_image_quality,
)
from app.services.hashtags import build_hashtags
from app.services.image_post import postprocess_image, refine_reference_image
from app.services.image_providers import (
    CuratedFallbackProvider,
    CuratedLibraryProvider,
    generate_with_fallback,
)
from app.services.prompt_builder import NEGATIVE_PROMPT, STYLE_ADDONS, build_prompt, parse_size
from app.services.reference_library import (
    compare_against_references,
    get_reference_palette_for_deity,
    is_reference_already_used,
    load_reference_bytes_clean,
    pick_best_unused_reference,
    scan_all_references,
)

# Non-deity symbols & minor/non-target figures excluded from automatic Hindu Gods batches
EXCLUDED_FROM_AUTO_BATCH: set[str] = {
    "om_symbolic",
    "pancha_bhuta",
    "jyotirlingas",
    "indra",
    "kubera",
    "vishwakarma",
    "swami_vivekananda",
    "adi_shankaracharya",
    "raghavendra",
}

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

# Default active scheduler window: 10:00 PM IST to next day 10:00 AM IST
IST_WINDOW_START_HOUR = 22
IST_WINDOW_START_MINUTE = 0
IST_WINDOW_END_HOUR = 10
IST_WINDOW_END_MINUTE = 0
IST_WINDOW_LABEL = "10:00 PM IST – Next Day 10:00 AM IST"

# (slot_key, label, start_h, start_m, end_h, end_m, optimal_start_h, optimal_start_m, optimal_end_h, optimal_end_m)
# Spans overnight cycle starting at 10:00 PM IST (cycle day D) through 10:00 AM IST (day D+1)
IST_TIME_SLOTS = [
    ("night", "Night (10:00 PM – 2:00 AM IST)", 22, 0, 2, 0, 22, 10, 1, 45),
    ("brahma_muhurta", "Brahma Muhurta (2:00 AM – 6:00 AM IST)", 2, 0, 6, 0, 2, 15, 5, 45),
    ("morning", "Morning (6:00 AM – 10:00 AM IST)", 6, 0, 10, 0, 6, 15, 9, 45),
]


def is_within_ist_window(
    dt_utc: datetime,
    *,
    start_hour: int = IST_WINDOW_START_HOUR,
    start_minute: int = IST_WINDOW_START_MINUTE,
    end_hour: int = IST_WINDOW_END_HOUR,
    end_minute: int = IST_WINDOW_END_MINUTE,
) -> bool:
    """
    Returns True if `dt_utc` falls inside the configured IST active window.
    Supports both same-day windows (start < end) and overnight wrap-around
    windows such as 10:00 PM IST (22:00) to next day 10:00 AM IST (10:00).
    """
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    dt_ist = dt_utc.astimezone(IST)
    mins = dt_ist.hour * 60 + dt_ist.minute
    start_m = start_hour * 60 + start_minute
    end_m = end_hour * 60 + end_minute
    if start_m == end_m:
        return True
    if start_m < end_m:
        return start_m <= mins < end_m
    # Overnight window (e.g., 22:00 -> next day 10:00)
    return mins >= start_m or mins < end_m

BATCH_STYLES = list(STYLE_ADDONS.keys())

# Real image search & curated library only — AI deity image generation is strictly prohibited
BATCH_PROVIDERS_WITH_LIBRARY = [
    CuratedLibraryProvider(),
]


def _slot_label_for_ist_dt(dt_ist: datetime) -> str:
    mins = dt_ist.hour * 60 + dt_ist.minute
    if mins >= 22 * 60 or mins < 2 * 60:
        return "Night (10:00 PM – 2:00 AM IST)"
    if 2 * 60 <= mins < 6 * 60:
        return "Brahma Muhurta (2:00 AM – 6:00 AM IST)"
    return "Morning (6:00 AM – 10:00 AM IST)"


def _cycle_slot_dt(cycle_date, hour: int, minute: int) -> datetime:
    """Maps a time inside the 10:00 PM -> next day 10:00 AM IST overnight cycle to its exact IST datetime."""
    d = cycle_date if hour >= IST_WINDOW_START_HOUR else (cycle_date + timedelta(days=1))
    return datetime.combine(d, time(hour, minute), tzinfo=IST)


def compute_next_ist_slots(
    db: Session,
    count: int = 10,
    start_from: datetime | None = None,
    *,
    ignore_existing: bool = False,
) -> list[tuple[datetime, str]]:
    """
    Computes the next `count` open IST posting timestamps distributed across the
    10:00 PM IST – Next Day 10:00 AM IST active scheduler window:
      - Night          : 10:00 PM – 02:00 AM IST
      - Brahma Muhurta : 02:00 AM – 06:00 AM IST
      - Morning        : 06:00 AM – 10:00 AM IST
    Avoids slots that already have a scheduled post and adds organic random minute
    jitter for natural engagement & Meta anti-spam compliance.
    """
    now_ist = (start_from or datetime.now(timezone.utc)).astimezone(IST)

    # Map already-occupied (cycle_date_iso, slot_key) pairs from active scheduled posts
    occupied: set[tuple[str, str]] = set()
    if not ignore_existing:
        existing_sched = (
            db.query(Post)
            .filter(Post.status == "scheduled", Post.scheduled_at.isnot(None))
            .all()
        )
        for p in existing_sched:
            dt = p.scheduled_at
            if dt is None:
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_ist = dt.astimezone(IST)
            m = dt_ist.hour * 60 + dt_ist.minute
            if m >= 22 * 60:
                occupied.add((dt_ist.date().isoformat(), "night"))
            elif m < 2 * 60:
                occupied.add(((dt_ist.date() - timedelta(days=1)).isoformat(), "night"))
            elif 2 * 60 <= m < 6 * 60:
                occupied.add(((dt_ist.date() - timedelta(days=1)).isoformat(), "brahma_muhurta"))
            elif 6 * 60 <= m < 10 * 60:
                occupied.add(((dt_ist.date() - timedelta(days=1)).isoformat(), "morning"))

    results: list[tuple[datetime, str]] = []
    # Start at day_offset = -1 to catch an ongoing overnight cycle that began yesterday at 10:00 PM IST
    day_offset = -1
    while len(results) < count and day_offset < 60:
        cycle_date = (now_ist + timedelta(days=day_offset)).date()
        date_key = cycle_date.isoformat()

        for slot_key, label, sh, sm, eh, em, oh1, om1, oh2, om2 in IST_TIME_SLOTS:
            if len(results) >= count:
                break
            if (date_key, slot_key) in occupied:
                continue

            win_start = _cycle_slot_dt(cycle_date, sh, sm)
            win_end = _cycle_slot_dt(cycle_date, eh, em)

            # Skip slot if less than 5 minutes remain in it
            earliest = max(win_start, now_ist + timedelta(minutes=5 if not results else 15))
            if earliest >= win_end - timedelta(minutes=5):
                continue

            # Schedule the very first post inside the currently active IST window promptly (5–10 min)
            # so approved batches begin publishing without waiting hours; spread subsequent slots organically.
            if not results and win_start <= now_ist < win_end:
                chosen_ist = min(win_end - timedelta(minutes=3), now_ist + timedelta(minutes=random.randint(5, 10)))
            else:
                opt_start = max(earliest, _cycle_slot_dt(cycle_date, oh1, om1))
                opt_end = min(win_end - timedelta(minutes=5), _cycle_slot_dt(cycle_date, oh2, om2))
                if opt_start >= opt_end:
                    chosen_ist = earliest
                else:
                    span_mins = max(1, int((opt_end - opt_start).total_seconds() // 60))
                    chosen_ist = opt_start + timedelta(minutes=random.randint(0, span_mins))

            occupied.add((date_key, slot_key))
            results.append((chosen_ist.astimezone(timezone.utc), label))

        day_offset += 1

    return results


def reschedule_pending_posts_to_ist_window(db: Session, start_from: datetime | None = None) -> int:
    """Re-aligns all pending scheduled posts into the active 10:00 PM IST – Next Day 10:00 AM IST slots."""
    pending = (
        db.query(Post)
        .filter(Post.status == "scheduled")
        .order_by(Post.scheduled_at.asc(), Post.id.asc())
        .all()
    )
    if not pending:
        return 0
    slots = compute_next_ist_slots(db, count=len(pending), start_from=start_from, ignore_existing=True)
    updated = 0
    for idx, post in enumerate(pending):
        if idx >= len(slots):
            break
        sched_utc, slot_label = slots[idx]
        post.scheduled_at = sched_utc
        if post.generation:
            post.generation.slot_label = slot_label
        updated += 1
    db.commit()
    return updated


def rebalance_scheduled_queue_diversity(db: Session, start_from: datetime | None = None) -> dict[str, int]:
    """
    1. Runs strict deduplication reconciliation (`reconcile_posted_history_and_ledger`) so any
       scheduled duplicate of an already-posted Facebook image is immediately cancelled.
    2. Re-orders the remaining scheduled queue in strict round-robin deity diversity order
       (least-recently-posted deity first, maximum gap between repeated deities) and assigns
       fresh 10:00 PM IST – Next Day 10:00 AM IST timestamps.
    """
    rec = reconcile_posted_history_and_ledger(db)
    pending = (
        db.query(Post)
        .filter(Post.status == "scheduled")
        .order_by(Post.scheduled_at.asc(), Post.id.asc())
        .all()
    )
    if not pending:
        return {**rec, "rebalanced": 0}

    # Rank deities by most-recent Facebook post (lower rank = posted longer ago / never posted recently)
    recent_posted_rows = (
        db.query(Generation.deity_id)
        .join(Post, Post.generation_id == Generation.id)
        .filter(Post.status == "posted")
        .order_by(Post.posted_at.desc(), Post.id.desc())
        .limit(30)
        .all()
    )
    recent_penalty: dict[str, int] = {}
    for idx, (did,) in enumerate(recent_posted_rows):
        if did not in recent_penalty:
            recent_penalty[did] = len(recent_posted_rows) - idx

    # Group pending posts by deity_id
    buckets: dict[str, list[Post]] = {}
    for p in pending:
        did = p.generation.deity_id if p.generation else f"post_{p.id}"
        buckets.setdefault(did, []).append(p)

    # Round-robin across deities ordered by least-recently-posted first
    ordered_deities = sorted(buckets.keys(), key=lambda d: (recent_penalty.get(d, 0), d))
    interleaved: list[Post] = []
    while any(buckets.values()):
        for d in ordered_deities:
            if buckets[d]:
                interleaved.append(buckets[d].pop(0))

    slots = compute_next_ist_slots(db, count=len(interleaved), start_from=start_from, ignore_existing=True)
    for idx, post in enumerate(interleaved):
        if idx >= len(slots):
            break
        sched_utc, slot_label = slots[idx]
        post.scheduled_at = sched_utc
        if post.generation:
            post.generation.slot_label = slot_label
    db.commit()
    return {**rec, "rebalanced": len(interleaved)}


def count_deities_with_unused_references(db: Session) -> int:
    """Counts how many distinct approved Hindu Gods currently have >=1 never-used verified image."""
    approved_ids = [
        d.id
        for d in db.query(Deity)
        .filter(Deity.is_active == 1, Deity.allow_auto_schedule == 1)
        .all()
        if d.id not in EXCLUDED_FROM_AUTO_BATCH
    ]
    return sum(
        1
        for did in approved_ids
        if pick_best_unused_reference(db, did, allow_already_used=False) is not None
    )


def pick_diverse_deities(
    db: Session,
    count: int = 10,
    *,
    require_real_reference: bool = True,
) -> list[Deity]:
    """
    Picks `count` distinct, culturally approved Hindu Gods (allow_auto_schedule == 1),
    strictly avoiding held deities (Sri Rama Darbar, Navagraha), excluding non-deity
    symbols/obscure figures, and strongly prioritizing deities that have verified
    authentic artwork in E:\\DevotionalImages so zero generic Om placeholders appear.
    """
    approved_deities = [
        d
        for d in db.query(Deity)
        .filter(Deity.is_active == 1, Deity.allow_auto_schedule == 1)
        .order_by(Deity.sort_order.asc())
        .all()
        if d.id not in EXCLUDED_FROM_AUTO_BATCH
    ]
    if not approved_deities:
        return []

    # Discover which deities actually have verified high-quality reference artwork
    refs_all = scan_all_references()
    ref_counts: dict[str, int] = {}
    for r in refs_all:
        ref_counts[r.deity_id] = ref_counts.get(r.deity_id, 0) + 1

    # Track recent deities with tight cooldown (last 8 posted + last 12 generated/queued)
    # and compute exact recency + active scheduled-queue counts so least-recently-posted gods go FIRST!
    cutoff_7d = datetime.now(timezone.utc) - timedelta(days=7)
    recent_posted_ids = [
        row[0]
        for row in db.query(Generation.deity_id)
        .join(Post, Post.generation_id == Generation.id)
        .filter(Post.status == "posted")
        .order_by(Post.posted_at.desc(), Post.id.desc())
        .limit(24)
        .all()
    ]
    recent_ledger_ids = [
        row[0]
        for row in db.query(ContentLedger.deity_id)
        .filter(ContentLedger.status.in_(["posted", "approved", "queued"]))
        .order_by(ContentLedger.id.desc())
        .limit(24)
        .all()
    ]
    recent_gen_ids = [
        row[0]
        for row in db.query(Generation.deity_id)
        .filter(Generation.created_at >= cutoff_7d, Generation.approval_status != "rejected")
        .order_by(Generation.id.desc())
        .limit(12)
        .all()
    ]
    # Cooldown set: avoid deities posted in the last 8 posts or created in the last 8 generations
    recent_set = set(recent_posted_ids[:8]) | set(recent_gen_ids[:8])

    # Count how many posts per deity are ALREADY waiting in the scheduled queue
    sched_counts: dict[str, int] = {}
    for (did,) in (
        db.query(Generation.deity_id)
        .join(Post, Post.generation_id == Generation.id)
        .filter(Post.status == "scheduled")
        .all()
    ):
        sched_counts[did] = sched_counts.get(did, 0) + 1

    recency_rank: dict[str, int] = {}
    combined_recent = recent_posted_ids + recent_ledger_ids + recent_gen_ids
    for idx, did in enumerate(combined_recent):
        if did not in recency_rank:
            recency_rank[did] = len(combined_recent) - idx

    # Strictly separate deities that genuinely have >=1 NEVER-POSTED & NEVER-USED verified image
    posted_rows = db.query(PostedImageHistory).all()
    ledger_rows = (
        db.query(ContentLedger)
        .filter(ContentLedger.status.in_(["posted", "approved", "queued"]))
        .all()
    )
    deities_with_unused: set[str] = set()
    for r in refs_all:
        if r.deity_id in deities_with_unused:
            continue
        if not is_reference_already_used(r, ledger_rows, posted_rows):
            deities_with_unused.add(r.deity_id)

    # Tier 1: Deities with NEVER-USED verified artwork AND not in recent cooldown
    ref_fresh_unused = [d for d in approved_deities if d.id in deities_with_unused and d.id not in recent_set]
    # Tier 2: Deities with NEVER-USED verified artwork (in recent cooldown, sorted least-recent first)
    ref_used_with_unused = [d for d in approved_deities if d.id in deities_with_unused and d.id in recent_set]

    # Sort deterministically by (already_scheduled_count, recency_rank, jitter) so no deity repeats early!
    ref_fresh_unused.sort(key=lambda d: (sched_counts.get(d.id, 0), recency_rank.get(d.id, 0), random.random()))
    ref_used_with_unused.sort(key=lambda d: (sched_counts.get(d.id, 0), recency_rank.get(d.id, 0), random.random()))

    if require_real_reference:
        # STRICT ZERO-DUPLICATE GUARANTEE: Never pick exhausted deities unless caller explicitly allows AI fill!
        ordered = ref_fresh_unused + ref_used_with_unused
        return ordered[: min(count, len(ordered))]

    # Extended pool for AI generation / offline test mode (still prioritizes fresh deities first)
    ref_used_other = [d for d in approved_deities if ref_counts.get(d.id, 0) > 0 and d.id not in deities_with_unused]
    ref_used_other.sort(key=lambda d: recency_rank.get(d.id, 0))
    no_ref_fresh = [d for d in approved_deities if ref_counts.get(d.id, 0) == 0 and d.id not in recent_set and d.sort_order <= 32]
    no_ref_older = [d for d in approved_deities if ref_counts.get(d.id, 0) == 0 and d not in no_ref_fresh]
    random.shuffle(no_ref_fresh)
    ordered = (
        ref_fresh_unused
        + no_ref_fresh
        + ref_used_with_unused
        + ref_used_other
        + sorted(no_ref_older, key=lambda d: recency_rank.get(d.id, 0))
    )
    return ordered[: min(count, len(ordered))]


def _pick_occasion_for_deity(db: Session, deity: Deity) -> Occasion | None:
    direct = db.query(Occasion).filter(Occasion.default_deity_id == deity.id).first()
    if direct:
        return direct
    return db.get(Occasion, "daily_good_morning")


async def _generate_single_unique_item(
    db: Session,
    *,
    deity: Deity,
    occasion: Occasion | None,
    style: str,
    size: str,
    language: str,
    batch_id: str,
    slot_label: str,
    source_mode: str = "best_quality",  # best_quality | refined_reference | ai_traditional
    use_fast_offline: bool = False,
    include_ai_disclosure: bool = False,
    add_frame: bool = False,
    add_mantra_overlay: bool = False,
    batch_seen_shas: set[str] | None = None,
    batch_seen_dhashes: list[str] | None = None,
    batch_seen_refs: set[str] | None = None,
) -> Generation | None:
    w, h = parse_size(size)
    ref_palette = get_reference_palette_for_deity(deity.id)
    extra_hint = f"guided by traditional reference palette ({ref_palette})" if ref_palette else ""
    prompt = build_prompt(deity, style, extra_prompt=extra_hint)

    seen_shas = batch_seen_shas if batch_seen_shas is not None else set()
    seen_dhashes = batch_seen_dhashes if batch_seen_dhashes is not None else []
    seen_refs = batch_seen_refs if batch_seen_refs is not None else set()

    # Enforce zero AI-generated deity images: coerce any legacy 'ai_traditional' request to real search references
    effective_source_mode = "best_quality" if source_mode == "ai_traditional" else source_mode

    # Strict zero-duplicate image rule: ONLY pick verified real references NEVER posted on FB and NEVER queued!
    ref_candidates = []
    if not use_fast_offline and effective_source_mode in ("best_quality", "refined_reference"):
        posted_rows = db.query(PostedImageHistory).all()
        ledger_rows = (
            db.query(ContentLedger)
            .filter(ContentLedger.status.in_(["posted", "approved", "queued"]))
            .all()
        )
        for cand in scan_all_references(deity_id=deity.id):
            norm_fn = _norm_ref_path(cand.filename)
            if cand.sha256 in seen_shas or norm_fn in seen_refs:
                continue
            if any(c.sha256 == cand.sha256 for c in ref_candidates):
                continue
            if any(hamming_distance_hex(cand.dhash, dh) <= 10 for dh in seen_dhashes):
                continue
            if is_reference_already_used(cand, ledger_rows, posted_rows):
                continue
            ref_candidates.append(cand)

    best_path: Path | None = None
    best_provider = "external_ref"
    best_seed = random.randint(1, 999_999_999)
    best_quality = None
    best_dedupe = None
    best_caption = ""
    best_tags: list[str] = []
    chosen_source_sha = ""
    chosen_source_path = ""

    # Strictly real search-sourced references only in live mode (zero AI image generation!)
    if not use_fast_offline and not ref_candidates:
        logger.info("Skipped %s — no unused real image search artwork available (AI deity generation disabled).", deity.id)
        return None

    max_attempts = min(6, len(ref_candidates)) if ref_candidates else 1
    for attempt in range(max_attempts):
        seed = random.randint(1, 999_999_999)

        if ref_candidates:
            chosen_ref = ref_candidates[attempt % len(ref_candidates)]
            chosen_source_sha = chosen_ref.sha256
            chosen_source_path = chosen_ref.filename
            raw_ref_bytes = load_reference_bytes_clean(chosen_ref)
            raw_bytes = refine_reference_image(raw_ref_bytes, style=style)
            provider_name = f"{chosen_ref.source}_refined" if effective_source_mode == "refined_reference" else chosen_ref.source
        else:
            # Offline unit-test mode only (use_fast_offline=True)
            chosen_source_sha = ""
            chosen_source_path = ""
            try:
                provider_name, raw_bytes = await generate_with_fallback(
                    [CuratedFallbackProvider()],
                    prompt=prompt,
                    negative=NEGATIVE_PROMPT,
                    width=w,
                    height=h,
                    seed=seed,
                    db=db,
                    deity_id=deity.id,
                    deity_name=deity.name,
                    iconography=deity.iconography,
                    mantra=deity.mantra,
                    style=style,
                    occasion_name=occasion.name if occasion else "Daily Blessings",
                    skip_library=True,
                )
            except Exception as gen_err:
                logger.info("Offline fallback unavailable for %s: %s", deity.id, gen_err)
                break

        out_path = postprocess_image(
            raw_bytes=raw_bytes,
            deity=deity,
            size_str=size,
            add_frame=add_frame,
            add_mantra_overlay=add_mantra_overlay,
            trim_bottom_badge=False,
        )
        quality = validate_image_quality(out_path)

        # In-batch visual duplicate guard (perceptual check in live mode; exact SHA check in offline test mode)
        in_batch_dup = (
            (quality.sha256 and quality.sha256 in seen_shas)
            or (
                not use_fast_offline
                and quality.dhash
                and any(hamming_distance_hex(quality.dhash, dh) <= 10 for dh in seen_dhashes)
            )
        )

        # Guarantee >= 12 deity-specific devotional hashtags AND 100% unique timeless caption (no Day/Date/Time)
        recent_tag_rows = (
            db.query(ContentLedger.hashtags_json)
            .filter(ContentLedger.status.in_(["posted", "approved", "queued"]))
            .order_by(ContentLedger.id.desc())
            .limit(4)
            .all()
        )
        recent_hashtags: set[str] = set()
        for (hj,) in recent_tag_rows:
            try:
                for t in json.loads(hj or "[]"):
                    recent_hashtags.add(str(t).strip().lower())
            except Exception:
                pass

        caption = ""
        tags: list[str] = []
        dedupe = None
        for _text_try in range(6):
            caption, tags = await generate_caption_and_hashtags(
                deity=deity,
                occasion=occasion,
                language=language,
                mode="template",
                include_ai_disclosure=include_ai_disclosure,
                hashtag_count=13,
                recent_hashtags=recent_hashtags,
            )
            dedupe = check_content_uniqueness(
                db,
                sha256=quality.sha256,
                dhash=quality.dhash,
                ahash=quality.ahash,
                mirror_dhash=quality.mirror_dhash,
                center_dhash=quality.center_dhash,
                caption=caption,
                hashtags=tags,
                source_ref_sha256=chosen_source_sha,
                source_ref_path=chosen_source_path,
            )
            if dedupe.max_caption_similarity < 0.65 and dedupe.max_hashtag_overlap < 0.72:
                break
            tags = build_hashtags(deity, occasion, count=13, shuffle=True, avoid_tags=recent_hashtags)

        assert dedupe is not None

        # STRICT ZERO-TEXT / ZERO-WATERMARK + ANTI-HUMAN-PORTRAIT + ZERO-DUPLICATE REJECTION
        wm_clean = True
        deity_vis_ok = True
        if not use_fast_offline:
            from app.services.deity_visual_guard import detect_non_deity_human_portrait
            from app.services.watermark_guard import detect_image_text_or_watermark

            wm_clean, wm_reason, _ = detect_image_text_or_watermark(out_path)
            if not wm_clean:
                logger.info("Batch guard rejected watermarked/text image for %s (%s): %s", deity.id, out_path.name, wm_reason)
            deity_vis_ok, vis_reason, _ = detect_non_deity_human_portrait(out_path, deity_id=deity.id)
            if not deity_vis_ok:
                logger.warning("Batch guard rejected suspected non-deity portrait for %s (%s): %s", deity.id, out_path.name, vis_reason)

        visual_ok = (
            quality.passed
            and wm_clean
            and deity_vis_ok
            and not dedupe.already_posted
            and not in_batch_dup
            and (use_fast_offline or dedupe.min_visual_distance > 10)
        )
        if visual_ok:
            best_path = out_path
            best_provider = provider_name
            best_seed = seed
            best_quality = quality
            best_dedupe = dedupe
            best_caption = caption
            best_tags = tags
            break

        # Discard rejected/duplicate temporary output immediately
        if out_path.exists():
            try:
                out_path.unlink()
            except Exception:
                pass

    if best_path is None or best_quality is None or best_dedupe is None:
        logger.info("Skipped %s — no fresh non-duplicate devotional image available right now.", deity.id)
        return None

    ref_aligned, ref_summary, _ref_cnt = compare_against_references(best_path, deity.id)
    if not ref_aligned:
        # Refine image automatically if quality score fell short of reference standard
        refined = refine_reference_image(best_path.read_bytes(), style=style)
        refined_path = postprocess_image(refined, deity=deity, size_str=size, add_frame=add_frame)
        refined_quality = validate_image_quality(refined_path)
        if refined_quality.passed:
            try:
                best_path.unlink(missing_ok=True)
            except Exception:
                pass
            best_path = refined_path
            best_quality = refined_quality
        else:
            refined_path.unlink(missing_ok=True)

    compliance = validate_facebook_compliance(
        caption=best_caption,
        hashtags=best_tags,
        image_width=best_quality.width,
        image_height=best_quality.height,
        deity_name=deity.name,
        prompt=prompt,
        provider=best_provider,
        allow_auto_schedule=bool(deity.allow_auto_schedule),
    )

    notes_parts = [ref_summary]
    if best_dedupe.is_unique:
        notes_parts.append(f"Unique (visual distance {best_dedupe.min_visual_distance}/64)")
    else:
        notes_parts.extend(best_dedupe.reasons)
    if compliance.compliant:
        notes_parts.append(f"FB Policy Compliant ({compliance.score}/100)")
    else:
        notes_parts.extend(compliance.violations)

    gen = Generation(
        deity_id=deity.id,
        occasion_id=occasion.id if occasion else None,
        style=style,
        size=size,
        language=language,
        prompt=prompt,
        seed=best_seed,
        provider=best_provider,
        image_path=best_path.name,
        caption=best_caption,
        hashtags=json.dumps(best_tags, ensure_ascii=False),
        status="draft",
        batch_id=batch_id,
        approval_status="pending_review",
        uniqueness_score=best_dedupe.uniqueness_score,
        compliance_score=compliance.score,
        compliance_notes=" • ".join(notes_parts),
        slot_label=slot_label,
    )
    db.add(gen)
    db.commit()
    db.refresh(gen)

    record_in_ledger(
        db,
        generation_id=gen.id,
        deity_id=deity.id,
        quality=best_quality,
        caption=best_caption,
        hashtags=best_tags,
        status="queued",
        source_ref_sha256=chosen_source_sha,
        source_ref_path=chosen_source_path,
    )

    # Track in-batch fingerprints to prevent any same-batch duplicate
    if best_quality.sha256:
        seen_shas.add(best_quality.sha256)
    if chosen_source_sha:
        seen_shas.add(chosen_source_sha)
    if best_quality.dhash:
        seen_dhashes.append(best_quality.dhash)
    if chosen_source_path:
        seen_refs.add(_norm_ref_path(chosen_source_path))

    return gen


async def generate_unique_lord_batch(
    db: Session,
    *,
    count: int = 10,
    language: str = "Telugu",
    size: str = "1080x1350",
    source_mode: str = "best_quality",
    add_frame: bool = False,
    add_mantra_overlay: bool = False,
    include_ai_disclosure: bool = False,
    use_fast_offline: bool = False,
) -> dict:
    count = max(1, min(15, count))
    # Reconcile posted history & cancelled ledger entries so genuinely fresh references are always available
    if not use_fast_offline:
        reconcile_posted_history_and_ledger(db)

    batch_id = f"batch_{datetime.now(IST).strftime('%Y%m%d_%H%M')}_{uuid.uuid4().hex[:6]}"
    # Strictly enforce real search-sourced deity images in live mode (zero AI generation!)
    effective_source_mode = "best_quality" if source_mode == "ai_traditional" else source_mode

    # First select deities with genuinely unused, never-posted authentic search references
    deities = pick_diverse_deities(
        db,
        count=max(count + 6, 18) if not use_fast_offline else count,
        require_real_reference=not use_fast_offline,
    )

    prefetch_triggered = False
    # If unused real search references are fewer than requested, run automated Playwright
    # Google Images ("Hindu Deities") + Bing Images ("Hindu Deities 4K") collection — NEVER AI!
    if not use_fast_offline and len(deities) < count:
        try:
            from app.services.free_sources_downloader import (
                DEFAULT_BING_QUERY,
                DEFAULT_GOOGLE_QUERY,
                DEFAULT_SOURCES,
                find_deities_needing_fresh_images,
                run_free_sources_download_job,
                start_smart_prefetch_latest,
            )

            needing = find_deities_needing_fresh_images(max_deities=max(12, count + 2))
            await run_free_sources_download_job(
                sources=list(DEFAULT_SOURCES),
                use_live_browser=True,
                show_browser=False,
                target_format=size,
                images_per_deity=2,
                only_missing=False,
                deity_ids=needing or None,
                google_query=DEFAULT_GOOGLE_QUERY,
                bing_query=DEFAULT_BING_QUERY,
            )
            prefetch_triggered = True
            deities = pick_diverse_deities(
                db,
                count=max(count + 6, 18),
                require_real_reference=True,
            )
            if len(deities) < count:
                start_smart_prefetch_latest(target_format=size, images_per_deity=2, show_browser=False)
        except Exception as pf_err:
            logger.debug("Auto Playwright image search replenish note: %s", pf_err)

    slots = compute_next_ist_slots(db, count=count)
    generated_items: list[Generation] = []
    skipped_duplicates = 0
    batch_seen_shas: set[str] = set()
    batch_seen_dhashes: list[str] = []
    batch_seen_refs: set[str] = set()

    for idx, deity in enumerate(deities):
        if len(generated_items) >= count:
            break
        occasion = _pick_occasion_for_deity(db, deity)
        style = BATCH_STYLES[idx % len(BATCH_STYLES)]
        slot_idx = len(generated_items)
        slot_label = slots[slot_idx][1] if slot_idx < len(slots) else IST_TIME_SLOTS[slot_idx % 3][1]
        gen = await _generate_single_unique_item(
            db,
            deity=deity,
            occasion=occasion,
            style=style,
            size=size,
            language=language,
            batch_id=batch_id,
            slot_label=slot_label,
            source_mode=effective_source_mode,
            use_fast_offline=use_fast_offline,
            include_ai_disclosure=False,
            add_frame=add_frame,
            add_mantra_overlay=add_mantra_overlay,
            batch_seen_shas=batch_seen_shas,
            batch_seen_dhashes=batch_seen_dhashes,
            batch_seen_refs=batch_seen_refs,
        )
        if gen is None:
            skipped_duplicates += 1
            continue
        generated_items.append(gen)

    notice = ""
    if len(generated_items) < count:
        notice = (
            f"Generated {len(generated_items)} strictly unique, never-posted Hindu God image(s) "
            f"(excluded {skipped_duplicates} exhausted/duplicate candidate(s)). "
            + (
                "Background downloader has automatically started fetching fresh new Hindu God images."
                if prefetch_triggered
                else "Click 'Fetch Latest God Images' to download more fresh Hindu God artwork."
            )
        )

    return {
        "batch_id": batch_id,
        "count": len(generated_items),
        "items": generated_items,
        "suggested_slots": slots[: len(generated_items)],
        "skipped_duplicates": skipped_duplicates,
        "prefetch_triggered": prefetch_triggered,
        "notice": notice,
    }


async def clean_and_rearrange_review_queue(
    db: Session,
    *,
    count: int = 10,
    language: str = "Telugu",
    size: str = "1080x1350",
    source_mode: str = "best_quality",
    add_frame: bool = False,
    add_mantra_overlay: bool = False,
    include_ai_disclosure: bool = False,
) -> dict:
    """
    Clears all stale/unapproved pending_review items (including any old Om placeholders,
    low-quality AI renders, or obscure entries) while preserving all posted & scheduled
    Facebook history intact, then builds a fresh verified Hindu Gods review batch.
    """
    stale_items = (
        db.query(Generation)
        .filter(Generation.approval_status == "pending_review")
        .all()
    )
    cleared_count = len(stale_items)
    stale_ids = [g.id for g in stale_items]
    for g in stale_items:
        g.approval_status = "rejected"
        g.status = "draft"

    if stale_ids:
        (
            db.query(ContentLedger)
            .filter(
                ContentLedger.generation_id.in_(stale_ids),
                ContentLedger.status == "queued",
            )
            .update({ContentLedger.status: "rejected"}, synchronize_session=False)
        )
    db.commit()

    fresh = await generate_unique_lord_batch(
        db,
        count=count,
        language=language,
        size=size,
        source_mode=source_mode,
        add_frame=add_frame,
        add_mantra_overlay=add_mantra_overlay,
        include_ai_disclosure=include_ai_disclosure,
        use_fast_offline=False,
    )
    fresh["cleared_count"] = cleared_count
    return fresh


async def regenerate_review_item(db: Session, generation_id: int) -> Generation:
    old = db.get(Generation, generation_id)
    if not old:
        raise ValueError(f"Generation #{generation_id} not found")
    deity = db.get(Deity, old.deity_id)
    if not deity:
        raise ValueError(f"Deity '{old.deity_id}' not found")
    occasion = db.get(Occasion, old.occasion_id) if old.occasion_id else _pick_occasion_for_deity(db, deity)

    # Mark old ledger entry rejected (never delete if posted) so we don't repeat the same image either
    old_ledger = db.query(ContentLedger).filter(ContentLedger.generation_id == old.id).first()
    old_sha = old_ledger.image_sha256 if old_ledger else ""
    old_dhash = old_ledger.image_dhash if old_ledger else ""
    old_src_path = _norm_ref_path(old_ledger.source_ref_path) if old_ledger else ""

    next_style = random.choice(BATCH_STYLES)
    w, h = parse_size(old.size)
    seed = random.randint(1, 999_999_999)
    prompt = build_prompt(deity, next_style)

    # Strictly pick a NEVER-POSTED, NEVER-QUEUED, ZERO-TEXT/WATERMARK reference different from the current card
    from app.services.watermark_guard import detect_image_text_or_watermark

    posted_rows = db.query(PostedImageHistory).all()
    ledger_rows = (
        db.query(ContentLedger)
        .filter(ContentLedger.status.in_(["posted", "approved", "queued"]))
        .all()
    )

    def _find_fresh_clean_ref() -> ReferenceImageEntry | None:
        for cand in scan_all_references(deity_id=deity.id):
            if old_src_path and _norm_ref_path(cand.filename) == old_src_path:
                continue
            if old_sha and cand.sha256 == old_sha:
                continue
            if old_dhash and hamming_distance_hex(cand.dhash, old_dhash) <= 14:
                continue
            if is_reference_already_used(cand, ledger_rows, posted_rows):
                continue
            wm_ok, _wm_rsn, _ = detect_image_text_or_watermark(cand.path)
            if not wm_ok:
                continue
            return cand
        return None

    alt_ref = _find_fresh_clean_ref()

    # On-demand Recreate Process: if local library has 0 unused clean images for this deity,
    # automatically fetch fresh zero-text, zero-watermark, deduplicated images from Google/Bing/Free sources!
    if alt_ref is None:
        try:
            from app.services.free_sources_downloader import (
                DEFAULT_SOURCES,
                run_free_sources_download_job,
            )

            logger.info("Recreate triggered on-demand fetch for %s (%s)...", deity.name, deity.id)
            await run_free_sources_download_job(
                sources=list(DEFAULT_SOURCES),
                use_live_browser=True,
                show_browser=False,
                target_format=old.size or "1080x1350",
                images_per_deity=2,
                only_missing=False,
                deity_ids=[deity.id],
            )
            alt_ref = _find_fresh_clean_ref()
        except Exception as dl_err:
            logger.warning("On-demand Recreate fetch warning for %s: %s", deity.id, dl_err)

    chosen_source_sha = ""
    chosen_source_path = ""
    if alt_ref is not None:
        chosen_source_sha = alt_ref.sha256
        chosen_source_path = alt_ref.filename
        raw_bytes = refine_reference_image(load_reference_bytes_clean(alt_ref), style=next_style)
        provider_name = f"{alt_ref.source}_refined"
    else:
        # Strictly prohibit AI-generated deity images — never fall back to AI providers!
        raise ValueError(
            f"Could not find a new authentic, zero-text, never-posted image for {deity.name} from Google/Bing Images right now "
            "(AI deity image generation is strictly disabled). Try 'Start Playwright Download' or 'Replace Art'."
        )

    out_path = postprocess_image(
        raw_bytes=raw_bytes,
        deity=deity,
        size_str=old.size,
        trim_bottom_badge=False,
    )
    quality = validate_image_quality(out_path)
    if not quality.passed:
        out_path.unlink(missing_ok=True)
        raise ValueError("Regenerated image failed quality validation: " + "; ".join(quality.issues))

    wm_final_ok, wm_final_reason, _ = detect_image_text_or_watermark(out_path)
    if not wm_final_ok:
        out_path.unlink(missing_ok=True)
        raise ValueError(f"Regenerated image rejected by Zero-Text/Watermark guard ({wm_final_reason}). Click Recreate again.")

    from app.services.deity_visual_guard import detect_non_deity_human_portrait

    vis_final_ok, vis_final_reason, _ = detect_non_deity_human_portrait(out_path, deity_id=deity.id)
    if not vis_final_ok:
        out_path.unlink(missing_ok=True)
        raise ValueError(f"Regenerated image rejected by Authentic Deity Visual Guard ({vis_final_reason}). Click Recreate again.")

    recent_tag_rows = (
        db.query(ContentLedger.hashtags_json)
        .filter(ContentLedger.status.in_(["posted", "approved", "queued"]))
        .order_by(ContentLedger.id.desc())
        .limit(4)
        .all()
    )
    recent_tags: set[str] = set()
    for (hj,) in recent_tag_rows:
        try:
            for t in json.loads(hj or "[]"):
                recent_tags.add(str(t).strip().lower())
        except Exception:
            pass

    caption, tags = await generate_caption_and_hashtags(
        deity=deity,
        occasion=occasion,
        language=old.language,
        mode="template",
        hashtag_count=13,
        recent_hashtags=recent_tags,
    )
    dedupe = check_content_uniqueness(
        db,
        sha256=quality.sha256,
        dhash=quality.dhash,
        ahash=quality.ahash,
        mirror_dhash=quality.mirror_dhash,
        center_dhash=quality.center_dhash,
        caption=caption,
        hashtags=tags,
        source_ref_sha256=chosen_source_sha,
        source_ref_path=chosen_source_path,
        exclude_generation_id=old.id,
    )
    if dedupe.already_posted or dedupe.min_visual_distance <= 10:
        out_path.unlink(missing_ok=True)
        raise ValueError(
            "Regenerated image matched an already-posted or queued image — blocked by strict deduplication. "
            "Click Recreate again to pull the next page of fresh artwork."
        )

    compliance = validate_facebook_compliance(
        caption=caption,
        hashtags=tags,
        image_width=quality.width,
        image_height=quality.height,
        deity_name=deity.name,
        prompt=prompt,
        provider=provider_name,
        allow_auto_schedule=bool(deity.allow_auto_schedule),
    )

    old.style = next_style
    old.prompt = prompt
    old.seed = seed
    old.provider = provider_name
    old.image_path = out_path.name
    old.caption = caption
    old.hashtags = json.dumps(tags, ensure_ascii=False)
    old.approval_status = "pending_review"
    old.uniqueness_score = dedupe.uniqueness_score
    old.compliance_score = compliance.score
    old.compliance_notes = (
        f"Recreated & Verified 10/10 • Unique ({dedupe.uniqueness_score}%, distance {dedupe.min_visual_distance}/64) • "
        f"FB Policy Compliant ({compliance.score}/100)"
        if dedupe.is_unique and compliance.compliant
        else " • ".join(dedupe.reasons + compliance.violations)
    )
    db.commit()
    db.refresh(old)

    record_in_ledger(
        db,
        generation_id=old.id,
        deity_id=deity.id,
        quality=quality,
        caption=caption,
        hashtags=tags,
        status="queued",
        source_ref_sha256=chosen_source_sha,
        source_ref_path=chosen_source_path,
    )
    return old


def replace_or_refine_item_image(
    db: Session,
    *,
    generation_id: int,
    raw_image_bytes: bytes | None = None,
    style: str | None = None,
    add_frame: bool = False,
    add_mantra_overlay: bool = False,
    save_to_library: bool = False,
    allow_duplicate_override: bool = False,
) -> Generation:
    """
    Supports Scheduler image replacement & refinement of an existing image:
    - If raw_image_bytes is provided: replaces the card's image with the user's authentic
      devotional reference, applies Bharat devotional refinement, and runs 4-layer duplicate
      detection + quality + Facebook policy validation.
    - If raw_image_bytes is None: refines the card's existing image with traditional framing/clarity.
    """
    from app.config import LIBRARY_DIR
    from app.services.image_post import refine_reference_image

    gen = db.get(Generation, generation_id)
    if not gen:
        raise ValueError(f"Generation #{generation_id} not found")
    deity = db.get(Deity, gen.deity_id)
    if not deity:
        raise ValueError(f"Deity '{gen.deity_id}' not found")

    active_style = style or gen.style or "Traditional Tanjore"
    if raw_image_bytes is None:
        existing_path = GENERATED_DIR / Path(gen.image_path).name
        if not existing_path.exists():
            raise ValueError("Existing image file not found to refine.")
        source_bytes = existing_path.read_bytes()
        provider_label = "refined_existing"
    else:
        source_bytes = raw_image_bytes
        provider_label = "replaced_reference"

    refined_bytes = refine_reference_image(source_bytes, style=active_style)
    out_path = postprocess_image(
        raw_bytes=refined_bytes,
        deity=deity,
        size_str=gen.size or "1080x1350",
        add_frame=add_frame,
        add_mantra_overlay=add_mantra_overlay,
    )
    quality = validate_image_quality(out_path)
    if not quality.passed:
        out_path.unlink(missing_ok=True)
        raise ValueError("Image quality validation failed: " + "; ".join(quality.issues))

    try:
        tags = json.loads(gen.hashtags or "[]")
    except Exception:
        tags = []

    dedupe = check_content_uniqueness(
        db,
        sha256=quality.sha256,
        dhash=quality.dhash,
        ahash=quality.ahash,
        caption=gen.caption,
        hashtags=tags if isinstance(tags, list) else [],
        exclude_generation_id=gen.id,
    )

    if raw_image_bytes is not None and (dedupe.already_posted or (not allow_duplicate_override and dedupe.min_visual_distance <= 10)):
        out_path.unlink(missing_ok=True)
        raise ValueError(
            "Duplicate or already-posted Facebook image detected "
            f"(visual distance {dedupe.min_visual_distance}/64). Please choose a unique never-posted devotional image."
        )

    if save_to_library and raw_image_bytes is not None:
        lib_dir = LIBRARY_DIR / deity.id
        lib_dir.mkdir(parents=True, exist_ok=True)
        (lib_dir / f"verified_ref_{random.randint(1000, 9999)}.jpg").write_bytes(refined_bytes)

    compliance = validate_facebook_compliance(
        caption=gen.caption,
        hashtags=tags if isinstance(tags, list) else [],
        image_width=quality.width,
        image_height=quality.height,
        deity_name=deity.name,
        prompt=gen.prompt,
        provider=provider_label,
        allow_auto_schedule=bool(deity.allow_auto_schedule),
    )

    gen.image_path = out_path.name
    gen.style = active_style
    gen.provider = provider_label
    gen.uniqueness_score = dedupe.uniqueness_score
    gen.compliance_score = compliance.score
    gen.compliance_notes = (
        f"Authentic Bharat Reference • Unique ({dedupe.uniqueness_score}%) • "
        f"FB Policy Compliant ({compliance.score}/100)"
    )
    db.commit()
    db.refresh(gen)

    record_in_ledger(
        db,
        generation_id=gen.id,
        deity_id=deity.id,
        quality=quality,
        caption=gen.caption,
        hashtags=tags if isinstance(tags, list) else [],
        status="approved" if gen.approval_status == "approved" else "queued",
    )
    return gen


def approve_and_schedule_generations(
    db: Session,
    *,
    generation_ids: list[int],
    page_id: int,
) -> list[Post]:
    fb_page = db.get(FbPage, page_id)
    if not fb_page:
        raise ValueError("Selected Facebook Page not found")

    # Collect fingerprints of already-scheduled posts so we never schedule two duplicates
    active_sched_ids = [
        r[0] for r in db.query(Post.generation_id).filter(Post.status == "scheduled").all()
    ]
    sched_ledgers = (
        db.query(ContentLedger).filter(ContentLedger.generation_id.in_(active_sched_ids)).all()
        if active_sched_ids
        else []
    )
    seen_shas = {r.image_sha256 for r in sched_ledgers if r.image_sha256}
    seen_dhashes = [r.image_dhash for r in sched_ledgers if r.image_dhash]
    seen_refs = {_norm_ref_path(r.source_ref_path) for r in sched_ledgers if r.source_ref_path}
    seen_gen_ids = set(active_sched_ids)

    gens: list[Generation] = []
    for gid in generation_ids:
        if gid in seen_gen_ids:
            continue
        g = db.get(Generation, gid)
        if not g or g.compliance_score < 70:
            continue

        ledger = db.query(ContentLedger).filter(ContentLedger.generation_id == g.id).first()
        sha = ledger.image_sha256 if ledger else ""
        dh = ledger.image_dhash if ledger else ""
        ah = ledger.image_ahash if ledger else ""
        src_sha = ledger.source_ref_sha256 if ledger else ""
        src_path = ledger.source_ref_path if ledger else ""

        if (not sha or not dh) and g.image_path:
            fp = GENERATED_DIR / Path(g.image_path).name
            if fp.exists():
                q = validate_image_quality(fp)
                sha, dh, ah = q.sha256, q.dhash, q.ahash

        # Strict block: NEVER schedule an already-posted Facebook image!
        already_posted, reason = is_image_already_posted(
            db,
            sha256=sha,
            dhash=dh,
            ahash=ah,
            source_ref_sha256=src_sha,
            source_ref_path=src_path,
            generation_id=g.id,
        )
        norm_p = _norm_ref_path(src_path)
        is_sched_dup = (
            (sha and sha in seen_shas)
            or (norm_p and norm_p in seen_refs)
            or (dh and g.provider != "devotional_studio_art" and any(hamming_distance_hex(dh, prev_d) <= 10 for prev_d in seen_dhashes))
        )
        if already_posted or is_sched_dup:
            g.approval_status = "rejected"
            g.status = "draft"
            g.uniqueness_score = 0
            g.compliance_notes = f"Blocked from scheduling: {reason or 'Duplicate of another scheduled image.'}"
            if ledger and ledger.status != "posted":
                ledger.status = "rejected"
            db.commit()
            continue

        # Full 10-Point Auto-Approval Validation Gate before moving to posting queue
        img_fp = GENERATED_DIR / Path(g.image_path).name if g.image_path else Path("")
        deity_obj = db.get(Deity, g.deity_id)
        try:
            g_tags = json.loads(g.hashtags or "[]")
        except Exception:
            g_tags = []
        auto_val = validate_auto_approval(
            image_path=img_fp,
            caption=g.caption or "",
            hashtags=g_tags if isinstance(g_tags, list) else [],
            deity_name=deity_obj.name if deity_obj else g.deity_id,
            already_posted=already_posted,
            is_duplicate_recent=is_sched_dup,
            provider=g.provider or "",
            allow_auto_schedule=bool(deity_obj.allow_auto_schedule) if deity_obj else True,
            skip_ocr_for_offline_test=(g.provider in ("devotional_studio_art", "replaced_reference")),
        )
        if not auto_val.approved:
            g.approval_status = "rejected"
            g.status = "draft"
            g.compliance_notes = auto_val.summary
            if ledger and ledger.status != "posted":
                ledger.status = "rejected"
            db.commit()
            logger.info("Auto-Approval rejected Generation #%s (%s): %s", g.id, g.deity_id, auto_val.summary)
            continue

        seen_gen_ids.add(g.id)
        if sha:
            seen_shas.add(sha)
        if dh:
            seen_dhashes.append(dh)
        if norm_p:
            seen_refs.add(norm_p)
        gens.append(g)

    if not gens:
        return []

    slots = compute_next_ist_slots(db, count=len(gens))
    created_posts: list[Post] = []
    for idx, gen in enumerate(gens):
        sched_utc, slot_label = slots[idx]
        gen.approval_status = "approved"
        gen.status = "scheduled"
        gen.slot_label = slot_label

        ledger = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
        if ledger and ledger.status != "posted":
            ledger.status = "approved"

        post = Post(
            generation_id=gen.id,
            fb_page_id=fb_page.id,
            scheduled_at=sched_utc,
            status="scheduled",
        )
        db.add(post)
        db.commit()
        db.refresh(post)
        created_posts.append(post)

    return created_posts


def get_auto_mode_config(db: Session) -> dict:
    def _get(k: str, default: str) -> str:
        row = db.get(Setting, k)
        return row.value if row else default

    return {
        "enabled": _get("continuous_auto_enabled", "false").lower() == "true",
        "auto_approve": _get("continuous_auto_approve", "false").lower() == "true",
        "page_id": int(_get("continuous_auto_page_id", "1") or "1"),
        "language": _get("continuous_auto_language", "Telugu"),
        "size": _get("continuous_auto_size", "1080x1350"),
        "target_buffer_posts": int(_get("continuous_buffer_posts", "9") or "9"),
    }


def save_auto_mode_config(db: Session, cfg: dict) -> dict:
    mapping = {
        "continuous_auto_enabled": "true" if cfg.get("enabled") else "false",
        "continuous_auto_approve": "true" if cfg.get("auto_approve") else "false",
        "continuous_auto_page_id": str(cfg.get("page_id", 1)),
        "continuous_auto_language": str(cfg.get("language", "Telugu")),
        "continuous_auto_size": str(cfg.get("size", "1080x1350")),
        "continuous_buffer_posts": str(cfg.get("target_buffer_posts", 9)),
    }
    for k, v in mapping.items():
        row = db.get(Setting, k)
        if row is None:
            db.add(Setting(key=k, value=v))
        else:
            row.value = v
    db.commit()
    return get_auto_mode_config(db)


async def ensure_continuous_daily_queue(db: Session) -> int:
    """
    Hourly APScheduler worker: when Continuous Daily Auto-Post is enabled,
    keeps upcoming Morning / Afternoon / Evening IST slots continuously supplied
    with fresh, deduplicated, Facebook-policy-compliant Lord posts.
    """
    cfg = get_auto_mode_config(db)
    if not cfg["enabled"]:
        return 0

    now_utc = datetime.now(timezone.utc)
    upcoming_count = (
        db.query(Post)
        .filter(Post.status == "scheduled", Post.scheduled_at >= now_utc)
        .count()
    )
    pending_review_count = (
        db.query(Generation)
        .filter(Generation.approval_status == "pending_review")
        .count()
    )
    total_buffered = upcoming_count + pending_review_count
    needed = max(0, cfg["target_buffer_posts"] - total_buffered)
    if needed <= 0:
        return 0

    to_generate = min(needed, 6)
    logger.info("Continuous Daily Auto-Post: replenishing %s unique Lord post(s)...", to_generate)
    res = await generate_unique_lord_batch(
        db,
        count=to_generate,
        language=cfg["language"],
        size=cfg["size"],
        include_ai_disclosure=False,
    )
    items: list[Generation] = res["items"]
    if cfg["auto_approve"] and items:
        approve_and_schedule_generations(
            db,
            generation_ids=[g.id for g in items],
            page_id=cfg["page_id"],
        )
    return len(items)
