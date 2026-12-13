from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import ContentLedger, Deity, Generation, Post, PostedImageHistory
from app.routers.facebook import _serialize_post
from app.services.batch_engine import (
    IST,
    IST_TIME_SLOTS,
    approve_and_schedule_generations,
    clean_and_rearrange_review_queue,
    compute_next_ist_slots,
    generate_unique_lord_batch,
    get_auto_mode_config,
    regenerate_review_item,
    replace_or_refine_item_image,
    reschedule_pending_posts_to_ist_window,
    save_auto_mode_config,
)

router = APIRouter(prefix="/api/batch", tags=["batch-automation"])


class BatchGenerateRequest(BaseModel):
    count: int = Field(default=10, ge=1, le=15)
    language: str = "Telugu"
    size: str = "1080x1350"
    source_mode: str = "best_quality"  # best_quality | refined_reference (strictly non-AI real search images)
    add_frame: bool = False
    add_mantra_overlay: bool = False
    include_ai_disclosure: bool = False
    use_fast_offline: bool = False


class ReferenceDownloadRequest(BaseModel):
    sources: list[str] = Field(
        default_factory=lambda: ["google_images", "bing_images"]
    )
    use_live_browser: bool = True
    show_browser: bool = True
    target_format: str = "1080x1350"  # 1080x1350 | 1080x1080 | 1080x1920
    images_per_deity: int = Field(default=2, ge=1, le=8)
    only_missing: bool = True
    deity_ids: list[str] | None = None
    google_query: str = "Hindu Deities"
    bing_query: str = "Hindu Deities 4K"


class ReferenceRefineRequest(BaseModel):
    rel_path: str
    target_format: str = "1080x1350"


class ApproveReferenceRequest(BaseModel):
    rel_path: str
    source: str = "devotional_images"
    deity_id: str
    page_id: int
    language: str = "Telugu"
    size: str = "1080x1350"
    style: str = "Traditional Tanjore"


class SchedulerRunRequest(BaseModel):
    mode: str = "run_next"  # run_next | check_due
    post_id: int | None = None


class AutoCycleStartRequest(BaseModel):
    pacing_minutes: int = Field(default=5, ge=5, le=120)
    daily_post_cap: int = Field(default=10, ge=0, le=50)
    batch_size: int = Field(default=10, ge=1, le=15)
    language: str = "Telugu"
    size: str = "1080x1350"
    page_id: int = 1
    auto_regenerate: bool = True
    respect_ist_window: bool = True
    auto_shutdown_at_window_end: bool = True
    window_start_ist: str = "22:00"
    window_end_ist: str = "10:00"
    override_date_ist: str | None = None
    override_start_ist: str | None = None
    override_end_ist: str | None = None
    initial_posted_in_cycle: int | None = None


class AutoCycleUpdateRequest(BaseModel):
    pacing_minutes: int | None = Field(default=None, ge=5, le=120)
    daily_post_cap: int | None = Field(default=None, ge=0, le=50)
    auto_regenerate: bool | None = None
    respect_ist_window: bool | None = None
    auto_shutdown_at_window_end: bool | None = None
    window_start_ist: str | None = None
    window_end_ist: str | None = None
    override_date_ist: str | None = None
    override_start_ist: str | None = None
    override_end_ist: str | None = None


class PrefetchLatestRequest(BaseModel):
    target_format: str = "1080x1350"
    images_per_deity: int = Field(default=2, ge=1, le=5)
    show_browser: bool = False
    google_query: str = "Hindu Deities"
    bing_query: str = "Hindu Deities 4K"


class ApproveBatchRequest(BaseModel):
    page_id: int
    generation_ids: list[int] = Field(default_factory=list)


class AutoModeUpdateRequest(BaseModel):
    enabled: bool
    auto_approve: bool = False
    page_id: int = 1
    language: str = "Telugu"
    size: str = "1080x1350"
    target_buffer_posts: int = Field(default=9, ge=3, le=21)


def _serialize_review_item(g: Generation) -> dict:
    from PIL import Image as PilImage
    from app.config import GENERATED_DIR
    from app.services.image_post import compute_sharpness_score

    try:
        tags = json.loads(g.hashtags or "[]")
    except Exception:
        tags = []
    img_name = Path(g.image_path).name if g.image_path else ""

    sharpness = 80.0
    if img_name:
        fp = GENERATED_DIR / img_name
        if fp.exists():
            try:
                with PilImage.open(fp) as im:
                    sharpness = compute_sharpness_score(im)
            except Exception:
                pass

    if sharpness < 24:
        suggestion = "Soft image — click Refine or Recreate"
    elif g.uniqueness_score < 60:
        suggestion = "Similar to past art — click Recreate or Replace Art"
    elif g.provider == "devotional_studio_art":
        suggestion = "Symbolic card — try Replace Art or Download References"
    else:
        suggestion = "Crisp & FB Ready"

    return {
        "id": g.id,
        "batch_id": g.batch_id,
        "deity_id": g.deity_id,
        "deity_name": g.deity.name if g.deity else g.deity_id,
        "style": g.style,
        "size": g.size,
        "language": g.language,
        "provider": g.provider,
        "image_url": f"/media/generated/{img_name}" if img_name else "",
        "caption": g.caption,
        "hashtags": tags,
        "status": g.status,
        "approval_status": g.approval_status,
        "uniqueness_score": g.uniqueness_score,
        "compliance_score": g.compliance_score,
        "sharpness_score": round(sharpness, 1),
        "quality_suggestion": suggestion,
        "compliance_notes": g.compliance_notes,
        "slot_label": g.slot_label,
        "created_at": g.created_at.isoformat() if g.created_at else "",
    }


@router.post("/generate")
async def create_unique_lord_batch(req: BatchGenerateRequest, db: Session = Depends(get_db)):
    result = await generate_unique_lord_batch(
        db,
        count=req.count,
        language=req.language,
        size=req.size,
        source_mode=req.source_mode,
        add_frame=req.add_frame,
        add_mantra_overlay=req.add_mantra_overlay,
        include_ai_disclosure=req.include_ai_disclosure,
        use_fast_offline=req.use_fast_offline,
    )
    return {
        "batch_id": result["batch_id"],
        "count": result["count"],
        "items": [_serialize_review_item(g) for g in result["items"]],
        "suggested_slots": [
            {
                "scheduled_at_utc": dt.isoformat(),
                "scheduled_at_ist": dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST"),
                "slot_label": lbl,
            }
            for dt, lbl in result["suggested_slots"]
        ],
        "skipped_duplicates": result.get("skipped_duplicates", 0),
        "prefetch_triggered": result.get("prefetch_triggered", False),
        "notice": result.get("notice", ""),
    }


@router.post("/rearrange")
async def rearrange_review_batch(req: BatchGenerateRequest, db: Session = Depends(get_db)):
    """Clears stale/Om/unverified pending items and rebuilds a clean Hindu Gods review batch."""
    result = await clean_and_rearrange_review_queue(
        db,
        count=req.count,
        language=req.language,
        size=req.size,
        source_mode=req.source_mode,
        add_frame=req.add_frame,
        add_mantra_overlay=req.add_mantra_overlay,
        include_ai_disclosure=req.include_ai_disclosure,
    )
    return {
        "batch_id": result["batch_id"],
        "cleared_count": result["cleared_count"],
        "count": result["count"],
        "items": [_serialize_review_item(g) for g in result["items"]],
        "suggested_slots": [
            {
                "scheduled_at_utc": dt.isoformat(),
                "scheduled_at_ist": dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST"),
                "slot_label": lbl,
            }
            for dt, lbl in result["suggested_slots"]
        ],
        "skipped_duplicates": result.get("skipped_duplicates", 0),
        "prefetch_triggered": result.get("prefetch_triggered", False),
        "notice": result.get("notice", ""),
    }


@router.get("/review")
def list_review_queue(db: Session = Depends(get_db)):
    from app.config import GENERATED_DIR
    from app.services.dedupe import (
        _norm_ref_path,
        hamming_distance_hex,
        is_image_already_posted,
        validate_image_quality,
    )

    pending = (
        db.query(Generation)
        .filter(Generation.approval_status == "pending_review")
        .order_by(Generation.id.desc())
        .limit(30)
        .all()
    )

    # Strictly exclude any candidate whose image was already posted on Facebook or duplicates another review item
    clean_pending: list[Generation] = []
    excluded_count = 0
    seen_shas: set[str] = set()
    seen_dhashes: list[str] = []
    seen_refs: set[str] = set()
    dirty = False

    for g in pending:
        led = db.query(ContentLedger).filter(ContentLedger.generation_id == g.id).first()
        # On ephemeral cloud containers (Render), a redeploy wipes local /media/generated files;
        # auto-clean stale pending_review rows whose image file no longer exists on disk so zero 404 cards show!
        if g.image_path:
            fp_check = GENERATED_DIR / Path(g.image_path).name
            if not fp_check.exists():
                g.approval_status = "rejected"
                g.status = "draft"
                g.compliance_notes = "Excluded: temporary image file cleared after server redeploy"
                if led and led.status != "posted":
                    led.status = "cancelled"
                dirty = True
                excluded_count += 1
                continue
        sha = led.image_sha256 if led else ""
        dh = led.image_dhash if led else ""
        ah = led.image_ahash if led else ""
        src_sha = led.source_ref_sha256 if led else ""
        src_path = led.source_ref_path if led else ""
        if (not sha or not dh) and g.image_path:
            fp = GENERATED_DIR / Path(g.image_path).name
            if fp.exists():
                q = validate_image_quality(fp)
                sha, dh, ah = q.sha256, q.dhash, q.ahash

        posted_hit, reason = is_image_already_posted(
            db,
            sha256=sha,
            dhash=dh,
            ahash=ah,
            source_ref_sha256=src_sha,
            source_ref_path=src_path,
            generation_id=g.id,
        )
        norm_p = _norm_ref_path(src_path)
        dup_in_queue = (
            (sha and sha in seen_shas)
            or (norm_p and norm_p in seen_refs)
            or (dh and g.provider != "devotional_studio_art" and any(hamming_distance_hex(dh, prev_d) <= 10 for prev_d in seen_dhashes))
        )
        if posted_hit or dup_in_queue:
            g.approval_status = "rejected"
            g.status = "draft"
            g.uniqueness_score = 0
            g.compliance_notes = f"Excluded: {reason or 'Duplicate image in review queue'}"
            if led and led.status != "posted":
                led.status = "rejected"
            dirty = True
            excluded_count += 1
            continue

        if sha:
            seen_shas.add(sha)
        if dh:
            seen_dhashes.append(dh)
        if norm_p:
            seen_refs.add(norm_p)
        clean_pending.append(g)

    if dirty:
        db.commit()

    return {
        "pending_count": len(clean_pending),
        "excluded_duplicates": excluded_count,
        "items": [_serialize_review_item(g) for g in clean_pending],
    }


@router.post("/{gen_id}/approve")
def approve_single_item(gen_id: int, page_id: int, db: Session = Depends(get_db)):
    posts = approve_and_schedule_generations(db, generation_ids=[gen_id], page_id=page_id)
    if not posts:
        raise HTTPException(status_code=400, detail="Item could not be approved (not found or failed compliance).")
    return _serialize_post(posts[0])


@router.post("/{gen_id}/reject")
def reject_single_item(gen_id: int, db: Session = Depends(get_db)):
    gen = db.get(Generation, gen_id)
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    gen.approval_status = "rejected"
    gen.status = "draft"
    ledger = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
    if ledger:
        ledger.status = "rejected"
    db.commit()
    return {"rejected": True, "id": gen_id}


@router.post("/{gen_id}/regenerate")
async def regenerate_single_item(gen_id: int, db: Session = Depends(get_db)):
    try:
        updated = await regenerate_review_item(db, gen_id)
    except ValueError as err:
        msg = str(err)
        code = 404 if "not found" in msg.lower() else 422
        raise HTTPException(status_code=code, detail=msg) from err
    return _serialize_review_item(updated)


@router.post("/{gen_id}/replace-image")
async def replace_item_image(
    gen_id: int,
    file: UploadFile = File(...),
    style: str = Form(default="Traditional Tanjore"),
    add_frame: bool = Form(default=False),
    add_mantra_overlay: bool = Form(default=False),
    save_to_library: bool = Form(default=False),
    db: Session = Depends(get_db),
):
    raw = await file.read()
    if not raw or len(raw) < 256:
        raise HTTPException(status_code=400, detail="Please select or paste a valid devotional image.")
    try:
        updated = replace_or_refine_item_image(
            db,
            generation_id=gen_id,
            raw_image_bytes=raw,
            style=style,
            add_frame=add_frame,
            add_mantra_overlay=add_mantra_overlay,
            save_to_library=save_to_library,
        )
    except ValueError as err:
        msg = str(err)
        code = 409 if "duplicate" in msg.lower() else 400
        raise HTTPException(status_code=code, detail=msg) from err
    return _serialize_review_item(updated)


@router.post("/{gen_id}/refine-image")
def refine_existing_item_image(
    gen_id: int,
    add_frame: bool = True,
    add_mantra_overlay: bool = False,
    db: Session = Depends(get_db),
):
    try:
        updated = replace_or_refine_item_image(
            db,
            generation_id=gen_id,
            raw_image_bytes=None,
            add_frame=add_frame,
            add_mantra_overlay=add_mantra_overlay,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    return _serialize_review_item(updated)


@router.put("/deity-approval/{deity_id}")
def set_deity_scheduler_approval(deity_id: str, approved: bool, db: Session = Depends(get_db)):
    deity = db.get(Deity, deity_id)
    if not deity:
        raise HTTPException(status_code=404, detail="Deity not found")
    deity.allow_auto_schedule = 1 if approved else 0
    db.commit()
    return {"deity_id": deity.id, "name": deity.name, "allow_auto_schedule": bool(deity.allow_auto_schedule)}


@router.get("/deity-approvals")
def list_held_deities(db: Session = Depends(get_db)):
    held = db.query(Deity).filter(Deity.allow_auto_schedule == 0).order_by(Deity.sort_order.asc()).all()
    return {
        "held_deities": [
            {"id": d.id, "name": d.name, "category": d.category, "allow_auto_schedule": False}
            for d in held
        ]
    }


@router.post("/approve-all")
def approve_and_schedule_all(req: ApproveBatchRequest, db: Session = Depends(get_db)):
    ids = req.generation_ids
    if not ids:
        rows = (
            db.query(Generation)
            .filter(Generation.approval_status == "pending_review")
            .order_by(Generation.id.asc())
            .all()
        )
        ids = [r.id for r in rows]

    try:
        posts = approve_and_schedule_generations(db, generation_ids=ids, page_id=req.page_id)
    except ValueError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err

    return {
        "scheduled_count": len(posts),
        "posts": [_serialize_post(p) for p in posts],
    }


def _infer_source_badge(filename: str, source: str) -> str:
    low = (filename or "").lower()
    if "_gimg_" in low:
        return "Google Images"
    if "_bimg_" in low:
        return "Bing Images"
    if "_pximg_" in low:
        return "Pixabay Images"
    if "_pxpho_" in low:
        return "Pixabay Photos"
    if "_unspl_" in low:
        return "Unsplash"
    if "_wm_" in low:
        return "Wikimedia"
    if source == "curated_library":
        return "Curated Temple Art"
    return "Server Temp Cache"


def _resolve_reference_file(rel_path: str, source: str = "devotional_images") -> Path:
    from app.config import LIBRARY_DIR, settings

    root = (LIBRARY_DIR if source == "curated_library" else Path(settings.devotional_ref_dir)).resolve()
    candidate = (root / rel_path.replace("\\", "/")).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as err:
        raise HTTPException(status_code=400, detail="Invalid reference image path") from err
    if not candidate.exists() or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Reference image not found")
    return candidate


@router.get("/references")
def list_reference_library(deity_id: str | None = None, db: Session = Depends(get_db)):
    from app.config import LIBRARY_DIR, settings
    from app.services.free_sources_downloader import FREE_SOURCE_CATALOG
    from app.services.reference_library import scan_unused_references

    ref_root = Path(settings.devotional_ref_dir).resolve()
    lib_root = LIBRARY_DIR.resolve()
    # Strictly exclude ALL images already posted on Facebook from the scheduler candidate list
    refs, excluded_posted = scan_unused_references(db, deity_id=deity_id, exclude_active_queue=False)
    posted_history_count = db.query(PostedImageHistory).count()
    by_deity: dict[str, int] = {}
    items = []
    for r in refs:
        by_deity[r.deity_id] = by_deity.get(r.deity_id, 0) + 1
        base = lib_root if r.source == "curated_library" else ref_root
        try:
            rel_path = r.path.resolve().relative_to(base).as_posix()
        except Exception:
            rel_path = r.filename
        items.append(
            {
                "filename": r.filename,
                "rel_path": rel_path,
                "source": r.source,
                "source_badge": _infer_source_badge(r.filename, r.source),
                "preview_url": f"/api/batch/references/image?source={quote(r.source)}&path={quote(rel_path)}",
                "deity_id": r.deity_id,
                "width": r.width,
                "height": r.height,
                "quality_score": r.quality_score,
                "palette": r.palette,
                "can_delete": r.source != "curated_library",
            }
        )
    return {
        "reference_dir": settings.devotional_ref_dir,
        "total": len(refs),
        "excluded_posted_count": excluded_posted,
        "posted_history_count": posted_history_count,
        "by_deity": by_deity,
        "sources_catalog": list(FREE_SOURCE_CATALOG.values()),
        "items": items[:250],
    }


@router.get("/posted-history")
def get_posted_image_history(limit: int = 100, db: Session = Depends(get_db)):
    rows = (
        db.query(PostedImageHistory)
        .order_by(PostedImageHistory.posted_at.desc(), PostedImageHistory.id.desc())
        .limit(max(1, min(500, limit)))
        .all()
    )
    return {
        "total": db.query(PostedImageHistory).count(),
        "items": [
            {
                "id": r.id,
                "post_id": r.post_id,
                "generation_id": r.generation_id,
                "deity_id": r.deity_id,
                "image_path": r.image_path,
                "source_ref_path": r.source_ref_path,
                "fb_post_id": r.fb_post_id,
                "posted_at": r.posted_at.isoformat() if r.posted_at else "",
            }
            for r in rows
        ],
    }


@router.get("/references/image")
def serve_reference_image(
    path: str = Query(...),
    source: str = Query(default="devotional_images"),
):
    resolved = _resolve_reference_file(path, source=source)
    return FileResponse(resolved)


@router.post("/references/refine")
def refine_reference_file_inplace(req: ReferenceRefineRequest):
    import io
    from PIL import Image as PilImage
    from app.services.image_post import (
        compute_sharpness_score,
        refine_reference_image,
        smart_fit_facebook_canvas,
    )
    from app.services.prompt_builder import parse_size

    resolved = _resolve_reference_file(req.rel_path, source="devotional_images")
    target_w, target_h = parse_size(req.target_format)
    with PilImage.open(resolved) as im:
        rgb = im.convert("RGB")
        fitted = smart_fit_facebook_canvas(rgb, target_w, target_h).convert("RGB")
        buf = io.BytesIO()
        fitted.save(buf, format="JPEG", quality=95)
    refined_bytes = refine_reference_image(buf.getvalue(), style="Traditional Tanjore")
    with PilImage.open(io.BytesIO(refined_bytes)) as ref_im:
        sharp = compute_sharpness_score(ref_im)
    resolved.write_bytes(refined_bytes)
    return {
        "refined": True,
        "rel_path": req.rel_path,
        "width": target_w,
        "height": target_h,
        "sharpness_score": sharp,
    }


@router.delete("/references/item")
def delete_reference_file(path: str = Query(...)):
    resolved = _resolve_reference_file(path, source="devotional_images")
    resolved.unlink(missing_ok=True)
    return {"deleted": True, "rel_path": path}


@router.post("/references/approve-item")
async def approve_reference_item_to_queue(req: ApproveReferenceRequest, db: Session = Depends(get_db)):
    """
    Stage 2 -> Stage 3 direct Verification & Approval action:
    Validates a downloaded Stage 2 image (zero watermark/text, zero human portrait,
    strict deduplication, Facebook compliance), creates its devotional post + hashtags,
    and moves the approved image into the Stage 3 Facebook posting queue.
    """
    from app.services.caption import generate_caption_and_hashtags
    from app.services.compliance import validate_facebook_compliance
    from app.services.dedupe import (
        check_content_uniqueness,
        compute_sha256,
        is_image_already_posted,
        record_in_ledger,
        validate_image_quality,
    )
    from app.services.deity_visual_guard import detect_non_deity_human_portrait
    from app.services.image_post import postprocess_image, refine_reference_image
    from app.services.watermark_guard import detect_image_text_or_watermark

    deity = db.get(Deity, req.deity_id)
    if not deity:
        raise HTTPException(status_code=404, detail=f"Deity '{req.deity_id}' not found")

    resolved = _resolve_reference_file(req.rel_path, source=req.source)
    raw_bytes = resolved.read_bytes()
    src_sha = compute_sha256(raw_bytes)

    wm_ok, wm_reason, _ = detect_image_text_or_watermark(resolved)
    if not wm_ok:
        raise HTTPException(status_code=422, detail=f"Blocked by Zero-Text/Watermark guard: {wm_reason}")

    vis_ok, vis_reason, _ = detect_non_deity_human_portrait(resolved, deity_id=deity.id)
    if not vis_ok:
        raise HTTPException(status_code=422, detail=f"Blocked by Authentic Deity Visual Guard: {vis_reason}")

    refined_bytes = refine_reference_image(raw_bytes, style=req.style)
    out_path = postprocess_image(
        raw_bytes=refined_bytes,
        deity=deity,
        size_str=req.size,
        add_frame=False,
        add_mantra_overlay=False,
    )
    quality = validate_image_quality(out_path)
    if not quality.passed:
        out_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="Image quality validation failed: " + "; ".join(quality.issues))

    already_posted, dup_reason = is_image_already_posted(
        db,
        sha256=quality.sha256,
        dhash=quality.dhash,
        ahash=quality.ahash,
        mirror_dhash=quality.mirror_dhash,
        center_dhash=quality.center_dhash,
        source_ref_sha256=src_sha,
        source_ref_path=req.rel_path,
    )
    if already_posted:
        out_path.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail=f"Duplicate image blocked: {dup_reason}")

    caption, tags = await generate_caption_and_hashtags(
        deity=deity,
        occasion=None,
        language=req.language,
        mode="template",
        include_ai_disclosure=False,
        hashtag_count=13,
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
        source_ref_sha256=src_sha,
        source_ref_path=req.rel_path,
    )
    comp = validate_facebook_compliance(
        caption=caption,
        hashtags=tags,
        image_width=quality.width,
        image_height=quality.height,
        deity_name=deity.name,
        provider="external_ref",
        allow_auto_schedule=True,
    )
    gen = Generation(
        deity_id=deity.id,
        style=req.style,
        size=req.size,
        language=req.language,
        prompt=f"Verified authentic search image for {deity.name}",
        seed=0,
        provider="external_ref",
        image_path=out_path.name,
        caption=caption,
        hashtags=json.dumps(tags, ensure_ascii=False),
        status="draft",
        approval_status="pending_review",
        uniqueness_score=dedupe.uniqueness_score,
        compliance_score=comp.score,
        compliance_notes=f"Stage 2 Approved • Unique ({dedupe.uniqueness_score}%) • FB Policy Compliant ({comp.score}/100)",
    )
    db.add(gen)
    db.commit()
    db.refresh(gen)

    record_in_ledger(
        db,
        generation_id=gen.id,
        deity_id=deity.id,
        quality=quality,
        caption=caption,
        hashtags=tags,
        status="queued",
        source_ref_sha256=src_sha,
        source_ref_path=req.rel_path,
    )

    try:
        posts = approve_and_schedule_generations(db, generation_ids=[gen.id], page_id=req.page_id)
    except ValueError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    if not posts:
        raise HTTPException(
            status_code=422,
            detail=gen.compliance_notes or "Image failed final 10-point auto-approval validation.",
        )
    return _serialize_post(posts[0])


@router.post("/references/download")
async def trigger_reference_download(req: ReferenceDownloadRequest):
    from app.services.free_sources_downloader import start_background_download

    return start_background_download(
        sources=req.sources,
        use_live_browser=req.use_live_browser,
        show_browser=req.show_browser,
        target_format=req.target_format,
        images_per_deity=req.images_per_deity,
        only_missing=req.only_missing,
        deity_ids=req.deity_ids,
        google_query=req.google_query,
        bing_query=req.bing_query,
    )


@router.post("/references/prefetch-latest")
async def trigger_smart_prefetch(req: PrefetchLatestRequest):
    """Non-blocking background Playwright search across Google Images ('Hindu Deities') and Bing Images ('Hindu Deities 4K')."""
    from app.services.free_sources_downloader import start_smart_prefetch_latest

    return start_smart_prefetch_latest(
        target_format=req.target_format,
        images_per_deity=req.images_per_deity,
        show_browser=req.show_browser,
        google_query=req.google_query,
        bing_query=req.bing_query,
    )


@router.get("/references/download/status")
def reference_download_status():
    from app.services.free_sources_downloader import get_download_job_status

    return get_download_job_status()


@router.post("/references/download/cancel")
def reference_download_cancel():
    from app.services.free_sources_downloader import cancel_download_job

    return cancel_download_job()


@router.get("/status")
def get_automation_status(db: Session = Depends(get_db)):
    next_slots = compute_next_ist_slots(db, count=9)
    ledger_total = db.query(ContentLedger).count()
    posted_total = db.query(Post).filter(Post.status == "posted").count()
    posted_history_total = db.query(PostedImageHistory).count()
    scheduled_total = db.query(Post).filter(Post.status == "scheduled").count()
    pending_review = db.query(Generation).filter(Generation.approval_status == "pending_review").count()

    return {
        "auto_mode": get_auto_mode_config(db),
        "ist_windows": [
            {"key": s[0], "label": s[1]} for s in IST_TIME_SLOTS
        ],
        "next_open_slots": [
            {
                "scheduled_at_utc": dt.isoformat(),
                "scheduled_at_ist": dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST"),
                "slot_label": lbl,
            }
            for dt, lbl in next_slots
        ],
        "stats": {
            "ledger_tracked_posts": ledger_total,
            "posted_total": posted_total,
            "posted_history_total": posted_history_total,
            "scheduled_total": scheduled_total,
            "pending_review": pending_review,
        },
    }


@router.put("/auto-mode")
def update_auto_mode(req: AutoModeUpdateRequest, db: Session = Depends(get_db)):
    cfg = save_auto_mode_config(db, req.model_dump())
    return {"auto_mode": cfg}


@router.get("/scheduler/live")
def scheduler_live_status():
    from app.services.scheduler import get_scheduler_live_state

    return get_scheduler_live_state()


@router.post("/scheduler/run-now")
async def scheduler_run_now(req: SchedulerRunRequest):
    from app.services.scheduler import trigger_manual_schedule_run

    return trigger_manual_schedule_run(mode=req.mode, post_id=req.post_id)


@router.post("/scheduler/auto-cycle/start")
async def scheduler_start_auto_cycle(req: AutoCycleStartRequest):
    from app.services.scheduler import start_auto_cycle

    return start_auto_cycle(
        pacing_minutes=req.pacing_minutes,
        daily_post_cap=req.daily_post_cap,
        batch_size=req.batch_size,
        language=req.language,
        size=req.size,
        page_id=req.page_id,
        auto_regenerate=req.auto_regenerate,
        respect_ist_window=req.respect_ist_window,
        auto_shutdown_at_window_end=req.auto_shutdown_at_window_end,
        window_start_ist=req.window_start_ist,
        window_end_ist=req.window_end_ist,
        override_date_ist=req.override_date_ist,
        override_start_ist=req.override_start_ist,
        override_end_ist=req.override_end_ist,
        initial_posted_in_cycle=req.initial_posted_in_cycle,
    )


@router.post("/scheduler/auto-cycle/stop")
async def scheduler_stop_auto_cycle():
    from app.services.scheduler import stop_auto_cycle

    return stop_auto_cycle()


@router.post("/scheduler/auto-cycle/update")
async def scheduler_update_auto_cycle(req: AutoCycleUpdateRequest):
    from app.services.scheduler import update_auto_cycle_settings

    return update_auto_cycle_settings(
        daily_post_cap=req.daily_post_cap,
        pacing_minutes=req.pacing_minutes,
        auto_regenerate=req.auto_regenerate,
        respect_ist_window=req.respect_ist_window,
        auto_shutdown_at_window_end=req.auto_shutdown_at_window_end,
        window_start_ist=req.window_start_ist,
        window_end_ist=req.window_end_ist,
        override_date_ist=req.override_date_ist,
        override_start_ist=req.override_start_ist,
        override_end_ist=req.override_end_ist,
    )


@router.post("/scheduler/reschedule-window")
def scheduler_reschedule_to_window(db: Session = Depends(get_db)):
    updated = reschedule_pending_posts_to_ist_window(db)
    return {"rescheduled_count": updated}
