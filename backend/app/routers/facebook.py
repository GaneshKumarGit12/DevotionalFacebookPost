from __future__ import annotations

import json
import os
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import GENERATED_DIR, settings
from app.db import get_db
from app.models import ContentLedger, Deity, FbPage, Generation, Occasion, Post
from app.schemas import (
    AutoPlanRequest,
    FbPageCreate,
    FbPageOut,
    PostNowRequest,
    PostOut,
    SchedulePostRequest,
)
from app.services.caption import generate_caption_and_hashtags
from app.services.crypto import decrypt_secret, encrypt_secret
from app.services.dedupe import is_image_already_posted, validate_image_quality
from app.services.facebook import delete_published_facebook_post, publish_generation_to_facebook
from app.services.facebook_browser import is_session_dir_ready, launch_edge_for_manual_login
from app.services.image_post import postprocess_image
from app.services.image_providers import CuratedFallbackProvider, CuratedLibraryProvider, generate_with_fallback
from app.services.prompt_builder import NEGATIVE_PROMPT, build_prompt, parse_size
from app.services.scheduler import WEEKDAY_SUGGESTIONS

router = APIRouter(prefix="/api/facebook", tags=["facebook"])


def _serialize_page(p: FbPage) -> FbPageOut:
    ready = bool(p.access_token_enc) if p.method == "graph_api" else is_session_dir_ready(p.session_dir)
    return FbPageOut(
        id=p.id,
        page_id=p.page_id,
        page_name=p.page_name,
        page_url=p.page_url,
        method=p.method,
        session_dir=p.session_dir,
        has_token=bool(p.access_token_enc),
        session_ready=ready,
        is_default=bool(p.is_default),
        created_at=p.created_at,
    )


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _serialize_post(post: Post) -> PostOut:
    gen = post.generation
    page = post.fb_page
    img_name = Path(gen.image_path).name if gen and gen.image_path else ""
    return PostOut(
        id=post.id,
        generation_id=post.generation_id,
        fb_page_id=post.fb_page_id,
        page_name=page.page_name if page else "Facebook Page",
        deity_id=gen.deity_id if gen else "",
        deity_name=gen.deity.name if gen and gen.deity else "",
        image_url=f"/media/generated/{img_name}" if img_name else "",
        caption=gen.caption if gen else "",
        scheduled_at=_as_utc(post.scheduled_at),
        posted_at=_as_utc(post.posted_at),
        fb_post_id=post.fb_post_id,
        proof_screenshot_url=f"/media/screenshots/{post.proof_screenshot}" if post.proof_screenshot else "",
        verified_in_feed=bool(post.verified_in_feed),
        verification_note=post.verification_note or "",
        error=post.error,
        status=post.status,
    )


@router.get("/pages", response_model=list[FbPageOut])
def list_fb_pages(db: Session = Depends(get_db)):
    rows = db.query(FbPage).order_by(FbPage.is_default.desc(), FbPage.id.asc()).all()
    return [_serialize_page(p) for p in rows]


@router.post("/pages", response_model=FbPageOut)
async def create_fb_page(req: FbPageCreate, db: Session = Depends(get_db)):
    page_id = (req.page_id or "").strip()
    if not page_id and req.page_url:
        m = re.search(r"id=(\d+)", req.page_url)
        page_id = m.group(1) if m else re.sub(r"[^a-zA-Z0-9_-]", "", req.page_name.lower()) or "fb_page"
    if not page_id:
        page_id = re.sub(r"[^a-zA-Z0-9_-]", "", req.page_name.lower()) or "fb_page"

    session_dir = (req.session_dir or "").strip()
    if req.method == "browser" and not session_dir:
        session_dir = str(settings.resolve_fb_session_dir())

    raw_token = (req.access_token or "").strip().strip('"').strip("'").replace(" ", "").replace("\n", "").replace("\r", "")
    if req.method == "graph_api":
        if not raw_token or not raw_token.startswith("EAA") or len(raw_token) < 40:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Invalid Meta Graph API Page Access Token format. "
                    "A valid Facebook Page Access Token starts with 'EAA' (generated in Meta Graph API Explorer) "
                    "and has no spaces or quotes."
                ),
            )
        # Live verify token against Meta Graph API before saving (skipped in pytest)
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            version = settings.fb_graph_version or "v21.0"
            try:
                async with httpx.AsyncClient(timeout=12.0) as client:
                    vr = await client.get(
                        f"https://graph.facebook.com/{version}/{page_id}",
                        params={"fields": "id,name", "access_token": raw_token},
                    )
                    if vr.status_code >= 400:
                        detail = vr.text[:260]
                        raise HTTPException(
                            status_code=400,
                            detail=f"Meta Graph API rejected this Page ID or Access Token ({vr.status_code}): {detail}",
                        )
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Could not verify token with Meta Graph API: {exc}",
                ) from exc

    if req.is_default:
        db.query(FbPage).update({FbPage.is_default: 0})

    page = FbPage(
        page_id=page_id,
        page_name=req.page_name.strip(),
        page_url=req.page_url.strip(),
        method=req.method,
        session_dir=session_dir,
        access_token_enc=encrypt_secret(raw_token) if raw_token else "",
        is_default=1 if req.is_default or db.query(FbPage).count() == 0 else 0,
    )
    db.add(page)
    db.commit()
    db.refresh(page)

    # Keep active Auto-Cycle pointing at the newly saved default page
    if page.is_default:
        try:
            from app.services.scheduler import sync_auto_cycle_default_page

            sync_auto_cycle_default_page(page.id)
        except Exception:
            pass

    return _serialize_page(page)


@router.post("/pages/{fb_page_db_id}/verify")
async def verify_fb_page_token(fb_page_db_id: int, db: Session = Depends(get_db)):
    page = db.get(FbPage, fb_page_db_id)
    if not page:
        raise HTTPException(status_code=404, detail="Facebook page not found")
    if page.method != "graph_api":
        return {"ok": is_session_dir_ready(page.session_dir), "method": "browser", "page_name": page.page_name}
    token = decrypt_secret(page.access_token_enc)
    if not token:
        return {
            "ok": False,
            "error": "Stored token could not be decrypted (check FERNET_KEY in Render Environment Variables).",
        }
    version = settings.fb_graph_version or "v21.0"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            r = await client.get(
                f"https://graph.facebook.com/{version}/{page.page_id}",
                params={"fields": "id,name", "access_token": token},
            )
            if r.status_code >= 400:
                return {"ok": False, "status_code": r.status_code, "error": r.text[:300]}
            body = r.json()
            return {"ok": True, "page_id": body.get("id"), "page_name": body.get("name")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@router.delete("/pages/{page_id}")
def delete_fb_page(page_id: int, db: Session = Depends(get_db)):
    page = db.get(FbPage, page_id)
    if not page:
        raise HTTPException(status_code=404, detail="Facebook page not found")
    db.delete(page)
    db.commit()
    return {"deleted": True}


@router.post("/open-session")
def open_edge_session(session_dir: str | None = None, page_url: str | None = None):
    return launch_edge_for_manual_login(
        session_dir=session_dir,
        url=page_url or settings.fb_default_page_url or "https://www.facebook.com/",
    )


def _assert_generation_not_already_posted(db: Session, gen: Generation) -> None:
    led = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
    sha = led.image_sha256 if led else ""
    dh = led.image_dhash if led else ""
    ah = led.image_ahash if led else ""
    src_sha = led.source_ref_sha256 if led else ""
    src_path = led.source_ref_path if led else ""
    if (not sha or not dh) and gen.image_path:
        fp = GENERATED_DIR / Path(gen.image_path).name
        if fp.exists():
            q = validate_image_quality(fp)
            sha, dh, ah = q.sha256, q.dhash, q.ahash
    already_posted, reason = is_image_already_posted(
        db,
        sha256=sha,
        dhash=dh,
        ahash=ah,
        source_ref_sha256=src_sha,
        source_ref_path=src_path,
        generation_id=gen.id,
    )
    if already_posted:
        raise HTTPException(
            status_code=409,
            detail=f"This image was already posted on Facebook and cannot be reused: {reason}",
        )


@router.post("/post", response_model=PostOut)
async def post_now(req: PostNowRequest, db: Session = Depends(get_db)):
    gen = db.get(Generation, req.generation_id)
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    fb_page = db.get(FbPage, req.page_id)
    if not fb_page:
        raise HTTPException(status_code=404, detail="Facebook page not found")

    _assert_generation_not_already_posted(db, gen)

    if req.caption is not None:
        gen.caption = req.caption
    if req.hashtags is not None:
        gen.hashtags = json.dumps(req.hashtags, ensure_ascii=False)
    db.commit()

    try:
        post_rec = await publish_generation_to_facebook(db, gen, fb_page)
        return _serialize_post(post_rec)
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/schedule", response_model=PostOut)
def schedule_post(req: SchedulePostRequest, db: Session = Depends(get_db)):
    gen = db.get(Generation, req.generation_id)
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    fb_page = db.get(FbPage, req.page_id)
    if not fb_page:
        raise HTTPException(status_code=404, detail="Facebook page not found")

    _assert_generation_not_already_posted(db, gen)

    if req.caption is not None:
        gen.caption = req.caption
    if req.hashtags is not None:
        gen.hashtags = json.dumps(req.hashtags, ensure_ascii=False)

    sched_dt = req.scheduled_at
    if sched_dt.tzinfo is None:
        sched_dt = sched_dt.replace(tzinfo=timezone.utc)

    post = Post(
        generation_id=gen.id,
        fb_page_id=fb_page.id,
        scheduled_at=sched_dt,
        status="scheduled",
    )
    gen.status = "scheduled"
    led = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
    if led and led.status != "posted":
        led.status = "approved"
    db.add(post)
    db.commit()
    db.refresh(post)
    return _serialize_post(post)


@router.get("/schedule", response_model=list[PostOut])
def list_scheduled_posts(db: Session = Depends(get_db)):
    rows = (
        db.query(Post)
        .order_by(Post.scheduled_at.asc(), Post.id.desc())
        .all()
    )
    return [_serialize_post(p) for p in rows]


@router.delete("/schedule/{post_id}")
def cancel_scheduled_post(post_id: int, db: Session = Depends(get_db)):
    post = db.get(Post, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Scheduled post not found")
    post.status = "cancelled"
    if post.generation and post.generation.status == "scheduled":
        post.generation.status = "draft"
    led = db.query(ContentLedger).filter(ContentLedger.generation_id == post.generation_id).first()
    if led and led.status != "posted":
        led.status = "cancelled"
    db.commit()
    return {"cancelled": True}


@router.delete("/posts/{post_id}")
async def delete_facebook_post(post_id: int, db: Session = Depends(get_db)):
    """Deletes an incorrect published post from Facebook via Graph API and permanently blacklists its image."""
    post = db.get(Post, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    try:
        return await delete_published_facebook_post(db, post_record=post)
    except Exception as err:
        raise HTTPException(status_code=502, detail=str(err)) from err


@router.post("/auto-plan", response_model=list[PostOut])
async def auto_plan_week(req: AutoPlanRequest, db: Session = Depends(get_db)):
    fb_page = db.get(FbPage, req.page_id)
    if not fb_page:
        raise HTTPException(status_code=404, detail="Facebook page not found")

    created_posts: list[PostOut] = []
    now_local = datetime.now().astimezone()
    fallback_provider = [CuratedLibraryProvider(), CuratedFallbackProvider()]

    for offset in range(1, req.days + 1):
        target_day = now_local + timedelta(days=offset)
        sched_local = target_day.replace(
            hour=req.post_hour,
            minute=req.post_minute,
            second=0,
            microsecond=0,
        )
        deity_id, occ_id = WEEKDAY_SUGGESTIONS[sched_local.weekday()]
        deity = db.get(Deity, deity_id)
        occasion = db.get(Occasion, occ_id)
        if not deity:
            continue

        prompt = build_prompt(deity, req.style)
        seed = random.randint(1, 999_999_999)
        w, h = parse_size(req.size)
        provider_name, raw = await generate_with_fallback(
            fallback_provider,
            prompt=prompt,
            negative=NEGATIVE_PROMPT,
            width=w,
            height=h,
            seed=seed,
            db=db,
            allow_used_reference=False,
            deity_id=deity.id,
            deity_name=deity.name,
            mantra=deity.mantra,
            style=req.style,
            occasion_name=occasion.name if occasion else "Daily Blessings",
        )
        out_path = postprocess_image(raw, deity, size_str=req.size, add_frame=True)
        caption, tags = await generate_caption_and_hashtags(
            deity=deity,
            occasion=occasion,
            language=req.language,
            mode="template",
            hashtag_count=6,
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
            hashtags=json.dumps(tags, ensure_ascii=False),
            status="scheduled",
        )
        db.add(gen)
        db.flush()

        post = Post(
            generation_id=gen.id,
            fb_page_id=fb_page.id,
            scheduled_at=sched_local.astimezone(timezone.utc),
            status="scheduled",
        )
        db.add(post)
        db.commit()
        db.refresh(post)
        created_posts.append(_serialize_post(post))

    return created_posts
