from __future__ import annotations

import json
import random
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.config import LIBRARY_DIR
from app.db import get_db
from app.models import Deity, Generation, Occasion
from app.schemas import (
    GenerateCaptionRequest,
    GenerateImageRequest,
    GenerateRequest,
    GenerationOut,
)
from app.services.caption import generate_caption_and_hashtags
from app.services.hashtags import build_hashtags
from app.services.image_post import (
    extract_reference_palette,
    postprocess_image,
    refine_reference_image,
)
from app.services.image_providers import (
    CuratedLibraryProvider,
    generate_with_fallback,
)
from app.services.prompt_builder import NEGATIVE_PROMPT, build_prompt, parse_size

router = APIRouter(prefix="/api", tags=["generate"])

# Strictly real authentic image search & curated library only — AI deity generation is prohibited
PROVIDERS = [
    CuratedLibraryProvider(),
]


def serialize_generation(gen: Generation) -> GenerationOut:
    try:
        tags = json.loads(gen.hashtags or "[]")
    except Exception:
        tags = []
    img_name = Path(gen.image_path).name if gen.image_path else ""
    return GenerationOut(
        id=gen.id,
        deity_id=gen.deity_id,
        deity_name=gen.deity.name if gen.deity else gen.deity_id,
        occasion_id=gen.occasion_id,
        style=gen.style,
        size=gen.size,
        language=gen.language,
        prompt=gen.prompt,
        seed=gen.seed,
        provider=gen.provider,
        image_url=f"/media/generated/{img_name}" if img_name else "",
        caption=gen.caption,
        hashtags=tags,
        status=gen.status,
        created_at=gen.created_at,
    )


@router.post("/generate", response_model=GenerationOut)
async def generate_full_post(req: GenerateRequest, db: Session = Depends(get_db)):
    deity = db.get(Deity, req.deity_id)
    if not deity:
        raise HTTPException(status_code=404, detail=f"Deity '{req.deity_id}' not found")

    occasion = db.get(Occasion, req.occasion_id) if req.occasion_id else None

    try:
        prompt = build_prompt(deity, req.style, req.extra_prompt)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    seed = req.seed if req.seed is not None else random.randint(1, 999_999_999)
    w, h = parse_size(req.size)

    try:
        provider_name, raw_bytes = await generate_with_fallback(
            PROVIDERS,
            prompt=prompt,
            negative=NEGATIVE_PROMPT,
            width=w,
            height=h,
            seed=seed,
            db=db,
            allow_used_reference=False,
            deity_id=deity.id,
            deity_name=deity.name,
            iconography=deity.iconography,
            mantra=deity.mantra,
            style=req.style,
            occasion_name=occasion.name if occasion else "Daily Blessings",
        )
    except RuntimeError:
        # On-demand real image search via Playwright (Google Images + Bing Images) — never AI-generated
        from app.services.free_sources_downloader import (
            DEFAULT_SOURCES,
            run_free_sources_download_job,
        )

        await run_free_sources_download_job(
            sources=list(DEFAULT_SOURCES),
            use_live_browser=True,
            show_browser=False,
            target_format=req.size,
            images_per_deity=2,
            only_missing=False,
            deity_ids=[deity.id],
        )
        try:
            provider_name, raw_bytes = await generate_with_fallback(
                PROVIDERS,
                prompt=prompt,
                negative=NEGATIVE_PROMPT,
                width=w,
                height=h,
                seed=seed,
                db=db,
                allow_used_reference=False,
                deity_id=deity.id,
                deity_name=deity.name,
                iconography=deity.iconography,
                mantra=deity.mantra,
                style=req.style,
                occasion_name=occasion.name if occasion else "Daily Blessings",
            )
        except RuntimeError as err:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"No unused authentic search image available for {deity.name} right now "
                    "(AI deity image generation is disabled). Run Playwright Image Search or upload a real devotional photo."
                ),
            ) from err

    out_path = postprocess_image(
        raw_bytes=raw_bytes,
        deity=deity,
        size_str=req.size,
        add_frame=req.add_frame,
        add_mantra_overlay=req.add_mantra_overlay,
        add_watermark=req.add_watermark,
        watermark_text=req.watermark_text or "Devotional Post Studio",
        trim_bottom_badge=False,
    )

    caption, hashtags = await generate_caption_and_hashtags(
        deity=deity,
        occasion=occasion,
        language=req.language,
        mode=req.caption_mode,
        include_ai_disclosure=req.include_ai_disclosure,
        hashtag_count=req.hashtag_count,
    )

    gen = Generation(
        deity_id=deity.id,
        occasion_id=occasion.id if occasion else None,
        style=req.style,
        size=req.size,
        language=req.language,
        prompt=prompt,
        seed=seed,
        provider=provider_name,
        image_path=out_path.name,
        caption=caption,
        hashtags=json.dumps(hashtags, ensure_ascii=False),
        status="draft",
    )
    db.add(gen)
    db.commit()
    db.refresh(gen)

    # Record in 4-layer deduplication ledger so previously generated/used images are always tracked
    try:
        from app.services.dedupe import record_in_ledger, validate_image_quality

        q = validate_image_quality(out_path)
        record_in_ledger(
            db,
            generation_id=gen.id,
            deity_id=deity.id,
            quality=q,
            caption=caption,
            hashtags=hashtags,
            status="queued",
        )
    except Exception:
        pass

    return serialize_generation(gen)


@router.post("/generate/image")
async def generate_image_only(req: GenerateImageRequest, db: Session = Depends(get_db)):
    deity = db.get(Deity, req.deity_id)
    if not deity:
        raise HTTPException(status_code=404, detail=f"Deity '{req.deity_id}' not found")

    try:
        prompt = build_prompt(deity, req.style, req.extra_prompt)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    seed = req.seed if req.seed is not None else random.randint(1, 999_999_999)
    w, h = parse_size(req.size)

    try:
        provider_name, raw_bytes = await generate_with_fallback(
            PROVIDERS,
            prompt=prompt,
            negative=NEGATIVE_PROMPT,
            width=w,
            height=h,
            seed=seed,
            db=db,
            allow_used_reference=False,
            deity_id=deity.id,
            deity_name=deity.name,
            iconography=deity.iconography,
            mantra=deity.mantra,
            style=req.style,
            occasion_name="Sacred Blessings",
        )
    except RuntimeError:
        from app.services.free_sources_downloader import (
            DEFAULT_SOURCES,
            run_free_sources_download_job,
        )

        await run_free_sources_download_job(
            sources=list(DEFAULT_SOURCES),
            use_live_browser=True,
            show_browser=False,
            target_format=req.size,
            images_per_deity=2,
            only_missing=False,
            deity_ids=[deity.id],
        )
        try:
            provider_name, raw_bytes = await generate_with_fallback(
                PROVIDERS,
                prompt=prompt,
                negative=NEGATIVE_PROMPT,
                width=w,
                height=h,
                seed=seed,
                db=db,
                allow_used_reference=False,
                deity_id=deity.id,
                deity_name=deity.name,
                iconography=deity.iconography,
                mantra=deity.mantra,
                style=req.style,
                occasion_name="Sacred Blessings",
            )
        except RuntimeError as err:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"No unused authentic search image available for {deity.name} right now "
                    "(AI deity image generation is disabled). Run Playwright Image Search or upload a real devotional photo."
                ),
            ) from err

    out_path = postprocess_image(
        raw_bytes=raw_bytes,
        deity=deity,
        size_str=req.size,
        add_frame=req.add_frame,
        add_mantra_overlay=req.add_mantra_overlay,
        add_watermark=req.add_watermark,
        watermark_text=req.watermark_text or "Devotional Post Studio",
        trim_bottom_badge=False,
    )

    if req.generation_id:
        gen = db.get(Generation, req.generation_id)
        if gen:
            gen.image_path = out_path.name
            gen.seed = seed
            gen.provider = provider_name
            gen.prompt = prompt
            gen.style = req.style
            gen.size = req.size
            db.commit()

    return {
        "image_url": f"/media/generated/{out_path.name}",
        "provider": provider_name,
        "seed": seed,
        "prompt": prompt,
    }


@router.post("/generate/caption")
async def generate_caption_only(req: GenerateCaptionRequest, db: Session = Depends(get_db)):
    deity = db.get(Deity, req.deity_id)
    if not deity:
        raise HTTPException(status_code=404, detail=f"Deity '{req.deity_id}' not found")
    occasion = db.get(Occasion, req.occasion_id) if req.occasion_id else None
    caption, hashtags = await generate_caption_and_hashtags(
        deity=deity,
        occasion=occasion,
        language=req.language,
        mode=req.mode,
        include_ai_disclosure=req.include_ai_disclosure,
        hashtag_count=req.hashtag_count,
    )
    return {"caption": caption, "hashtags": hashtags}


@router.post("/generate/hashtags")
def refresh_hashtags(
    deity_id: str,
    occasion_id: str | None = None,
    count: int = 6,
    db: Session = Depends(get_db),
):
    deity = db.get(Deity, deity_id)
    if not deity:
        raise HTTPException(status_code=404, detail="Deity not found")
    occasion = db.get(Occasion, occasion_id) if occasion_id else None
    return {"hashtags": build_hashtags(deity, occasion, count=count, shuffle=True)}


@router.post("/generate/upload")
async def upload_custom_image(
    file: UploadFile = File(...),
    deity_id: str = Form(...),
    occasion_id: str | None = Form(default=None),
    language: str = Form(default="Telugu"),
    size: str = Form(default="1080x1080"),
    add_frame: bool = Form(default=False),
    add_mantra_overlay: bool = Form(default=False),
    add_watermark: bool = Form(default=False),
    watermark_text: str = Form(default="Devotional Post Studio"),
    db: Session = Depends(get_db),
):
    deity = db.get(Deity, deity_id)
    if not deity:
        raise HTTPException(status_code=404, detail=f"Deity '{deity_id}' not found")
    occasion = db.get(Occasion, occasion_id) if occasion_id else None

    raw_bytes = await file.read()
    if not raw_bytes or len(raw_bytes) < 512:
        raise HTTPException(status_code=400, detail="Please upload a valid image file.")

    out_path = postprocess_image(
        raw_bytes=raw_bytes,
        deity=deity,
        size_str=size,
        add_frame=add_frame,
        add_mantra_overlay=add_mantra_overlay,
        add_watermark=add_watermark,
        watermark_text=watermark_text,
    )
    caption, hashtags = await generate_caption_and_hashtags(
        deity=deity,
        occasion=occasion,
        language=language,
        mode="template",
        hashtag_count=6,
    )
    gen = Generation(
        deity_id=deity.id,
        occasion_id=occasion.id if occasion else None,
        style="Custom Upload",
        size=size,
        language=language,
        prompt="Custom uploaded devotional photo",
        seed=0,
        provider="custom_upload",
        image_path=out_path.name,
        caption=caption,
        hashtags=json.dumps(hashtags, ensure_ascii=False),
        status="draft",
    )
    db.add(gen)
    db.commit()
    db.refresh(gen)

    # Record in 4-layer deduplication ledger so previously generated/used images are always tracked
    try:
        from app.services.dedupe import record_in_ledger, validate_image_quality

        q = validate_image_quality(out_path)
        record_in_ledger(
            db,
            generation_id=gen.id,
            deity_id=deity.id,
            quality=q,
            caption=caption,
            hashtags=hashtags,
            status="queued",
        )
    except Exception:
        pass

    return serialize_generation(gen)


@router.post("/generate/with-reference", response_model=GenerationOut)
async def generate_with_reference(
    reference_image: UploadFile = File(...),
    deity_id: str = Form(...),
    occasion_id: str | None = Form(default=None),
    style: str = Form(default="Traditional Tanjore"),
    size: str = Form(default="1080x1080"),
    language: str = Form(default="Telugu"),
    caption_mode: str = Form(default="template"),
    reference_mode: str = Form(default="refine"),  # refine (fast <0.5s) | ai_guided
    extra_prompt: str = Form(default=""),
    add_frame: bool = Form(default=False),
    add_mantra_overlay: bool = Form(default=False),
    add_watermark: bool = Form(default=False),
    watermark_text: str = Form(default="Devotional Post Studio"),
    include_ai_disclosure: bool = Form(default=False),
    save_to_library: bool = Form(default=False),
    hashtag_count: int = Form(default=6),
    db: Session = Depends(get_db),
):
    deity = db.get(Deity, deity_id)
    if not deity:
        raise HTTPException(status_code=404, detail=f"Deity '{deity_id}' not found")
    occasion = db.get(Occasion, occasion_id) if occasion_id else None

    raw_ref = await reference_image.read()
    if not raw_ref or len(raw_ref) < 256:
        raise HTTPException(status_code=400, detail="Please paste or select a valid reference image.")

    if save_to_library:
        lib_dir = LIBRARY_DIR / deity.id
        lib_dir.mkdir(parents=True, exist_ok=True)
        (lib_dir / f"ref_{random.randint(1000, 9999)}.jpg").write_bytes(refine_reference_image(raw_ref, style=style))

    seed = random.randint(1, 999_999_999)
    w, h = parse_size(size)
    palette_hint = extract_reference_palette(raw_ref)

    try:
        base_prompt = build_prompt(deity, style, extra_prompt)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    prompt = f"{base_prompt} Guided by reference palette: {palette_hint}."

    # AI deity image generation is strictly disabled — always refine the authentic user reference image directly
    raw_out = refine_reference_image(raw_ref, style=style)
    provider_name = "reference_refined"
    trim_badge = False

    out_path = postprocess_image(
        raw_bytes=raw_out,
        deity=deity,
        size_str=size,
        add_frame=add_frame,
        add_mantra_overlay=add_mantra_overlay,
        add_watermark=add_watermark,
        watermark_text=watermark_text or "Devotional Post Studio",
        trim_bottom_badge=trim_badge,
    )

    caption, hashtags = await generate_caption_and_hashtags(
        deity=deity,
        occasion=occasion,
        language=language,
        mode=caption_mode if caption_mode in ("template", "llm") else "template",
        include_ai_disclosure=include_ai_disclosure,
        hashtag_count=max(3, min(15, hashtag_count)),
    )

    gen = Generation(
        deity_id=deity.id,
        occasion_id=occasion.id if occasion else None,
        style=style,
        size=size,
        language=language,
        prompt=prompt,
        seed=seed,
        provider=provider_name,
        image_path=out_path.name,
        caption=caption,
        hashtags=json.dumps(hashtags, ensure_ascii=False),
        status="draft",
    )
    db.add(gen)
    db.commit()
    db.refresh(gen)

    # Record in 4-layer deduplication ledger so previously generated/used images are always tracked
    try:
        from app.services.dedupe import record_in_ledger, validate_image_quality

        q = validate_image_quality(out_path)
        record_in_ledger(
            db,
            generation_id=gen.id,
            deity_id=deity.id,
            quality=q,
            caption=caption,
            hashtags=hashtags,
            status="queued",
        )
    except Exception:
        pass

    return serialize_generation(gen)


@router.get("/providers/health")
async def providers_health():
    import asyncio

    async def _check(p):
        try:
            ok, detail = await asyncio.wait_for(p.is_available(), timeout=3.0)
        except Exception:
            ok, detail = False, "Check timed out"
        return {"name": p.name, "available": ok, "detail": detail}

    results = await asyncio.gather(*(_check(p) for p in PROVIDERS))
    return {"providers": list(results)}
