from __future__ import annotations

import io
import math
import os
import random
from pathlib import Path
from typing import Any
from PIL import Image, ImageDraw, ImageFont

from app.config import FONTS_DIR, LIBRARY_DIR
from app.services.image_providers.base import ImageProvider


def _find_font(size: int, bold: bool = False, prefer_indic: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[tuple[Path, int]] = []
    if FONTS_DIR.exists():
        for p in sorted(FONTS_DIR.glob("*.ttf")) + sorted(FONTS_DIR.glob("*.ttc")) + sorted(FONTS_DIR.glob("*.otf")):
            candidates.append((p, 0))

    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if prefer_indic:
        # Windows 11 ships Nirmala.ttc (index 0=Regular, index 1=Bold) with full Devanagari/Telugu/Tamil/etc.
        names = [
            ("Nirmala.ttc", 1 if bold else 0),
            ("NirmalaB.ttf" if bold else "Nirmala.ttf", 0),
            ("NirmalaUI.ttf", 0),
            ("mangalb.ttf" if bold else "mangal.ttf", 0),
            ("gautami.ttf", 0),
            ("SansSerifCollection.ttf", 0),
            ("segoeuib.ttf" if bold else "segoeui.ttf", 0),
        ]
    else:
        names = [
            ("segoeuib.ttf" if bold else "segoeui.ttf", 0),
            ("Nirmala.ttc", 1 if bold else 0),
            ("georgiab.ttf" if bold else "georgia.ttf", 0),
            ("arialbd.ttf" if bold else "arial.ttf", 0),
        ]
    for name, idx in names:
        candidates.append((win_fonts / name, idx))

    # Linux / Docker (Render) Noto Indic & DejaVu font fallbacks
    linux_fonts = [
        Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSerifDevanagari-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSerifDevanagari-Regular.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansTelugu-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansTelugu-Regular.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for lf in linux_fonts:
        candidates.append((lf, 0))

    for path, idx in candidates:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size=size, index=idx)
            except Exception:
                try:
                    return ImageFont.truetype(str(path), size=size)
                except Exception:
                    continue
    return ImageFont.load_default()


class CuratedFallbackProvider(ImageProvider):
    """
    Checks /media/library/{deity_id}/ first; if empty, generates a serene high-resolution
    sky-blue, white, and temple-gold devotional artwork card locally with Pillow so the
    studio always produces a publishable devotional graphic even when external APIs fail.
    """

    name = "devotional_studio_art"

    async def generate(
        self,
        prompt: str,
        negative: str,
        width: int,
        height: int,
        seed: int,
        **meta: Any,
    ) -> bytes:
        deity_id = str(meta.get("deity_id") or "")
        deity_name = str(meta.get("deity_name") or "Divine Blessings")
        mantra = str(meta.get("mantra") or "ॐ शान्तिः शान्तिः शान्तिः")
        style = str(meta.get("style") or "Traditional Tanjore")
        occasion_name = str(meta.get("occasion_name") or "Sacred Morning Blessings")

        # 1. Check curated local library first
        if deity_id:
            lib_dir = LIBRARY_DIR / deity_id
            if lib_dir.exists():
                files = [p for p in lib_dir.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}]
                if files:
                    chosen = files[seed % len(files)]
                    return chosen.read_bytes()

        # 2. Render luminous White + Sky-Blue + Sacred Gold Devotional Mandala Card
        rng = random.Random(seed)
        img = Image.new("RGBA", (width, height), (240, 249, 255, 255))
        draw = ImageDraw.Draw(img, "RGBA")

        # Soft celestial sky-blue vertical gradient
        top_rgb = rng.choice([(14, 116, 204), (2, 132, 199), (25, 118, 210), (3, 105, 161)])
        mid_rgb = (125, 211, 252)
        bot_rgb = (244, 250, 255)
        for y in range(height):
            t = y / max(1, height - 1)
            if t < 0.52:
                k = t / 0.52
                r = int(top_rgb[0] * (1 - k) + mid_rgb[0] * k)
                g = int(top_rgb[1] * (1 - k) + mid_rgb[1] * k)
                b = int(top_rgb[2] * (1 - k) + mid_rgb[2] * k)
            else:
                k = (t - 0.52) / 0.48
                r = int(mid_rgb[0] * (1 - k) + bot_rgb[0] * k)
                g = int(mid_rgb[1] * (1 - k) + bot_rgb[1] * k)
                b = int(mid_rgb[2] * (1 - k) + bot_rgb[2] * k)
            draw.line([(0, y), (width, y)], fill=(r, g, b, 255))

        cx, cy = width // 2, int(height * 0.43)
        base_r = int(min(width, height) * 0.27)

        # Divine rays (Prabhavali)
        ray_count = 36
        for i in range(ray_count):
            ang = (2 * math.pi * i) / ray_count
            r_outer = int(base_r * (1.85 if i % 2 == 0 else 1.45))
            x1 = cx + int(math.cos(ang - 0.03) * base_r * 0.5)
            y1 = cy + int(math.sin(ang - 0.03) * base_r * 0.5)
            x2 = cx + int(math.cos(ang) * r_outer)
            y2 = cy + int(math.sin(ang) * r_outer)
            x3 = cx + int(math.cos(ang + 0.03) * base_r * 0.5)
            y3 = cy + int(math.sin(ang + 0.03) * base_r * 0.5)
            draw.polygon([(x1, y1), (x2, y2), (x3, y3)], fill=(255, 255, 255, 34))

        # Concentric glowing halo circles
        for mult, alpha in [(1.35, 38), (1.15, 65), (0.98, 120), (0.82, 225)]:
            rr = int(base_r * mult)
            draw.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=(255, 255, 255, alpha))

        # Sacred Lotus Petals around the central medallion
        petal_count = 16
        for i in range(petal_count):
            ang = (2 * math.pi * i) / petal_count
            px = cx + int(math.cos(ang) * base_r * 0.96)
            py = cy + int(math.sin(ang) * base_r * 0.96)
            pr = int(base_r * 0.21)
            draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(224, 242, 254, 185), outline=(14, 165, 233, 140), width=2)

        # Inner celestial circle with sacred gold ring
        inner_r = int(base_r * 0.78)
        draw.ellipse(
            [cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r],
            fill=(248, 252, 255, 250),
            outline=(212, 175, 55, 235),
            width=max(4, width // 180),
        )
        inner_r2 = int(inner_r * 0.88)
        draw.ellipse(
            [cx - inner_r2, cy - inner_r2, cx + inner_r2, cy + inner_r2],
            outline=(2, 132, 199, 130),
            width=max(2, width // 360),
        )

        # Central sacred Om symbol
        om_font = _find_font(int(base_r * 0.88), bold=True, prefer_indic=True)
        om_text = "ॐ"
        bbox = draw.textbbox((0, 0), om_text, font=om_font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text((cx - tw // 2, cy - th // 2 - bbox[1]), om_text, font=om_font, fill=(11, 107, 203, 255))

        # Ornamental temple frame border
        margin = int(min(width, height) * 0.045)
        draw.rounded_rectangle(
            [margin, margin, width - margin, height - margin],
            radius=28,
            outline=(255, 255, 255, 220),
            width=max(3, width // 260),
        )
        margin2 = margin + 12
        draw.rounded_rectangle(
            [margin2, margin2, width - margin2, height - margin2],
            radius=20,
            outline=(212, 175, 55, 195),
            width=2,
        )

        # Subtle top badge
        badge_font = _find_font(max(20, int(min(width, height) * 0.025)), bold=True)
        occ_label = f"✦  {occasion_name.upper()}  ✦"
        ob = draw.textbbox((0, 0), occ_label, font=badge_font)
        ow = ob[2] - ob[0]
        draw.text((cx - ow // 2, margin + 28), occ_label, font=badge_font, fill=(255, 255, 255, 235))

        # Frosted white card at bottom with Deity Name & Mantra
        card_top = int(height * 0.72)
        card_bot = height - margin - 24
        card_pad = margin + 36
        draw.rounded_rectangle(
            [card_pad, card_top, width - card_pad, card_bot],
            radius=24,
            fill=(255, 255, 255, 232),
            outline=(186, 230, 253, 255),
            width=2,
        )

        title_font = _find_font(max(32, int(min(width, height) * 0.052)), bold=True)
        mantra_font = _find_font(max(22, int(min(width, height) * 0.032)), bold=False, prefer_indic=True)
        sub_font = _find_font(max(16, int(min(width, height) * 0.02)), bold=False)

        tb = draw.textbbox((0, 0), deity_name, font=title_font)
        draw.text(
            (cx - (tb[2] - tb[0]) // 2, card_top + int((card_bot - card_top) * 0.14)),
            deity_name,
            font=title_font,
            fill=(15, 45, 92, 255),
        )

        mb = draw.textbbox((0, 0), mantra, font=mantra_font)
        draw.text(
            (cx - (mb[2] - mb[0]) // 2, card_top + int((card_bot - card_top) * 0.50)),
            mantra,
            font=mantra_font,
            fill=(2, 114, 196, 255),
        )

        style_caption = f"{style} • Devotional Post Studio"
        sb = draw.textbbox((0, 0), style_caption, font=sub_font)
        draw.text(
            (cx - (sb[2] - sb[0]) // 2, card_bot - int((card_bot - card_top) * 0.22)),
            style_caption,
            font=sub_font,
            fill=(100, 116, 139, 230),
        )

        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=93, optimize=True)
        return buf.getvalue()

    async def is_available(self) -> tuple[bool, str]:
        return True, "Always available • Offline devotional art & library"
