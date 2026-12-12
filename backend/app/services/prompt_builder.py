from __future__ import annotations

import re
from app.models import Deity

# Strictly authentic Bharat (Indian) traditional devotional art styles — NO sci-fi, fantasy, or westernized looks
STYLE_ADDONS: dict[str, str] = {
    "Traditional Tanjore": (
        "authentic South Indian Tanjore temple painting style, pure gold leaf foil work, "
        "carved wooden/stone temple arch (prabhavali), traditional Kanjeevaram silk robes and heritage temple jewels"
    ),
    "Raja Ravi Varma": (
        "classical Raja Ravi Varma Indian heritage oil painting style, realistic dignified Indian facial features, "
        "traditional silk dhoti/saree drapery, serene temple sanctum lighting"
    ),
    "Temple Murti": (
        "authentic Indian Hindu temple garbhagriha darshan, sacred granite or panchdhatu murti adorned with "
        "fresh jasmine, rose and marigold garlands, silk vastram, kumkum, turmeric, and glowing brass kuthuvilakku oil lamps"
    ),
    "Pichwai / Madhubani": (
        "authentic Nathdwara Pichwai traditional Indian devotional painting, fine hand-painted lotus motifs, "
        "sacred temple courtyard backdrop, traditional Indian textile borders"
    ),
    "Sacred Calendar Art": (
        "authentic classic Bharat devotional temple calendar painting style (B.G. Sharma / Kondapalli / Sivakasi tradition), "
        "symmetrical darshan composition, recognizable traditional iconography, warm morning temple radiance"
    ),
    "Minimal Wallpaper": (
        "serene clean traditional Indian devotional portrait on soft ivory and dawn sky backdrop, "
        "authentic silk attire and lotus pedestal, dignified calm temple aesthetic"
    ),
}

SIZE_MAP: dict[str, tuple[int, int]] = {
    "1080x1080": (1080, 1080),
    "1080x1350": (1080, 1350),
    "1200x630": (1200, 630),
    "1080x1920": (1080, 1920),
}

# Strict negative prompt blocking fantasy, sci-fi, westernized, cartoonish, or disrespectful outputs
NEGATIVE_PROMPT = (
    "sci-fi, futuristic, fantasy concept art, alien, space nebula, psychedelic, cyberpunk, neon, "
    "westernized, european features, anime, cartoon, 3d video game, comic book, caricature, mockery, "
    "distorted face, extra limbs, extra fingers, merged hands, deformed, bad anatomy, bare chest, shirtless, "
    "unclothed, nsfw, nude, scary, demonic, dark gothic, modern clothing, violence, weapon gore, political, "
    "blurry, low quality, cropped crown, text, watermark, logo, signature"
)

DISALLOWED_PATTERNS = [
    r"\b(nsfw|nude|naked|sexy|erotic|porn|bikini)\b",
    r"\b(mock|mockery|meme|funny|joke|parody|caricature|ridicule|insult|hate)\b",
    r"\b(blood|gore|kill|murder|terror|gun|rifle|violent|horror|zombie|demon)\b",
    r"\b(election|politician|vote\s+for|party\s+propaganda)\b",
    r"\b(alcohol|beer|whiskey|cigarette|smoking|drugs)\b",
    r"\b(sci-fi|cyberpunk|futuristic|anime|alien|zombie|superhero)\b",
]


def validate_respectful_prompt(extra_prompt: str) -> str:
    cleaned = (extra_prompt or "").strip()
    if not cleaned:
        return ""
    for pat in DISALLOWED_PATTERNS:
        if re.search(pat, cleaned, flags=re.IGNORECASE):
            raise ValueError(
                "Custom prompt contains disrespectful, fantasy/sci-fi, or inappropriate terms blocked by Bharat Devotional Rules."
            )
    return cleaned[:240]


def parse_size(size_str: str) -> tuple[int, int]:
    norm = (size_str or "1080x1080").lower().replace("×", "x").replace(" ", "")
    return SIZE_MAP.get(norm, (1080, 1080))


def build_prompt(deity: Deity, style: str, extra_prompt: str = "") -> str:
    safe_extra = validate_respectful_prompt(extra_prompt)
    style_addon = STYLE_ADDONS.get(style, STYLE_ADDONS["Traditional Tanjore"])

    parts = [
        f"Authentic traditional Indian (Bharat) Hindu devotional painting of {deity.name}, {deity.iconography}.",
        f"{style_addon}.",
        "Fully dressed in traditional Indian royal silk attire, authentic South and North Indian gold temple ornaments, "
        "proper sacred tilak on forehead, serene recognizable devotional expression, ornate carved stone temple arch "
        "(prabhavali), golden halo, fresh jasmine and marigold garlands, blooming pink lotus flowers, "
        "lit brass oil lamps (diyas), warm auspicious dawn temple atmosphere, symmetrical front-facing darshan, "
        "anatomically accurate, museum-grade traditional Indian religious art, zero fantasy or westernization.",
    ]
    if safe_extra:
        parts.append(f"Additional traditional temple detail: {safe_extra}.")
    return " ".join(parts)
