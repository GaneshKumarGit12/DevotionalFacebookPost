from __future__ import annotations

"""
Authentic Hindu Deity Visual Validator & Human-Portrait Rejection Guard
-----------------------------------------------------------------------
Prevents ordinary human photos, politicians, celebrities, actors, models,
influencers, or non-deity portraits from ever being downloaded, queued,
or published as Hindu deity posts.

Two lightweight, Render-512MB-safe defense layers:
  1. Visual Human-Portrait & Studio-Headshot Heuristic (OpenCV + NumPy, <3 MB RAM):
     - Strips smart-fit blurred side/top/bottom padding so analysis runs strictly
       on the inner photograph.
     - Detects modern studio/news human headshots characterized by smooth low-edge
       photographic skin & backdrop, prominent central natural human skin region,
       low sacred-hue diversity, and modern white/neutral collared clothing.
  2. Optional Gemini Vision API Confirmation (via pure httpx when GEMINI_API_KEY
     is configured): confirms the image genuinely depicts the target Hindu deity
     (murti/idol/traditional painting) and NOT an ordinary human person.
"""

import base64
import io
import json
import logging
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from PIL import Image

from app.config import settings

logger = logging.getLogger(__name__)


def _load_rgb(image_input: Image.Image | bytes | Path | str) -> Image.Image:
    if isinstance(image_input, Image.Image):
        return image_input.convert("RGB")
    if isinstance(image_input, (bytes, bytearray)):
        with Image.open(io.BytesIO(image_input)) as im:
            im.load()
            return im.convert("RGB")
    with Image.open(Path(image_input)) as im:
        im.load()
        return im.convert("RGB")


def _strip_smart_fit_letterbox(rgb: Image.Image) -> Image.Image:
    """
    If an image was already processed by `smart_fit_facebook_canvas`, the outer
    blurred bars have much lower edge energy than the framed center photo.
    Detect any framed inner rectangle and crop to it so visual metrics inspect
    only the actual subject photograph.
    """
    import cv2

    w, h = rgb.size
    if w < 180 or h < 180:
        return rgb

    work = rgb.copy()
    work.thumbnail((360, 450), Image.Resampling.BILINEAR)
    sw, sh = work.size
    gray = cv2.cvtColor(np.array(work), cv2.COLOR_RGB2GRAY)

    # Check if top & bottom 12% strips are heavily blurred letterbox bars
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    row_energy = np.mean(np.abs(lap), axis=1)
    med_center = float(np.median(row_energy[int(sh * 0.25) : int(sh * 0.75)]))
    if med_center > 3.0:
        thresh = med_center * 0.35
        active_rows = np.where(row_energy >= thresh)[0]
        if len(active_rows) > int(sh * 0.35):
            y1_s, y2_s = int(active_rows[0]), int(active_rows[-1])
            if y1_s > int(sh * 0.08) and (sh - y2_s) > int(sh * 0.08):
                scale_y = h / float(sh)
                crop_y1 = max(0, int((y1_s + 2) * scale_y))
                crop_y2 = min(h, int((y2_s - 2) * scale_y))
                if crop_y2 - crop_y1 > int(h * 0.35):
                    return rgb.crop((0, crop_y1, w, crop_y2))

    return rgb


def compute_portrait_visual_metrics(image_input: Image.Image | bytes | Path | str) -> dict[str, float]:
    """Computes lightweight visual metrics distinguishing human studio headshots from Hindu deity art."""
    import cv2

    rgb = _strip_smart_fit_letterbox(_load_rgb(image_input))
    rgb.thumbnail((360, 450), Image.Resampling.BILINEAR)
    arr = np.array(rgb)
    bgr = arr[:, :, ::-1]
    h, w = arr.shape[:2]

    # 1. Human skin tone mask in YCrCb (natural photographic human complexion band)
    ycrcb = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    skin_mask = (
        (ycrcb[:, :, 1] >= 135)
        & (ycrcb[:, :, 1] <= 173)
        & (ycrcb[:, :, 2] >= 80)
        & (ycrcb[:, :, 2] <= 126)
        & (ycrcb[:, :, 0] >= 70)
        & (ycrcb[:, :, 0] <= 235)
    )
    c_skin = skin_mask[int(h * 0.16) : int(h * 0.76), int(w * 0.20) : int(w * 0.80)]
    center_skin_ratio = float(np.mean(c_skin)) if c_skin.size else 0.0

    # 2. Edge density (authentic deity murtis, crowns, garlands & paintings have rich fine ornamentation;
    #    real human headshots/studio portraits have smooth skin and blurred studio backgrounds)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 60, 140)
    edge_density = float(np.mean(edges > 0))
    top_edge = float(np.mean(edges[: max(1, int(h * 0.20)), :] > 0))
    left_edge = float(np.mean(edges[:, : max(1, int(w * 0.16))] > 0))
    right_edge = float(np.mean(edges[:, min(w - 1, int(w * 0.84)) :] > 0))
    bg_edge_density = (top_edge + (left_edge + right_edge) / 2.0) / 2.0

    # Smoothness inside skin pixels (real human skin is smooth; carved/painted deity idols have high texture)
    skin_edges = edges[int(h * 0.16) : int(h * 0.76), int(w * 0.20) : int(w * 0.80)]
    skin_edge_density = float(np.mean(skin_edges[c_skin] > 0)) if np.any(c_skin) else 0.0

    # 3. Modern white/light collared shirt or formal clothing in lower 25%
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    bot_hsv = hsv[int(h * 0.74) :, int(w * 0.14) : int(w * 0.86)]
    white_shirt_ratio = float(np.mean((bot_hsv[:, :, 1] < 42) & (bot_hsv[:, :, 2] > 182))) if bot_hsv.size else 0.0

    # 4. Dark natural hair region at top-center directly above face
    top_c = hsv[int(h * 0.02) : int(h * 0.30), int(w * 0.26) : int(w * 0.74)]
    dark_hair_ratio = float(np.mean((top_c[:, :, 2] < 58) & (top_c[:, :, 1] < 135))) if top_c.size else 0.0

    # 5. Distinct hue diversity among saturated pixels (sacred deity art has multi-hue garlands/gold/tilak/robes;
    #    warm-brown/neutral studio headshots cluster into 1-2 monochrome hue buckets)
    sat_pixels = hsv[hsv[:, :, 1] > 70][:, 0]
    if len(sat_pixels) > 200:
        hist, _ = np.histogram(sat_pixels, bins=18, range=(0, 180))
        active_hues = float(np.sum(hist > len(sat_pixels) * 0.04))
    else:
        active_hues = 0.0

    return {
        "center_skin_ratio": round(center_skin_ratio, 4),
        "edge_density": round(edge_density, 4),
        "bg_edge_density": round(bg_edge_density, 4),
        "skin_edge_density": round(skin_edge_density, 4),
        "white_shirt_ratio": round(white_shirt_ratio, 4),
        "dark_hair_ratio": round(dark_hair_ratio, 4),
        "active_hues": active_hues,
    }


def detect_non_deity_human_portrait(
    image_input: Image.Image | bytes | Path | str,
    *,
    deity_id: str = "",
) -> tuple[bool, str, dict[str, float]]:
    """
    Visual check rejecting real-world human portraits, politician/celebrity headshots,
    and modern collared-shirt studio portraits masquerading as Hindu deities.

    Returns `(is_authentic_ok, reason, metrics)`:
      - `is_authentic_ok=True`  -> Passes visual deity authenticity check.
      - `is_authentic_ok=False` -> Rejected as likely human portrait / non-deity photo.
    """
    try:
        m = compute_portrait_visual_metrics(image_input)
    except Exception as exc:
        logger.debug("Visual portrait guard skipped unreadable image: %s", exc)
        return True, "visual_check_skipped", {}

    c_skin = m["center_skin_ratio"]
    edge = m["edge_density"]
    bg_edge = m["bg_edge_density"]
    skin_edge = m["skin_edge_density"]
    w_shirt = m["white_shirt_ratio"]
    hair = m["dark_hair_ratio"]
    hues = m["active_hues"]

    # Signature 1: Classic politician / celebrity / executive headshot
    # (smooth photographic face + smooth backdrop + modern white shirt + monochrome hue palette)
    if (
        deity_id != "shirdi_sai"
        and c_skin >= 0.16
        and edge < 0.095
        and w_shirt >= 0.26
        and hues <= 3
    ):
        return (
            False,
            f"suspected_human_headshot_white_shirt (skin={c_skin:.2f}, edge={edge:.3f}, shirt={w_shirt:.2f}, hues={int(hues)})",
            m,
        )

    # Signature 2: Close-up real human studio portrait (very smooth photographic skin + smooth plain backdrop
    # + monochrome warm/neutral skin palette + dark human hair cap, lacking sacred temple ornamentation)
    if (
        c_skin >= 0.20
        and edge < 0.082
        and bg_edge < 0.065
        and skin_edge < 0.075
        and hues <= 2
        and hair >= 0.04
    ):
        return (
            False,
            f"suspected_human_studio_portrait (skin={c_skin:.2f}, edge={edge:.3f}, bgE={bg_edge:.3f}, hues={int(hues)})",
            m,
        )

    # Signature 3: Low-detail monochrome human portrait with large central skin mass & plain backdrop
    if (
        c_skin >= 0.30
        and edge < 0.070
        and bg_edge < 0.055
        and skin_edge < 0.060
        and hues <= 2
    ):
        return (
            False,
            f"suspected_non_deity_human_face (skin={c_skin:.2f}, edge={edge:.3f}, bgE={bg_edge:.3f}, hues={int(hues)})",
            m,
        )

    return True, "visual_deity_check_ok", m


async def verify_deity_with_vision_llm(
    image_input: Image.Image | bytes | Path | str,
    *,
    deity_name: str,
    deity_id: str = "",
) -> tuple[bool, str]:
    """
    Optional Gemini Vision verification (runs ONLY when GEMINI_API_KEY is configured).
    Confirms the image is a genuine Hindu deity murti/idol/traditional painting matching
    `deity_name`, and NOT an ordinary human person, politician, celebrity, or unrelated photo.
    Never blocks if no API key is configured or if the external API times out.
    """
    api_key = (settings.gemini_api_key or "").strip()
    if not api_key:
        return True, "vision_llm_not_configured"

    try:
        rgb = _load_rgb(image_input)
        rgb.thumbnail((512, 640), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=82)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        prompt = (
            f"You are a strict Hindu devotional content moderator. Inspect this image carefully.\n"
            f"Target Hindu deity: {deity_name} ({deity_id}).\n"
            "Return ONLY a compact JSON object with boolean fields:\n"
            '{"is_hindu_deity": true/false, "is_ordinary_human_portrait": true/false, '
            '"matches_target_deity": true/false, "has_watermark_or_text": true/false, '
            '"reason": "short 6-word explanation"}\n'
            "Rules:\n"
            "- Set is_ordinary_human_portrait=true if the image shows ANY ordinary living/historical person, "
            "politician, actor, actress, celebrity, model, influencer, devotee, speaker, or regular human headshot.\n"
            "- Set is_hindu_deity=true ONLY if it clearly shows a Hindu God/Goddess murti, temple idol, "
            "or traditional devotional artwork/painting.\n"
            "- Set matches_target_deity=false if it depicts a completely different deity or a non-deity."
        )
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                    ]
                }
            ],
            "generationConfig": {"temperature": 0.0, "maxOutputTokens": 120},
        }
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                return True, f"vision_llm_http_{resp.status_code}"
            data = resp.json()
        raw_txt = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
        )
        start = raw_txt.find("{")
        end = raw_txt.rfind("}")
        if start == -1 or end <= start:
            return True, "vision_llm_unparsed"
        parsed: dict[str, Any] = json.loads(raw_txt[start : end + 1])
        reason = str(parsed.get("reason") or "").strip()
        if parsed.get("is_ordinary_human_portrait") is True:
            return False, f"vision_rejected_human_portrait: {reason}"
        if parsed.get("is_hindu_deity") is False:
            return False, f"vision_rejected_not_hindu_deity: {reason}"
        if parsed.get("matches_target_deity") is False:
            return False, f"vision_rejected_wrong_deity: {reason}"
        if parsed.get("has_watermark_or_text") is True:
            return False, f"vision_rejected_watermark_or_text: {reason}"
        return True, f"vision_verified: {reason or 'authentic_deity'}"
    except Exception as exc:
        logger.debug("Gemini Vision verification skipped: %s", exc)
        return True, "vision_llm_skipped"
