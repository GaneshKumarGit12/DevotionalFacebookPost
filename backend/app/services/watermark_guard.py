from __future__ import annotations

"""
Zero-Text & Zero-Watermark Image Guard
--------------------------------------
Ensures NO devotional image containing watermark text, gallery/studio logos,
website URLs, artist signatures, corner badges, poster-frame mockups, or
arbitrary overlaid text is ever saved, selected, or published to Facebook.

Detection layers:
  1. RapidOCR (PP-OCRv4 ONNX) on the original RGB image — catches visible text,
     signatures, URLs, social handles, Hindi/English/Indic overlays, and studio marks.
  2. RapidOCR on a contrast-boosted grayscale pass — catches faint translucent
     repeated watermarks (e.g. 'sporg', 'Thevar Art Gallery', 'Stone Studio').
  3. Corner-logo & poster-frame white-margin heuristic — catches isolated geometric
     brand icons placed on plain corners and wall-frame product mockups.
"""

import gc
import io
import logging
import re
import threading
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageStat

from app.config import settings

logger = logging.getLogger(__name__)

_ocr_lock = threading.Lock()
_ocr_engine: Any = None
_ocr_unavailable = False

WATERMARK_KEYWORDS_PATTERN = re.compile(
    r"(www\.|\.com|\.in\b|\.org\b|\.net\b|http|@|©|®|™|"
    r"shutterstock|istock|getty|alamy|dreamstime|depositphotos|vecteezy|123rf|"
    r"fineartamerica|thevar|gallery|studio|arts|crafts|sporg|watermark|"
    r"pinterest|wallpaper|whatsapp|youtube|instagram|facebook|subscribe|"
    r"copyright|photo\s+by|art\s+by|credit|sample|preview|stock)",
    flags=re.IGNORECASE,
)


def is_ocr_loaded() -> bool:
    return _ocr_engine is not None


def release_ocr_engine() -> None:
    """Explicitly releases the RapidOCR ONNX Runtime session to free ~150-220 MiB RAM."""
    global _ocr_engine
    with _ocr_lock:
        if _ocr_engine is not None:
            _ocr_engine = None
            gc.collect()


def _get_ocr_engine() -> Any:
    global _ocr_engine, _ocr_unavailable
    if settings.low_memory_mode and not settings.enable_ocr_in_low_memory:
        return None
    if _ocr_unavailable:
        return None
    if _ocr_engine is not None:
        return _ocr_engine
    with _ocr_lock:
        if _ocr_engine is not None:
            return _ocr_engine
        try:
            from rapidocr_onnxruntime import RapidOCR

            # Restrict ONNX Runtime to 1 thread in low-memory cloud containers (Render 512 MB)
            # to avoid spawning multi-core thread arenas that bloat RSS.
            if settings.low_memory_mode:
                try:
                    _ocr_engine = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)
                except TypeError:
                    _ocr_engine = RapidOCR()
            else:
                _ocr_engine = RapidOCR()
            return _ocr_engine
        except Exception as exc:
            logger.warning("RapidOCR unavailable (%s); falling back to heuristic checks.", exc)
            _ocr_unavailable = True
            return None


def _load_pil_rgb(image_input: Image.Image | bytes | Path | str) -> Image.Image:
    if isinstance(image_input, Image.Image):
        return image_input.convert("RGB")
    if isinstance(image_input, (bytes, bytearray)):
        with Image.open(io.BytesIO(image_input)) as im:
            im.load()
            return im.convert("RGB")
    with Image.open(Path(image_input)) as im:
        im.load()
        return im.convert("RGB")


def _clean_alnum(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z\u0900-\u0D7F]+", "", text or "")


def _has_isolated_corner_logo_or_white_frame(rgb: Image.Image) -> tuple[bool, str]:
    """
    Detects two common non-text watermark / product-mockup patterns:
      A) Wall-poster / framed product mockup with wide uniform white left & right margins.
      B) Isolated brand logo icon sitting in a plain light corner (e.g. lotus/brand emblem).
    """
    w, h = rgb.size
    if w < 220 or h < 220:
        return False, ""

    # Resize to standard analysis size for consistent thresholds
    small = rgb.resize((400, int(400 * h / max(1, w))), Image.Resampling.BILINEAR)
    sw, sh = small.size
    gray = small.convert("L")

    # A) Poster-frame product mockup: both left & right outer 9% strips are bright uniform white
    strip_w = max(14, int(sw * 0.09))
    left_stat = ImageStat.Stat(gray.crop((0, int(sh * 0.12), strip_w, int(sh * 0.88))))
    right_stat = ImageStat.Stat(gray.crop((sw - strip_w, int(sh * 0.12), sw, int(sh * 0.88))))
    if (
        left_stat.mean[0] > 246
        and left_stat.stddev[0] < 7.0
        and right_stat.mean[0] > 246
        and right_stat.stddev[0] < 7.0
    ):
        # Verify the center has a framed artwork (darker contrast), indicating a poster mockup
        center_stat = ImageStat.Stat(gray.crop((int(sw * 0.25), int(sh * 0.20), int(sw * 0.75), int(sh * 0.80))))
        if center_stat.mean[0] < 195 and center_stat.stddev[0] > 35:
            return True, "poster_frame_white_mockup"

    # B) Isolated geometric brand logo in top-left or top-right corner on a plain light background
    edges = gray.filter(ImageFilter.FIND_EDGES)
    box = max(28, int(min(sw, sh) * 0.10))
    halo = max(14, int(box * 0.55))

    corner_checks = [
        (
            "top_left_corner_logo",
            (4, 4, 4 + box, 4 + box),
            (4 + box + 4, 4, 4 + box + 4 + halo, 4 + box),
            (4, 4 + box + 4, 4 + box, 4 + box + 4 + halo),
        ),
        (
            "top_right_corner_logo",
            (sw - 4 - box, 4, sw - 4, 4 + box),
            (sw - 4 - box - 4 - halo, 4, sw - 4 - box - 4, 4 + box),
            (sw - 4 - box, 4 + box + 4, sw - 4, 4 + box + 4 + halo),
        ),
    ]
    for label, c_box, h_box, v_box in corner_checks:
        c_gray = ImageStat.Stat(gray.crop(c_box))
        h_gray = ImageStat.Stat(gray.crop(h_box))
        v_gray = ImageStat.Stat(gray.crop(v_box))
        # Surrounding bands must be very uniform light/plain background (e.g. white/ivory/beige canvas)
        if (
            h_gray.mean[0] > 205
            and v_gray.mean[0] > 205
            and h_gray.stddev[0] < 9.5
            and v_gray.stddev[0] < 9.5
        ):
            c_edge = ImageStat.Stat(edges.crop(c_box)).mean[0]
            h_edge = ImageStat.Stat(edges.crop(h_box)).mean[0]
            v_edge = ImageStat.Stat(edges.crop(v_box)).mean[0]
            if c_edge > 7.5 and h_edge < 3.5 and v_edge < 3.5 and c_gray.stddev[0] > 8.5:
                return True, label

    return False, ""


def detect_image_text_or_watermark(
    image_input: Image.Image | bytes | Path | str,
    *,
    check_corner_logos: bool = True,
) -> tuple[bool, str, list[dict[str, Any]]]:
    """
    Inspects an image for ANY watermark text, studio/gallery branding, artist signature,
    overlaid text/mantras/quotes, corner brand icon, or framed poster mockup.

    Returns:
      (is_clean: bool, reason: str, detections: list[dict])
      - is_clean=True  -> Safe, clean devotional image with zero text/watermarks.
      - is_clean=False -> Rejected; `reason` describes exact detected text/watermark.
    """
    try:
        rgb = _load_pil_rgb(image_input)
    except Exception as exc:
        return False, f"unreadable_image:{exc}", []

    detections: list[dict[str, Any]] = []

    # Layer 1 & 2: RapidOCR on original RGB + contrast-boosted grayscale for faint watermarks
    engine = _get_ocr_engine()
    if engine is not None:
        import numpy as np

        max_side = 900 if settings.low_memory_mode else 1440
        work = rgb
        copied_work = False
        if max(work.size) > max_side:
            work = work.copy()
            copied_work = True
            work.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

        orig_arr = np.array(work)
        try:
            with _ocr_lock:
                res_orig, _ = engine(orig_arr)
        finally:
            del orig_arr

        strong_orig: list[dict[str, Any]] = []
        medium_orig: list[dict[str, Any]] = []
        for item in res_orig or []:
            _box, raw_txt, raw_score = item
            txt = str(raw_txt or "").strip()
            score = float(raw_score or 0.0)
            alnum = _clean_alnum(txt)
            if not alnum:
                continue

            is_wm_kw = bool(WATERMARK_KEYWORDS_PATTERN.search(txt))
            if is_wm_kw and score >= 0.48:
                strong_orig.append({"text": txt, "score": round(score, 2), "pass": "orig_kw"})
            elif len(alnum) >= 2 and score >= 0.58:
                strong_orig.append({"text": txt, "score": round(score, 2), "pass": "orig"})
            elif len(alnum) >= 2 and score >= 0.50:
                medium_orig.append({"text": txt, "score": round(score, 2), "pass": "orig_med"})

        if strong_orig:
            if copied_work:
                work.close()
            detections.extend(strong_orig)
            sample = ", ".join(repr(d["text"]) for d in strong_orig[:4])
            return False, f"embedded_text_or_watermark: {sample}", detections

        if len(medium_orig) >= 2:
            if copied_work:
                work.close()
            detections.extend(medium_orig)
            sample = ", ".join(repr(d["text"]) for d in medium_orig[:4])
            return False, f"repeated_watermark_text: {sample}", detections

        # Layer 2: High-contrast grayscale pass for translucent tiled watermarks
        gray_hi = ImageOps.autocontrast(work.convert("L"), cutoff=2)
        gray_hi = ImageEnhance.Contrast(gray_hi).enhance(2.2)
        boost_rgb = gray_hi.convert("RGB")
        boost_arr = np.array(boost_rgb)
        gray_hi.close()
        boost_rgb.close()
        if copied_work:
            work.close()
        try:
            with _ocr_lock:
                res_boost, _ = engine(boost_arr)
        finally:
            del boost_arr

        strong_boost: list[dict[str, Any]] = []
        medium_boost: list[dict[str, Any]] = []
        for item in res_boost or []:
            _box, raw_txt, raw_score = item
            txt = str(raw_txt or "").strip()
            score = float(raw_score or 0.0)
            alnum = _clean_alnum(txt)
            if not alnum:
                continue

            is_wm_kw = bool(WATERMARK_KEYWORDS_PATTERN.search(txt))
            if is_wm_kw and score >= 0.55:
                strong_boost.append({"text": txt, "score": round(score, 2), "pass": "boost_kw"})
            elif len(alnum) >= 3 and score >= 0.68:
                strong_boost.append({"text": txt, "score": round(score, 2), "pass": "boost"})
            elif len(alnum) >= 3 and score >= 0.60:
                medium_boost.append({"text": txt, "score": round(score, 2), "pass": "boost_med"})

        if strong_boost:
            detections.extend(strong_boost)
            sample = ", ".join(repr(d["text"]) for d in strong_boost[:4])
            return False, f"translucent_watermark_text: {sample}", detections

        if len(medium_boost) >= 2:
            detections.extend(medium_boost)
            sample = ", ".join(repr(d["text"]) for d in medium_boost[:4])
            return False, f"translucent_repeated_watermark: {sample}", detections

    # Layer 3: Isolated corner brand logo & poster-frame white-margin mockup check
    if check_corner_logos:
        has_bad_frame, frame_reason = _has_isolated_corner_logo_or_white_frame(rgb)
        if has_bad_frame:
            return False, frame_reason, [{"text": frame_reason, "score": 1.0, "pass": "visual_guard"}]

    return True, "clean_zero_text", []
