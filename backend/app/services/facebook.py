from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
import httpx
from sqlalchemy.orm import Session

from app.config import GENERATED_DIR, settings
from app.models import ContentLedger, FbPage, Generation, Post
from app.services.crypto import decrypt_secret
from app.services.dedupe import (
    is_image_already_posted,
    record_in_ledger,
    record_posted_image,
    validate_image_quality,
)
from app.services.facebook_browser import publish_via_edge_browser


def build_full_caption(caption: str, hashtags_raw: str | list[str]) -> str:
    tags: list[str]
    if isinstance(hashtags_raw, list):
        tags = hashtags_raw
    else:
        try:
            tags = json.loads(hashtags_raw or "[]")
        except Exception:
            tags = []
    tag_line = " ".join(t for t in tags if t)
    base = (caption or "").strip()
    if tag_line and tag_line not in base:
        return f"{base}\n\n{tag_line}" if base else tag_line
    return base


async def publish_via_graph_api(
    *,
    page_id: str,
    access_token: str,
    caption: str,
    image_path: Path,
) -> dict[str, str]:
    if not access_token:
        raise RuntimeError("Facebook Page Access Token is missing for Graph API mode.")
    if not image_path.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")

    version = settings.fb_graph_version or "v21.0"
    url = f"https://graph.facebook.com/{version}/{page_id}/photos"
    async with httpx.AsyncClient(timeout=60.0) as client:
        with open(image_path, "rb") as fp:
            files = {"source": (image_path.name, fp, "image/jpeg")}
            data = {
                "caption": caption,
                "access_token": access_token,
                "published": "true",
            }
            resp = await client.post(url, data=data, files=files)
            if resp.status_code >= 400:
                detail = resp.text[:300]
                raise RuntimeError(f"Facebook Graph API error ({resp.status_code}): {detail}")
            body = resp.json()
            return {
                "fb_post_id": str(body.get("post_id") or body.get("id") or ""),
                "proof_screenshot": "",
            }


async def publish_generation_to_facebook(
    db: Session,
    generation: Generation,
    fb_page: FbPage,
    post_record: Post | None = None,
    on_step: Callable[[str, str, str], None] | None = None,
) -> Post:
    if post_record is None:
        post_record = Post(
            generation_id=generation.id,
            fb_page_id=fb_page.id,
            status="pending",
        )
        db.add(post_record)
        db.commit()
        db.refresh(post_record)

    image_path = GENERATED_DIR / Path(generation.image_path).name
    full_caption = build_full_caption(generation.caption, generation.hashtags)

    # STRICT PRE-PUBLISH DEDUPLICATION GUARD: never post an image already posted to Facebook!
    ledger_row = db.query(ContentLedger).filter(ContentLedger.generation_id == generation.id).first()
    pre_quality = validate_image_quality(image_path) if image_path.exists() else None
    if pre_quality is not None and not pre_quality.passed:
        raise ValueError("Image failed quality/single-image validation before Facebook upload: " + "; ".join(pre_quality.issues))
    if image_path.exists():
        from app.services.watermark_guard import detect_image_text_or_watermark

        wm_ok, wm_reason, _ = detect_image_text_or_watermark(image_path)
        if not wm_ok:
            if post_record is not None:
                post_record.status = "cancelled"
                post_record.error = f"Blocked watermarked/text Facebook post: {wm_reason}"
                generation.approval_status = "rejected"
                db.commit()
            raise ValueError(f"Watermarked or text-containing image blocked from posting to Facebook: {wm_reason}")
    already_posted, dup_reason = is_image_already_posted(
        db,
        sha256=pre_quality.sha256 if pre_quality else (ledger_row.image_sha256 if ledger_row else ""),
        dhash=pre_quality.dhash if pre_quality else (ledger_row.image_dhash if ledger_row else ""),
        ahash=pre_quality.ahash if pre_quality else (ledger_row.image_ahash if ledger_row else ""),
        mirror_dhash=pre_quality.mirror_dhash if pre_quality else "",
        center_dhash=pre_quality.center_dhash if pre_quality else "",
        source_ref_sha256=ledger_row.source_ref_sha256 if ledger_row else "",
        source_ref_path=ledger_row.source_ref_path if ledger_row else "",
        generation_id=generation.id,
    )
    if already_posted:
        if post_record is not None:
            post_record.status = "cancelled"
            post_record.error = f"Blocked duplicate Facebook post: {dup_reason}"
            generation.approval_status = "rejected"
            db.commit()
        raise ValueError(f"Duplicate image blocked from posting to Facebook: {dup_reason}")

    try:
        if fb_page.method == "graph_api":
            if on_step:
                on_step("open_browser", "done", "Meta Graph API credentials loaded")
                on_step("upload_compose", "active", "Uploading devotional artwork & caption to Meta Graph API...")
            token = decrypt_secret(fb_page.access_token_enc)
            result = await publish_via_graph_api(
                page_id=fb_page.page_id,
                access_token=token,
                caption=full_caption,
                image_path=image_path,
            )
            if on_step:
                on_step("upload_compose", "done", "Media uploaded to Meta Graph API")
                on_step("submit_post", "done", f"Graph API published post {result.get('fb_post_id', '')}")
                on_step("verify_feed", "done", "Published via Meta Graph API.")
        else:
            result = await publish_via_edge_browser(
                page_url=fb_page.page_url or settings.fb_default_page_url,
                page_name=fb_page.page_name,
                caption=full_caption,
                image_path=image_path,
                session_dir=fb_page.session_dir or str(settings.resolve_fb_session_dir()),
                on_step=on_step,
            )

        post_record.fb_post_id = result.get("fb_post_id", "")
        post_record.proof_screenshot = result.get("proof_screenshot", "")
        post_record.verified_in_feed = 1 if result.get("verified_in_feed", fb_page.method == "graph_api") else 0
        post_record.verification_note = result.get(
            "verification_note",
            "Published via Meta Graph API." if fb_page.method == "graph_api" else "",
        )
        post_record.posted_at = datetime.now(timezone.utc)
        post_record.status = "posted"
        post_record.error = ""
        generation.status = "posted"
        generation.approval_status = "approved"
        db.commit()
        db.refresh(post_record)

        # Permanently track posted content in BOTH ContentLedger AND PostedImageHistory
        try:
            q = pre_quality or (validate_image_quality(image_path) if image_path.exists() else None)
            if q is not None:
                tags_list = json.loads(generation.hashtags or "[]")
                record_in_ledger(
                    db,
                    generation_id=generation.id,
                    deity_id=generation.deity_id,
                    quality=q,
                    caption=generation.caption,
                    hashtags=tags_list if isinstance(tags_list, list) else [],
                    status="posted",
                    source_ref_sha256=ledger_row.source_ref_sha256 if ledger_row else "",
                    source_ref_path=ledger_row.source_ref_path if ledger_row else "",
                )
            record_posted_image(
                db,
                post_id=post_record.id,
                generation_id=generation.id,
                deity_id=generation.deity_id,
                image_path=generation.image_path,
                sha256=q.sha256 if q else "",
                dhash=q.dhash if q else "",
                ahash=q.ahash if q else "",
                source_ref_sha256=ledger_row.source_ref_sha256 if ledger_row else "",
                source_ref_path=ledger_row.source_ref_path if ledger_row else "",
                fb_post_id=post_record.fb_post_id or "",
                posted_at=post_record.posted_at,
            )
        except Exception:
            pass

        return post_record
    except Exception as exc:
        err_msg = str(exc).strip() or f"{type(exc).__name__}: {exc!r}"
        post_record.status = "failed"
        post_record.error = err_msg
        generation.status = "failed"
        db.commit()
        db.refresh(post_record)
        raise
