from __future__ import annotations

import io
import uuid
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps, ImageStat

from app.config import GENERATED_DIR
from app.models import Deity
from app.services.image_providers.fallback_art import _find_font
from app.services.prompt_builder import parse_size


def compute_sharpness_score(img: Image.Image) -> float:
    """
    Estimates visual crispness (0..100) using high-frequency edge intensity & contrast.
    Blurry or out-of-focus photos typically score below 22; sharp temple art scores 35..95+.
    """
    gray = img.convert("L")
    # Normalize analysis resolution so scores are consistent across 800px and 1600px sources
    thumb = gray.resize((384, 384), Image.Resampling.LANCZOS)
    edges = thumb.filter(ImageFilter.FIND_EDGES)
    edge_stat = ImageStat.Stat(edges)
    edge_mean = float(edge_stat.mean[0]) if edge_stat.mean else 0.0
    edge_std = float(edge_stat.stddev[0]) if edge_stat.stddev else 0.0
    score = min(100.0, (edge_mean * 2.1) + (edge_std * 0.95))
    return round(score, 1)


def is_color_devotional_image(img: Image.Image) -> tuple[bool, float]:
    """Detects grayscale / B&W book scans by checking mean HSV saturation."""
    hsv = img.convert("RGB").resize((128, 128), Image.Resampling.BILINEAR).convert("HSV")
    sat_band = hsv.split()[1]
    mean_sat = float(ImageStat.Stat(sat_band).mean[0])
    # Pure B&W scans have mean_sat < 14; rich colorful devotional art typically has > 35
    return mean_sat >= 18.0, round(mean_sat, 1)


def smart_fit_facebook_canvas(
    img: Image.Image,
    target_w: int,
    target_h: int,
) -> Image.Image:
    """
    Automatically adjusts image framing to fit Facebook Post (1080x1350, 1080x1080)
    or Facebook Reel (1080x1920) without blurring or cutting off deity crowns/arms:
    - Close aspect ratio (delta <= 1.45x): crown-safe LANCZOS cover crop (centering=(0.5, 0.22)).
    - Wide mismatch (delta > 1.45x, e.g. wide art into 9:16 Reel): renders a harmonious
      soft-blurred devotional temple-glow background from the same image and centers the
      full sharp uncropped deity image with a delicate gold frame accent.
    """
    rgba = img.convert("RGBA")
    src_ratio = rgba.width / max(1, rgba.height)
    dst_ratio = target_w / max(1, target_h)
    delta = max(src_ratio / dst_ratio, dst_ratio / src_ratio)

    if delta <= 1.45:
        return ImageOps.fit(
            rgba,
            (target_w, target_h),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.22),
        )

    # Ambient devotional canvas backdrop so the sacred deity is never clipped or distorted
    bg = ImageOps.fit(rgba.convert("RGB"), (target_w, target_h), method=Image.Resampling.BILINEAR)
    bg = bg.filter(ImageFilter.GaussianBlur(radius=28))
    bg = ImageEnhance.Brightness(bg).enhance(0.72)
    bg = ImageEnhance.Color(bg).enhance(1.12)
    canvas = bg.convert("RGBA")

    # Fit full sharp foreground artwork cleanly inside padded frame
    pad_x = int(target_w * 0.04)
    pad_y = int(target_h * 0.06)
    avail_w = target_w - 2 * pad_x
    avail_h = target_h - 2 * pad_y
    fg = ImageOps.contain(rgba, (avail_w, avail_h), method=Image.Resampling.LANCZOS)

    x0 = (target_w - fg.width) // 2
    y0 = (target_h - fg.height) // 2

    # Soft shadow + delicate sacred gold border around the centered sharp artwork
    border_layer = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(border_layer, "RGBA")
    bdraw.rounded_rectangle(
        [x0 - 6, y0 - 6, x0 + fg.width + 6, y0 + fg.height + 6],
        radius=16,
        fill=(15, 23, 42, 90),
        outline=(212, 175, 55, 220),
        width=3,
    )
    canvas = Image.alpha_composite(canvas, border_layer)
    canvas.paste(fg, (x0, y0), fg)
    return canvas


def extract_reference_palette(raw_bytes: bytes) -> str:
    """Extracts top 4 dominant color names from a reference image to guide AI prompts."""
    try:
        img = Image.open(io.BytesIO(raw_bytes)).convert("RGB").resize((64, 64))
        pal = img.quantize(colors=4).convert("RGB")
        colors = sorted(pal.getcolors(maxcolors=4096) or [], reverse=True)[:4]
        names: list[str] = []
        for _cnt, (r, g, b) in colors:
            if r > 205 and g > 175 and b < 110:
                name = "radiant gold"
            elif r > 180 and g < 90 and b < 95:
                name = "temple crimson"
            elif r > 200 and g > 110 and b < 80:
                name = "saffron orange"
            elif b > r + 25 and b > 140:
                name = "celestial sky blue"
            elif r > 220 and g > 220 and b > 220:
                name = "sacred white"
            elif g > r + 15 and g > b + 15:
                name = "emerald green"
            elif r > 180 and b > 140:
                name = "lotus pink"
            else:
                name = "warm sanctum amber"
            if name not in names:
                names.append(name)
        return ", ".join(names) if names else "celestial sky blue, radiant gold, sacred white"
    except Exception:
        return "celestial sky blue, radiant gold, sacred white"


def refine_reference_image(
    raw_bytes: bytes,
    style: str = "Traditional Tanjore",
) -> bytes:
    """
    Fast (<0.3s) devotional studio refinement of a pasted/uploaded reference image:
    enhances color harmony, lighting clarity, and crispness based on the selected art style.
    """
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")

    # Gentle unsharp mask for crisp jewelry, garlands, and temple architecture detail
    img = img.filter(ImageFilter.UnsharpMask(radius=1.4, percent=125, threshold=3))

    style_low = (style or "").lower()
    if "tanjore" in style_low:
        img = ImageEnhance.Color(img).enhance(1.14)
        img = ImageEnhance.Contrast(img).enhance(1.08)
        img = ImageEnhance.Brightness(img).enhance(1.03)
    elif "ravi varma" in style_low:
        img = ImageEnhance.Color(img).enhance(1.08)
        img = ImageEnhance.Contrast(img).enhance(1.10)
    elif "digital" in style_low or "3d" in style_low:
        img = ImageEnhance.Color(img).enhance(1.20)
        img = ImageEnhance.Contrast(img).enhance(1.12)
        img = ImageEnhance.Sharpness(img).enhance(1.20)
    elif "minimal" in style_low:
        img = ImageEnhance.Color(img).enhance(0.96)
        img = ImageEnhance.Brightness(img).enhance(1.05)
    else:
        img = ImageEnhance.Color(img).enhance(1.10)
        img = ImageEnhance.Contrast(img).enhance(1.06)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=94, optimize=True)
    return buf.getvalue()


def postprocess_image(
    raw_bytes: bytes,
    deity: Deity,
    size_str: str = "1080x1080",
    add_frame: bool = False,
    add_mantra_overlay: bool = False,
    add_watermark: bool = False,
    watermark_text: str = "Devotional Post Studio",
    trim_bottom_badge: bool = False,
) -> Path:
    target_w, target_h = parse_size(size_str)
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")

    # Trim subtle third-party corner badge if present on free AI provider outputs
    if trim_bottom_badge and img.height > 200:
        crop_px = max(24, int(img.height * 0.055))
        img = img.crop((0, 0, img.width, img.height - crop_px))

    # Smart automatic framing for Facebook Post (1080x1350, 1080x1080) and Reel (1080x1920)
    img = smart_fit_facebook_canvas(img, target_w, target_h)
    overlay = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")

    if add_frame:
        pad = max(18, int(min(target_w, target_h) * 0.025))
        draw.rounded_rectangle(
            [pad, pad, target_w - pad, target_h - pad],
            radius=24,
            outline=(255, 255, 255, 230),
            width=5,
        )
        pad2 = pad + 10
        draw.rounded_rectangle(
            [pad2, pad2, target_w - pad2, target_h - pad2],
            radius=18,
            outline=(212, 175, 55, 230),
            width=3,
        )

    if add_mantra_overlay:
        banner_h = max(92, int(target_h * 0.115))
        y0 = target_h - banner_h - (28 if add_frame else 0)
        x0 = 36 if add_frame else 24
        x1 = target_w - x0
        y1 = y0 + banner_h
        draw.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=18,
            fill=(255, 255, 255, 224),
            outline=(186, 230, 253, 255),
            width=2,
        )
        m_font = _find_font(max(24, int(target_w * 0.032)), bold=True, prefer_indic=True)
        n_font = _find_font(max(18, int(target_w * 0.021)), bold=True)
        mantra_txt = deity.mantra or "ॐ नमः"
        mb = draw.textbbox((0, 0), mantra_txt, font=m_font)
        mw = mb[2] - mb[0]
        draw.text(
            ((target_w - mw) // 2, y0 + int(banner_h * 0.16)),
            mantra_txt,
            font=m_font,
            fill=(11, 107, 203, 255),
        )
        sub = f"🙏 {deity.name}"
        sb = draw.textbbox((0, 0), sub, font=n_font)
        sw = sb[2] - sb[0]
        draw.text(
            ((target_w - sw) // 2, y0 + int(banner_h * 0.58)),
            sub,
            font=n_font,
            fill=(30, 58, 95, 235),
        )

    if add_watermark and (watermark_text or "").strip():
        wm_font = _find_font(max(16, int(target_w * 0.019)), bold=True)
        txt = watermark_text.strip()
        wb = draw.textbbox((0, 0), txt, font=wm_font)
        tw, th = wb[2] - wb[0], wb[3] - wb[1]
        wx = target_w - tw - 34
        wy = 28 if add_mantra_overlay else target_h - th - 30
        draw.rounded_rectangle(
            [wx - 14, wy - 8, wx + tw + 14, wy + th + 10],
            radius=12,
            fill=(15, 23, 42, 120),
        )
        draw.text((wx, wy), txt, font=wm_font, fill=(255, 255, 255, 225))

    final_img = Image.alpha_composite(img, overlay).convert("RGB")
    filename = f"{deity.id}_{uuid.uuid4().hex[:10]}.jpg"
    out_path = GENERATED_DIR / filename
    final_img.save(out_path, format="JPEG", quality=92, optimize=True)
    return out_path
