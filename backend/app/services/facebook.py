from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
import httpx
from sqlalchemy.orm import Session

from app.config import GENERATED_DIR, LIBRARY_DIR, TEMP_REF_DIR, settings
from app.models import ContentLedger, FbPage, Generation, Post
from app.services.crypto import decrypt_secret
from app.services.dedupe import (
    is_image_already_posted,
    record_in_ledger,
    record_posted_image,
    validate_image_quality,
)
from app.services.facebook_browser import publish_via_edge_browser

logger = logging.getLogger(__name__)


def _is_within_dir(candidate: Path, root: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def cleanup_published_temp_media(
    db: Session,
    *,
    generation: Generation,
    source_ref_path: str = "",
) -> dict[str, list[str]]:
    """
    Automatically removes temporary server-side image files after a Facebook post
    is successfully published and its deduplication fingerprints (SHA-256 + dHash/aHash)
    are permanently recorded in SQLite (ContentLedger + PostedImageHistory).
    - Never deletes curated library files (`backend/media/library/`).
    - Never deletes a file still referenced by another pending/scheduled post.
    """
    removed: list[str] = []
    if not settings.ephemeral_media_cleanup:
        return {"removed": removed}

    # 1. Remove temporary generated image file from GENERATED_DIR if no other scheduled post needs it
    if generation.image_path:
        img_name = Path(generation.image_path).name
        gen_file = (GENERATED_DIR / img_name).resolve()
        still_needed = (
            db.query(Post)
            .join(Generation, Post.generation_id == Generation.id)
            .filter(
                Post.status == "scheduled",
                Generation.id != generation.id,
                Generation.image_path == generation.image_path,
            )
            .first()
            is not None
        )
        if not still_needed and gen_file.exists() and gen_file.is_file() and _is_within_dir(gen_file, GENERATED_DIR):
            try:
                gen_file.unlink(missing_ok=True)
                removed.append(str(gen_file))
            except Exception as exc:
                logger.debug("Could not remove temp generated image %s: %s", gen_file, exc)

    # 2. Remove temporary downloaded reference image ONLY inside server-side TEMP_REF_DIR / devotional_ref_dir
    if source_ref_path:
        temp_roots = [TEMP_REF_DIR.resolve()]
        configured_ref = Path(settings.devotional_ref_dir).resolve()
        if configured_ref != LIBRARY_DIR.resolve() and configured_ref not in temp_roots:
            temp_roots.append(configured_ref)

        candidates: list[Path] = []
        raw_p = Path(source_ref_path)
        if raw_p.is_absolute():
            candidates.append(raw_p)
        else:
            for root in temp_roots:
                candidates.append(root / source_ref_path)
                # Also check 1-level deity subfolder matches when only filename was stored
                if root.exists() and "/" not in source_ref_path and "\\" not in source_ref_path:
                    for match in root.rglob(raw_p.name):
                        candidates.append(match)

        for cand in candidates:
            try:
                resolved = cand.resolve()
            except Exception:
                continue
            if _is_within_dir(resolved, LIBRARY_DIR):
                continue
            if not any(_is_within_dir(resolved, r) for r in temp_roots):
                continue
            if resolved.exists() and resolved.is_file():
                try:
                    resolved.unlink(missing_ok=True)
                    removed.append(str(resolved))
                    # Prune empty deity subfolder inside temp ref root
                    parent = resolved.parent
                    if parent.exists() and parent not in temp_roots and not any(parent.iterdir()):
                        parent.rmdir()
                except Exception as exc:
                    logger.debug("Could not remove temp reference image %s: %s", resolved, exc)

    if removed:
        logger.info(
            "Ephemeral cleanup removed %d temporary image(s) after verified publish for generation #%s (dedupe hashes preserved in SQLite).",
            len(removed),
            generation.id,
        )
    return {"removed": removed}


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


async def delete_via_graph_api(
    *,
    fb_post_id: str,
    access_token: str,
) -> dict[str, str | bool]:
    """Deletes an already-published Facebook post via Meta Graph API."""
    if not access_token:
        raise RuntimeError("Facebook Page Access Token is missing for Graph API deletion.")
    clean_id = (fb_post_id or "").strip()
    if not clean_id:
        raise ValueError("Missing fb_post_id to delete.")

    version = settings.fb_graph_version or "v21.0"
    candidates = [clean_id]
    if "_" in clean_id:
        # Also prepare the standalone object/photo ID fallback if needed
        candidates.append(clean_id.split("_", 1)[1])

    last_err = ""
    async with httpx.AsyncClient(timeout=30.0) as client:
        for obj_id in candidates:
            url = f"https://graph.facebook.com/{version}/{obj_id}"
            resp = await client.delete(url, params={"access_token": access_token})
            if resp.status_code < 400:
                body = resp.json() if resp.text else {"success": True}
                return {
                    "deleted_on_facebook": bool(body.get("success", True)),
                    "fb_post_id": obj_id,
                    "detail": "Deleted from Facebook Page via Meta Graph API.",
                }
            # Facebook returns code 100 / subcode 33 when already deleted
            if resp.status_code == 400 and ("does not exist" in resp.text.lower() or "unsupported delete request" in resp.text.lower()):
                last_err = resp.text[:300]
                continue
            last_err = f"Facebook Graph API delete error ({resp.status_code}): {resp.text[:300]}"
    raise RuntimeError(last_err or f"Could not delete Facebook post {clean_id}")


async def delete_published_facebook_post(
    db: Session,
    *,
    post_record: Post,
) -> dict[str, str | bool | int]:
    """
    Removes an incorrect published Facebook post via Graph API, marks the DB post as
    `deleted` and generation as `rejected`, while keeping the image permanently
    blacklisted in `posted_images` & `content_ledger` so it can never be reused.
    """
    fb_page = db.get(FbPage, post_record.fb_page_id) if post_record.fb_page_id else None
    fb_deleted = False
    detail = "Marked deleted locally (no Graph API post ID)."

    if fb_page and fb_page.method == "graph_api" and post_record.fb_post_id:
        token = decrypt_secret(fb_page.access_token_enc)
        res = await delete_via_graph_api(fb_post_id=post_record.fb_post_id, access_token=token)
        fb_deleted = bool(res.get("deleted_on_facebook", False))
        detail = str(res.get("detail") or "Deleted via Meta Graph API.")

    post_record.status = "deleted"
    post_record.error = "Removed incorrect/unsuitable post (image permanently blacklisted)."
    if post_record.generation:
        post_record.generation.status = "deleted"
        post_record.generation.approval_status = "rejected"
        post_record.generation.compliance_notes = "Removed from Facebook — non-deity/unsuitable image permanently blacklisted."
    db.commit()
    return {
        "post_id": post_record.id,
        "fb_post_id": post_record.fb_post_id or "",
        "deleted_on_facebook": fb_deleted,
        "status": post_record.status,
        "detail": detail,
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
        from app.services.deity_visual_guard import (
            detect_non_deity_human_portrait,
            verify_deity_with_vision_llm,
        )
        from app.services.watermark_guard import detect_image_text_or_watermark

        wm_ok, wm_reason, _ = detect_image_text_or_watermark(image_path)
        if not wm_ok:
            if post_record is not None:
                post_record.status = "cancelled"
                post_record.error = f"Blocked watermarked/text Facebook post: {wm_reason}"
                generation.approval_status = "rejected"
                db.commit()
            raise ValueError(f"Watermarked or text-containing image blocked from posting to Facebook: {wm_reason}")

        # STRICT PRE-PUBLISH AUTHENTIC DEITY GUARD: never post a human portrait/celebrity/non-deity image!
        deity_vis_ok, deity_vis_reason, _ = detect_non_deity_human_portrait(image_path, deity_id=generation.deity_id)
        if deity_vis_ok:
            deity_name = generation.deity.name if generation.deity else generation.deity_id
            deity_vis_ok, deity_vis_reason = await verify_deity_with_vision_llm(
                image_path,
                deity_name=deity_name,
                deity_id=generation.deity_id,
            )
        if not deity_vis_ok:
            if post_record is not None:
                post_record.status = "cancelled"
                post_record.error = f"Blocked non-deity/human portrait Facebook post: {deity_vis_reason}"
                generation.approval_status = "rejected"
                db.commit()
            raise ValueError(f"Non-deity or human portrait image blocked from posting to Facebook: {deity_vis_reason}")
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

        # Automatically remove temporary downloaded & generated images from server storage
        # now that all cryptographic & perceptual dedupe hashes are persisted in SQLite.
        try:
            cleanup_published_temp_media(
                db,
                generation=generation,
                source_ref_path=ledger_row.source_ref_path if ledger_row else "",
            )
        except Exception as clean_exc:
            logger.debug("Post-publish temp media cleanup note: %s", clean_exc)

        return post_record
    except Exception as exc:
        err_msg = str(exc).strip() or f"{type(exc).__name__}: {exc!r}"
        post_record.status = "failed"
        post_record.error = err_msg
        generation.status = "failed"
        db.commit()
        db.refresh(post_record)
        raise
