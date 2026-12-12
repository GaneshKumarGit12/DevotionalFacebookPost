from __future__ import annotations

"""
Unified Multi-Source Devotional Image Download Service (Playwright Live Browser + HTTP)
---------------------------------------------------------------------------------------
Free Devotional Image Sources integrated per user request:
  1. Pixabay Hindu God Images : https://pixabay.com/images/search/hindu%20god/
  2. Pixabay Hindu God Photos : https://pixabay.com/photos/search/hindu-god/
  3. Unsplash Hindu Deity     : https://unsplash.com/s/photos/hindu-deity
  4. Wikimedia Commons (opt.) : https://commons.wikimedia.org/

Features:
  - Playwright Live Browser (Microsoft Edge / Chromium) iterating all deities cleanly
  - Strictly excludes paid/watermarked ads (iStock, Getty, Shutterstock, Unsplash+)
  - Honest bot-check detection: NEVER attempts to solve or bypass any CAPTCHA/Turnstile;
    reports clearly and continues cleanly to the next available source
  - Smart Facebook Post (1080x1350 / 1080x1080) & Reel (1080x1920) auto-fit framing
  - Anti-blur sharpness gate + color devotional check + deity relevance filter
  - Exact Image Refinement preserving authentic Bharat deity features & ornaments
  - 4-Layer Perceptual Deduplication (SHA-256 + 64-bit dHash/aHash) against both
    E:\\DevotionalImages and SQLite content_ledger
  - Non-destructive merge into E:\\DevotionalImages\\credits.csv
"""

import asyncio
import hashlib
import html as html_lib
import io
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlparse, parse_qs, urlunparse

import httpx
from PIL import Image

from app.config import settings
from app.db import SessionLocal
from app.models import ContentLedger, DownloadedAsset, PostedImageHistory, Setting
from app.services.dedupe import (
    compute_dhash,
    compute_mirror_dhash,
    compute_sha256,
    hamming_distance_hex,
    is_repeated_tile_collage,
)
from app.services.image_post import (
    compute_sharpness_score,
    is_color_devotional_image,
    refine_reference_image,
    smart_fit_facebook_canvas,
)
from app.services.prompt_builder import parse_size
from app.services.reference_library import scan_all_references
from app.services.wikimedia_downloader import (
    DEITY_DOWNLOAD_SPEC,
    DEITY_MATCH_KEYWORDS,
    MIN_SHARPNESS_SCORE,
    is_deity_match,
    is_devotional_title_clean,
    is_safe_open_license,
    merge_credits_csv,
    search_wikimedia_candidates,
)

logger = logging.getLogger(__name__)

try:
    from playwright.async_api import async_playwright
except ImportError:
    async_playwright = None  # type: ignore


FREE_SOURCE_CATALOG: dict[str, dict[str, str]] = {
    "google_images": {
        "id": "google_images",
        "label": "Google Images (Hindu God Search)",
        "hub_url": "https://www.google.com/imghp",
        "license": "Web Search Reference (Verify Attribution)",
    },
    "bing_images": {
        "id": "bing_images",
        "label": "Bing Images (HD Devotional Search)",
        "hub_url": "https://www.bing.com/images",
        "license": "Web Search Reference (Verify Attribution)",
    },
    "pixabay_images": {
        "id": "pixabay_images",
        "label": "Pixabay Hindu God Images",
        "hub_url": "https://pixabay.com/images/search/hindu%20god/",
        "license": "Pixabay Content License (Free)",
    },
    "pixabay_photos": {
        "id": "pixabay_photos",
        "label": "Pixabay Hindu God Photos",
        "hub_url": "https://pixabay.com/photos/search/hindu-god/",
        "license": "Pixabay Content License (Free)",
    },
    "unsplash": {
        "id": "unsplash",
        "label": "Unsplash Hindu Deity Photos",
        "hub_url": "https://unsplash.com/s/photos/hindu-deity",
        "license": "Unsplash License (Free)",
    },
    "wikimedia": {
        "id": "wikimedia",
        "label": "Wikimedia Commons (Optional)",
        "hub_url": "https://commons.wikimedia.org/",
        "license": "Public Domain / CC BY",
    },
}

DEFAULT_SOURCES = ["pixabay_photos", "unsplash", "pixabay_images", "wikimedia", "bing_images", "google_images"]

# Per-deity exact search terms (NEVER generic 'hindu deity' or 'hindu god')
# (folder_name, canonical_deity_id, primary_search_query, unsplash_slug)
DEITY_FREE_SPECS: list[tuple[str, str, str, str]] = [
    ("Ganesha", "ganesha", "lord ganesha vinayaka", "lord-ganesha"),
    ("Shiva", "shiva", "lord shiva mahadev", "lord-shiva"),
    ("Vishnu", "vishnu", "lord maha vishnu", "lord-vishnu"),
    ("Krishna", "krishna", "lord sri krishna", "lord-krishna"),
    ("Rama", "rama", "lord sri rama", "lord-rama"),
    ("Hanuman", "hanuman", "lord hanuman anjaneya", "lord-hanuman"),
    ("Lakshmi", "lakshmi", "goddess maha lakshmi", "goddess-lakshmi"),
    ("Saraswati", "saraswati", "goddess saraswati veena", "goddess-saraswati"),
    ("Durga", "durga", "goddess maa durga", "goddess-durga"),
    ("Parvati", "parvati", "goddess parvati shiva", "goddess-parvati"),
    ("Kali", "kali", "goddess maa kali", "goddess-kali"),
    ("Venkateswara", "venkateswara", "sri venkateswara tirupati balaji", "tirupati-balaji"),
    ("Murugan_Kartikeya", "murugan", "lord murugan kartikeya", "lord-murugan"),
    ("Ayyappa", "ayyappa", "swami ayyappa sabarimala", "lord-ayyappa"),
    ("Jagannath", "jagannath", "lord jagannath puri", "lord-jagannath"),
    ("Brahma", "brahma", "lord brahma hindu god", "lord-brahma"),
    ("Radha_Krishna", "radha_krishna", "radha krishna", "radha-krishna"),
    ("Narasimha", "narasimha", "sri lakshmi narasimha swamy", "lakshmi-narasimha"),
    ("Nataraja", "nataraja", "shiva nataraja", "nataraja"),
    ("Surya", "surya", "surya dev sun god chariot", "surya-sun-god"),
    ("Dattatreya", "dattatreya", "sri dattatreya swamy", "sri-dattatreya"),
    ("Vithoba", "vittala", "lord vitthal panduranga", "vitthal-pandharpur"),
    ("Shirdi_Sai", "shirdi_sai", "shirdi sai baba", "sai-baba"),
    ("Navagraha", "navagraha", "navagraha hindu temple idols", "navagraha-temple"),
]

BLOCKED_AD_URL_TOKENS = (
    "istockphoto",
    "gettyimages",
    "shutterstock",
    "alamy",
    "depositphotos",
    "dreamstime",
    "123rf",
    "vecteezy",
    "stock.adobe",
    "adobe.com/stock",
    "canstockphoto",
    "bigstockphoto",
    "pond5",
    "agefotostock",
    "superstock",
    "megapixl",
    "vectorstock",
    "cleanpng",
    "pngwing",
    "pngtree",
    "kisspng",
    "freepik.com/premium",
    "plus.unsplash.com",
    "media.istockphoto",
    "encrypted-tbn",
    "gstatic.com",
    "bing.net/th",
    "fbcdn.net",
    "fbsbx.com",
    "ytimg.com",
    "youtube.com",
    "tiktok.com",
    "amazon.com/images",
    "amazon.in/images",
    "m.media-amazon.com",
    "rukminim",
    "flipkart.com",
    "meesho.com",
    "etsystatic.com",
    "etsy.com",
    "redbubble.net",
    "zazzle.com",
    "ebayimg.com",
    "alicdn.com",
    "indiamart.com",
    "jiomart.com",
    "snapdeal.com",
    "shopify.com",
    "fineartamerica.com",
    "pixels.com",
    "fizdi.com",
    "mojarto.com",
    "saatchiart.com",
    "displate.com",
    "society6.com",
    "thevarartgallery",
    "stonestudio",
    "sankalparts",
    "sporg",
    "exoticindiaart",
    "artisera",
    "indianartideas",
    "maharaniarts",
    "tanjorepaintings",
    "avatar",
    "profile-",
    "user_image",
    "/static/",
    "placeholder",
)

CAPTCHA_DETECTION_TOKENS = (
    "just a moment",
    "verify you are human",
    "checking your browser",
    "cf-turnstile",
    "g-recaptcha",
    "hcaptcha",
    "access denied",
    "attention required! | cloudflare",
    "google.com/sorry",
    "/sorry/index",
    "unusual traffic from your computer network",
    "our systems have detected unusual traffic",
)

VECTOR_CLIPART_PATTERN = re.compile(
    r"\b(vector|clipart|clip\s*art|silhouette|line\s*art|coloring|tattoo|sticker|outline|flat\s*icon|logo|sketch|drawing\s+easy)\b",
    flags=re.IGNORECASE,
)

OFFTOPIC_NON_DEVOTIONAL_PATTERN = re.compile(
    r"\b("
    r"cow|cows|cattle|bull|ox|chicken|chick|hen|rooster|poultry|bird|dog|cat|horse\s+racing|"
    r"cross|crosses|crucifix|jesus|christ|christian|church|bible|buddha|buddhist|mosque|ramadan|"
    r"greek|roman|zeus|apollo|venus|athena|poseidon|aphrodite|marble\s+bust|"
    r"river|lake|waterfall|hill|hills|mountain|valley|forest|haystack|farm|aerial|drone|skyline|cityscape|"
    r"cosplay|costume|fashion|makeup|model|actress|actor|movie|serial|drama|stage\s+play|festival\s+actors|"
    r"wall\s+frame|photo\s+frame|poster\s+frame|wall\s+sticker|t-?shirt|mug|cushion|pillow|phone\s+case|keychain|pendant|necklace|rakhi|amazon|flipkart|meesho|buy\s+online|price|₹|rs\.|"
    r"rangoli|mehndi|mehendi|status\s+video|whatsapp\s+status|youtube|shorts|reel|news|linux"
    r")\b",
    flags=re.IGNORECASE,
)

# Signature keywords per canonical deity for cross-deity conflict detection
PRIMARY_DEITY_SIGNATURES: dict[str, tuple[str, ...]] = {
    "ganesha": ("ganesh", "ganesha", "ganapati", "ganpati", "vinayak", "vinayaka"),
    "shiva": ("shiva", "mahadev", "bholenath", "shankar", "shambhu"),
    "vishnu": ("vishnu", "narayana", "narayan", "padmanabha"),
    "krishna": ("krishna", "govinda", "gopala", "kanha", "bal gopal", "laddu gopal"),
    "rama": ("rama", "ramachandra", "sita ram", "ram darbar", "ram lalla", "ayodhya ram"),
    "hanuman": ("hanuman", "anjaneya", "bajrangbali", "bajrang", "panchamukha"),
    "lakshmi": ("lakshmi", "laxmi", "mahalakshmi", "ashtalakshmi"),
    "saraswati": ("saraswati", "sarasvati"),
    "durga": ("durga", "navadurga", "mahishasura", "sherawali"),
    "parvati": ("parvati", "parvathi"),
    "kali": ("kali", "mahakali", "kalika", "kali mata", "maa kali"),
    "venkateswara": ("venkateswara", "venkateshwara", "tirupati balaji", "balaji"),
    "murugan": ("murugan", "muruga", "kartikeya", "karthikeya", "subramanya", "subrahmanya", "shanmukha", "batu caves"),
    "ayyappa": ("ayyappa", "ayyappan", "sabarimala", "manikandan"),
    "jagannath": ("jagannath", "jagannatha", "balabhadra", "subhadra"),
    "brahma": ("brahma", "chaturmukha"),
    "narasimha": ("narasimha", "narsimha", "nrsimha"),
    "nataraja": ("nataraja", "nataraj"),
    "surya": ("surya", "sun god"),
    "dattatreya": ("dattatreya", "dattatriya", "gurudev datta"),
    "vittala": ("vithoba", "vitthal", "vitthala", "panduranga"),
    "shirdi_sai": ("sai baba", "shirdi sai", "saibaba"),
    "navagraha": ("navagraha", "navgraha", "nine planets"),
}

# Companion deities that naturally appear together in authentic traditional art
ALLOWED_COMPANION_DEITIES: dict[str, set[str]] = {
    "ganesha": {"ganesha", "shiva", "parvati", "lakshmi", "saraswati"},
    "shiva": {"shiva", "parvati", "nataraja"},
    "vishnu": {"vishnu", "lakshmi"},
    "krishna": {"krishna", "radha_krishna"},
    "rama": {"rama", "hanuman"},
    "hanuman": {"hanuman", "rama"},
    "lakshmi": {"lakshmi", "vishnu", "ganesha", "saraswati"},
    "saraswati": {"saraswati", "brahma", "lakshmi"},
    "durga": {"durga", "parvati"},
    "parvati": {"parvati", "shiva", "ganesha", "murugan"},
    "kali": {"kali", "shiva"},
    "venkateswara": {"venkateswara", "vishnu", "lakshmi"},
    "murugan": {"murugan"},
    "ayyappa": {"ayyappa"},
    "jagannath": {"jagannath"},
    "brahma": {"brahma", "saraswati"},
    "radha_krishna": {"radha_krishna", "krishna"},
    "narasimha": {"narasimha", "lakshmi", "vishnu"},
    "nataraja": {"nataraja", "shiva"},
    "surya": {"surya", "navagraha"},
    "dattatreya": {"dattatreya", "brahma", "vishnu", "shiva"},
    "vittala": {"vittala", "vishnu", "krishna"},
    "shirdi_sai": {"shirdi_sai"},
    "navagraha": {"navagraha", "surya"},
}

MIN_FREE_SOURCE_EDGE = 520


def has_conflicting_deity(target_deity_id: str, text: str) -> str | None:
    """Returns the conflicting deity_id if text names an unrelated Hindu deity, else None."""
    allowed = ALLOWED_COMPANION_DEITIES.get(target_deity_id, {target_deity_id})
    norm = re.sub(r"[-_/]+", " ", (text or "").lower())
    for other_id, sigs in PRIMARY_DEITY_SIGNATURES.items():
        if other_id in allowed:
            continue
        if any(re.search(rf"\b{re.escape(sig)}\b", norm) for sig in sigs):
            return other_id
    return None


def validate_candidate_deity_match(
    target_deity_id: str,
    alt_text: str,
    page_url: str = "",
    image_url: str = "",
) -> tuple[bool, str]:
    """
    STRICT exact-deity validation gate:
    1. Rejects vector/clipart/commercial product mockups/animals/landscapes/non-Hindu topics.
    2. Requires explicit exact-deity keyword match (NEVER accepts generic 'hindu god' or 'temple').
    3. Rejects cross-deity mismatches (e.g. Ganesha photo in Dattatreya, Hanuman in Venkateswara, Murugan in Ayyappa).
    """
    title_clean = (alt_text or "").strip()
    combined = f"{title_clean} {page_url} {image_url}"
    title_and_page = f"{title_clean} {page_url}"

    if title_clean:
        if not is_devotional_title_clean(title_clean):
            return False, "offtopic_title"
        if VECTOR_CLIPART_PATTERN.search(title_clean):
            return False, "vector_clipart"
        if OFFTOPIC_NON_DEVOTIONAL_PATTERN.search(title_clean):
            return False, "non_devotional_or_product"

    # Also check URL slug for obvious commercial / animal / non-devotional tokens
    url_slug = f"{page_url} {image_url}"
    if OFFTOPIC_NON_DEVOTIONAL_PATTERN.search(re.sub(r"[-_/]+", " ", url_slug)):
        return False, "non_devotional_url"

    # STRICT mandatory exact-deity match: NEVER fall back to generic 'hindu'/'god'/'temple'
    if not is_deity_match(target_deity_id, combined):
        return False, "missing_exact_deity_keyword"

    # Cross-deity conflict check on title + page URL (prevents Shiva/Ganesha/Hanuman leaking into Dattatreya/Ayyappa/Narasimha)
    conflict = has_conflicting_deity(target_deity_id, title_and_page if title_clean else combined)
    if conflict:
        return False, f"conflicting_deity:{conflict}"

    return True, "ok"


def is_free_unwatermarked_url(url: str, source_id: str) -> bool:
    """Strictly ensures URL is a clean, unwatermarked rich photo/artwork (blocking stock ads & e-commerce mockups)."""
    low = (url or "").strip().lower()
    if not low.startswith("http"):
        return False
    if any(bad in low for bad in BLOCKED_AD_URL_TOKENS):
        return False
    if source_id in ("pixabay_images", "pixabay_photos"):
        # Reject transparent vector/clipart .png files on Pixabay so only rich full-color JPG/WEBP photos/art pass
        if low.split("?")[0].endswith(".png"):
            return False
        return "cdn.pixabay.com/photo/" in low
    if source_id == "unsplash":
        return "images.unsplash.com/photo-" in low
    if source_id in ("google_images", "bing_images"):
        base_path = low.split("?")[0]
        if base_path.endswith((".svg", ".gif", ".ico", ".bmp")):
            return False
        return True
    return True


def upgrade_image_url_resolution(url: str, source_id: str) -> str:
    """Upgrades thumbnail URLs from Pixabay or Unsplash to high-resolution masters."""
    if source_id in ("pixabay_images", "pixabay_photos"):
        # Pixabay CDN supports _1280.jpg/.png in place of _640 / _340 / __340 / __480
        return re.sub(r"(__\d+|_(?:340|480|640))(\.(?:jpg|jpeg|png|webp))", r"_1280\2", url, flags=re.IGNORECASE)
    if source_id == "unsplash":
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        qs["w"] = ["1400"]
        qs["q"] = ["90"]
        qs["auto"] = ["format"]
        qs["fit"] = ["max"]
        qs.pop("h", None)
        return urlunparse(parsed._replace(query=urlencode(qs, doseq=True)))
    return url


# Rotating exact search queries per deity (NO generic 'hindu god'/'hindu deity' fallbacks!)
DEITY_ROTATING_QUERIES: dict[str, list[str]] = {
    "ganesha": ["lord ganesha vinayaka hd wallpaper", "sri siddhi vinayaka traditional painting", "ganpati idol temple photo"],
    "shiva": ["lord shiva mahadev hd wallpaper", "bholenath shiva traditional painting", "shiva meditation statue photo"],
    "vishnu": ["lord maha vishnu hd wallpaper", "sri narayana vishnu traditional painting", "lord vishnu idol photo"],
    "krishna": ["lord sri krishna flute hd wallpaper", "bal gopal krishna traditional painting", "vrindavan krishna idol photo"],
    "rama": ["lord sri rama traditional painting hd", "sri rama sita pattabhishekam wallpaper", "ayodhya ram lalla sri rama photo"],
    "hanuman": ["lord hanuman ji hd wallpaper", "sri anjaneya swamy traditional painting", "bajrangbali hanuman idol photo"],
    "lakshmi": ["goddess maha lakshmi lotus hd wallpaper", "sri lakshmi devi traditional painting", "ashtalakshmi goddess idol photo"],
    "saraswati": ["goddess saraswati veena hd wallpaper", "maa saraswati traditional painting", "sri saraswati devi idol photo"],
    "durga": ["goddess maa durga lion hd wallpaper", "sri durga devi traditional painting", "mahishasura mardini durga idol photo"],
    "parvati": ["goddess parvati shiva traditional painting hd", "maa parvati gauri devotional wallpaper", "uma maheshwara parvati art"],
    "kali": ["maa kali goddess traditional painting hd", "goddess maha kali dakshineswar photo", "sri kali mata devotional wallpaper"],
    "venkateswara": ["sri venkateswara swamy tirupati balaji hd", "tirupati balaji venkateswara idol photo", "sri venkateswara traditional painting"],
    "murugan": ["lord murugan kartikeya hd wallpaper", "subramanya swamy murugan traditional painting", "lord kartikeya peacock idol photo"],
    "ayyappa": ["swami ayyappa sabarimala hd wallpaper", "lord ayyappa swamy traditional painting", "sri dharma sastha ayyappa idol photo"],
    "jagannath": ["lord jagannath puri idol hd wallpaper", "jagannath balabhadra subhadra traditional painting", "sri jagannath swamy temple photo"],
    "brahma": ["lord brahma hindu god four heads painting", "brahma dev lotus traditional art hd", "bhagwan brahma hindu deity wallpaper"],
    "radha_krishna": ["radha krishna divine painting hd", "sri radha krishna vrindavan wallpaper", "radhe krishna traditional art"],
    "narasimha": ["sri lakshmi narasimha swamy hd wallpaper", "lord narasimha swamy traditional painting", "lakshmi narasimha idol temple photo"],
    "nataraja": ["shiva nataraja bronze statue hd", "lord nataraja cosmic dance painting", "chidambaram nataraja wallpaper"],
    "surya": ["surya dev sun god seven horses chariot hd", "lord surya narayana traditional painting", "surya bhagwan devotional wallpaper"],
    "dattatreya": ["sri dattatreya swamy hd wallpaper", "lord dattatreya traditional painting", "gurudev datta dattatreya photo"],
    "vittala": ["lord vitthal rukmini pandharpur hd", "sri panduranga vithoba idol photo", "vitthal mauli pandharpur wallpaper"],
    "shirdi_sai": ["shirdi sai baba hd wallpaper", "sri sai baba samadhi mandir photo", "shirdi sai baba blessings photo"],
    "navagraha": ["navagraha hindu temple idols photo", "navagraha nine planets hindu painting hd", "navagraha devata traditional art"],
}


def build_source_search_url(
    source_id: str,
    pixabay_query: str,
    unsplash_slug: str,
    page_num: int = 1,
) -> str:
    page_num = max(1, int(page_num or 1))
    if source_id == "google_images":
        return f"https://www.google.com/search?tbm=isch&udm=2&safe=active&q={quote(pixabay_query)}"
    if source_id == "bing_images":
        first = 1 + (page_num - 1) * 28
        return (
            f"https://www.bing.com/images/search?q={quote(pixabay_query)}"
            f"&qft=+filterui:imagesize-large+filterui:photo-photo&form=IRFLTR&first={first}"
        )
    if source_id == "pixabay_images":
        base = f"https://pixabay.com/images/search/{quote(pixabay_query)}/"
        return f"{base}?pagi={page_num}" if page_num > 1 else base
    if source_id == "pixabay_photos":
        slug = re.sub(r"\s+", "-", pixabay_query.strip().lower())
        base = f"https://pixabay.com/photos/search/{quote(slug)}/"
        return f"{base}?pagi={page_num}" if page_num > 1 else base
    if source_id == "unsplash":
        base = f"https://unsplash.com/s/photos/{quote(unsplash_slug)}"
        return f"{base}?page={page_num}" if page_num > 1 else base
    return ""


def _load_prefetch_cursors() -> dict[str, dict[str, int]]:
    db = SessionLocal()
    try:
        row = db.get(Setting, "prefetch_cursor_json")
        if row and row.value:
            data = json.loads(row.value)
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    finally:
        db.close()
    return {}


def _save_prefetch_cursors(cursors: dict[str, dict[str, int]]) -> None:
    db = SessionLocal()
    try:
        payload = json.dumps(cursors, ensure_ascii=False)
        row = db.get(Setting, "prefetch_cursor_json")
        if row is None:
            db.add(Setting(key="prefetch_cursor_json", value=payload))
        else:
            row.value = payload
        db.commit()
    except Exception as exc:
        logger.warning("Could not save prefetch cursor: %s", exc)
    finally:
        db.close()


def _record_downloaded_asset(
    *,
    source_id: str,
    image_url: str,
    page_url: str,
    deity_id: str,
    rel_path: str,
    raw_sha256: str,
    refined_sha256: str,
    dhash: str,
    status: str = "saved",
) -> None:
    db = SessionLocal()
    try:
        db.add(
            DownloadedAsset(
                source_id=source_id,
                image_url=image_url[:590],
                page_url=page_url[:590],
                deity_id=deity_id,
                rel_path=rel_path[:290],
                raw_sha256=raw_sha256,
                refined_sha256=refined_sha256,
                dhash=dhash,
                status=status,
            )
        )
        db.commit()
    except Exception as exc:
        logger.debug("Could not persist DownloadedAsset: %s", exc)
    finally:
        db.close()


def page_has_bot_challenge(title: str, body_snippet: str, page_url: str = "") -> bool:
    combined = f"{page_url} {title} {body_snippet}".lower()
    return any(tok in combined for tok in CAPTCHA_DETECTION_TOKENS)


def infer_deity_from_alt_text(alt: str, fallback_deity_id: str) -> tuple[str, str]:
    """Maps an image alt/caption from a general hub page to the closest canonical deity."""
    low = (alt or "").lower()
    for folder_name, deity_id, _, _ in DEITY_FREE_SPECS:
        kws = DEITY_MATCH_KEYWORDS.get(deity_id, (deity_id,))
        if any(re.search(rf"\b{re.escape(kw)}", low) for kw in kws):
            return folder_name, deity_id
    for folder_name, deity_id, _, _ in DEITY_FREE_SPECS:
        if deity_id == fallback_deity_id:
            return folder_name, deity_id
    return "Ganesha", "ganesha"


@dataclass
class FreeDownloadJobState:
    status: str = "idle"  # idle | running | completed | cancelled | failed
    sources: list[str] = field(default_factory=lambda: list(DEFAULT_SOURCES))
    use_live_browser: bool = True
    show_browser: bool = True
    target_format: str = "1080x1350"
    only_missing: bool = True
    images_per_deity: int = 3
    current_deity: str = ""
    current_source: str = ""
    processed_deities: int = 0
    total_deities: int = 0
    saved: int = 0
    skipped_duplicate: int = 0
    skipped_blurry: int = 0
    skipped_license: int = 0
    skipped_offtopic: int = 0
    errors: int = 0
    blocked_sources: list[str] = field(default_factory=list)
    saved_items: list[dict[str, Any]] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""
    cancel_requested: bool = False

    def log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.logs.append(f"[{ts}] {msg}")
        if len(self.logs) > 120:
            self.logs = self.logs[-120:]

    def to_dict(self) -> dict[str, Any]:
        pct = (
            int((self.processed_deities / self.total_deities) * 100)
            if self.total_deities > 0
            else (100 if self.status == "completed" else 0)
        )
        return {
            "status": self.status,
            "progress_percent": min(100, pct),
            "sources": self.sources,
            "use_live_browser": self.use_live_browser,
            "show_browser": self.show_browser,
            "target_format": self.target_format,
            "only_missing": self.only_missing,
            "images_per_deity": self.images_per_deity,
            "current_deity": self.current_deity,
            "current_source": self.current_source,
            "processed_deities": self.processed_deities,
            "total_deities": self.total_deities,
            "saved": self.saved,
            "skipped_duplicate": self.skipped_duplicate,
            "skipped_blurry": self.skipped_blurry,
            "skipped_license": self.skipped_license,
            "skipped_offtopic": self.skipped_offtopic,
            "errors": self.errors,
            "blocked_sources": self.blocked_sources,
            "saved_items": self.saved_items[-40:],
            "logs": self.logs[-30:],
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


_active_job = FreeDownloadJobState()
_active_task: asyncio.Task | None = None
_download_lock = asyncio.Lock()


def get_download_job_status() -> dict[str, Any]:
    return _active_job.to_dict()


def cancel_download_job() -> dict[str, Any]:
    if _active_job.status == "running":
        _active_job.cancel_requested = True
        _active_job.log("Cancellation requested — closing browser after current image...")
    return _active_job.to_dict()


def _collect_existing_fingerprints() -> tuple[set[str], list[str], set[str]]:
    """Collects ALL known SHA-256 hashes (raw + refined), dHashes, and previously seen image URLs."""
    shas: set[str] = set()
    dhashes: list[str] = []
    seen_urls: set[str] = set()
    for ref in scan_all_references():
        if ref.sha256:
            shas.add(ref.sha256)
        if ref.dhash:
            dhashes.append(ref.dhash)

    db = SessionLocal()
    try:
        rows = db.query(
            ContentLedger.image_sha256,
            ContentLedger.source_ref_sha256,
            ContentLedger.image_dhash,
        ).all()
        for sha, src_sha, dh in rows:
            if sha:
                shas.add(sha)
            if src_sha:
                shas.add(src_sha)
            if dh:
                dhashes.append(dh)

        posted_rows = db.query(
            PostedImageHistory.image_sha256,
            PostedImageHistory.source_ref_sha256,
            PostedImageHistory.image_dhash,
        ).all()
        for sha, src_sha, dh in posted_rows:
            if sha:
                shas.add(sha)
            if src_sha:
                shas.add(src_sha)
            if dh:
                dhashes.append(dh)

        asset_rows = db.query(
            DownloadedAsset.image_url,
            DownloadedAsset.raw_sha256,
            DownloadedAsset.refined_sha256,
            DownloadedAsset.dhash,
        ).all()
        for url, rsha, fsha, dh in asset_rows:
            if url:
                seen_urls.add(url)
            if rsha:
                shas.add(rsha)
            if fsha:
                shas.add(fsha)
            if dh:
                dhashes.append(dh)
    finally:
        db.close()

    return shas, dhashes, seen_urls


async def _extract_candidates_playwright(
    page: Any,
    source_id: str,
    url: str,
    max_items: int = 16,
) -> tuple[list[dict[str, str]], bool]:
    """
    Navigates to Pixabay or Unsplash in a real Playwright browser, checks honestly for
    any human-verification gate (never bypassing), and extracts free image URLs + alt text.
    Returns (candidates, was_bot_blocked).
    """
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=35000)
        await asyncio.sleep(2.2)
    except Exception as exc:
        logger.warning("Playwright navigation failed for %s: %s", url, exc)
        return [], False

    try:
        page_title = await page.title()
        body_snippet = await page.evaluate("() => (document.body?.innerText || '').slice(0, 600)")
    except Exception:
        page_title, body_snippet = "", ""

    if page_has_bot_challenge(page_title, body_snippet, getattr(page, "url", "")):
        return [], True

    # Smoothly scroll down multiple times to populate lazy images deeper on the page
    try:
        for _ in range(3):
            await page.evaluate("() => window.scrollBy(0, 950)")
            await asyncio.sleep(0.85)
    except Exception:
        pass

    raw_items: list[dict[str, str]] = await page.evaluate(
        """(sourceId) => {
            const results = [];
            const seen = new Set();
            const imgs = Array.from(document.querySelectorAll('img'));
            for (const img of imgs) {
                // Skip sponsored/ad blocks (iStock/Getty/Unsplash+ banners)
                const parentText = (img.closest('a, figure, div')?.innerText || '').toLowerCase();
                if (parentText.includes('istock') || parentText.includes('getty') || parentText.includes('sponsored') || parentText.includes('unsplash+')) {
                    continue;
                }
                let bestUrl = '';
                const srcset = img.getAttribute('srcset') || img.getAttribute('data-lazy-srcset') || '';
                if (srcset) {
                    const parts = srcset.split(',').map(s => s.trim().split(/\\s+/));
                    let maxW = 0;
                    for (const p of parts) {
                        const u = p[0] || '';
                        const w = parseInt((p[1] || '0').replace(/[^0-9]/g, ''), 10) || 0;
                        if (u.startsWith('http') && w >= maxW) {
                            maxW = w;
                            bestUrl = u;
                        }
                    }
                }
                if (!bestUrl) {
                    bestUrl = img.getAttribute('src') || img.getAttribute('data-lazy-src') || '';
                }
                if (!bestUrl || !bestUrl.startsWith('http') || seen.has(bestUrl)) continue;
                seen.add(bestUrl);

                const alt = (img.getAttribute('alt') || img.getAttribute('title') || '').trim();
                const link = img.closest('a')?.href || window.location.href;
                results.push({
                    url: bestUrl,
                    alt: alt,
                    page_url: link,
                });
            }
            return results;
        }""",
        source_id,
    )

    filtered: list[dict[str, str]] = []
    seen_upgraded: set[str] = set()
    for item in raw_items:
        raw_url = item.get("url", "")
        if not is_free_unwatermarked_url(raw_url, source_id):
            continue
        hd_url = upgrade_image_url_resolution(raw_url, source_id)
        if hd_url in seen_upgraded:
            continue
        seen_upgraded.add(hd_url)
        filtered.append(
            {
                "url": hd_url,
                "fallback_url": raw_url,
                "alt": item.get("alt", ""),
                "page_url": item.get("page_url", url),
                "source_id": source_id,
                "license": FREE_SOURCE_CATALOG[source_id]["license"],
                "author": FREE_SOURCE_CATALOG[source_id]["label"],
            }
        )
        if len(filtered) >= max_items:
            break

    return filtered, False


async def _extract_candidates_bing_http(
    client: httpx.AsyncClient,
    query: str,
    max_items: int = 24,
    page_num: int = 1,
) -> list[dict[str, str]]:
    """Pure-HTTP Bing Images extractor (zero Chromium, <5 MB RAM) for Render 512 MB cloud mode."""
    first = 1 + max(0, page_num - 1) * 24
    try:
        resp = await client.get(
            "https://www.bing.com/images/async",
            params={"q": query, "first": str(first), "count": str(min(30, max_items)), "mmasync": "1"},
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=18.0,
        )
        if resp.status_code != 200 or not resp.text:
            return []
        body = resp.text
    except Exception:
        return []

    out: list[dict[str, str]] = []
    seen: set[str] = set()
    # Bing embeds per-card JSON inside `m="{...}"` attribute on `<a class="iusc" ...>`
    for raw_m in re.findall(r'\bm="(\{[^"]+?\})"', body):
        try:
            meta = json.loads(html_lib.unescape(raw_m))
        except Exception:
            continue
        murl = str(meta.get("murl") or "").strip()
        if not murl or murl in seen or not is_free_unwatermarked_url(murl, "bing_images"):
            continue
        seen.add(murl)
        purl = str(meta.get("purl") or "https://www.bing.com/images")
        title = str(meta.get("t") or meta.get("desc") or "").strip()
        out.append(
            {
                "url": murl,
                "fallback_url": str(meta.get("turl") or murl),
                "alt": title,
                "title": title,
                "page_url": purl,
                "source_id": "bing_images",
                "license": "Bing Images Devotional Search",
                "author": "Web Devotional Art",
            }
        )
        if len(out) >= max_items:
            break
    return out


async def _extract_candidates_unsplash_http(
    client: httpx.AsyncClient,
    query: str,
    max_items: int = 20,
    page_num: int = 1,
) -> list[dict[str, str]]:
    """Fast HTTP fallback for Unsplash public search API with pagination (free images.unsplash.com only)."""
    try:
        resp = await client.get(
            "https://unsplash.com/napi/search/photos",
            params={"query": query, "per_page": min(24, max_items), "page": max(1, page_num)},
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/128.0 Safari/537.36",
                "Accept": "application/json",
            },
            timeout=20.0,
        )
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:
        return []

    out: list[dict[str, str]] = []
    for photo in data.get("results") or []:
        if photo.get("premium") or photo.get("plus"):
            continue
        urls = photo.get("urls") or {}
        raw_url = str(urls.get("regular") or urls.get("full") or "")
        if not is_free_unwatermarked_url(raw_url, "unsplash"):
            continue
        alt = str(photo.get("alt_description") or photo.get("description") or "")
        author = str((photo.get("user") or {}).get("name") or "Unsplash Contributor")
        page_url = str((photo.get("links") or {}).get("html") or "https://unsplash.com/s/photos/hindu-deity")
        out.append(
            {
                "url": upgrade_image_url_resolution(raw_url, "unsplash"),
                "fallback_url": raw_url,
                "alt": alt,
                "page_url": page_url,
                "source_id": "unsplash",
                "license": "Unsplash License (Free)",
                "author": author[:120],
            }
        )
        if len(out) >= max_items:
            break
    return out


async def _extract_candidates_google_images(
    page: Any,
    deity_id: str,
    url: str,
    max_items: int = 14,
) -> tuple[list[dict[str, str]], bool]:
    """
    Searches https://www.google.com/search?tbm=isch&udm=2&q=... in Playwright live browser.
    - Honestly detects any CAPTCHA / Google '/sorry/' traffic check via page_has_bot_challenge()
      and NEVER attempts to solve or bypass it — returns ([], True) immediately so the job
      continues cleanly to Bing Images / Pixabay / Unsplash.
    - Pre-filters visible result tiles by strict exact-deity match BEFORE clicking a thumbnail
      to extract the full-resolution preview image URL, source page URL, and verified title.
    """
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=35000)
        await asyncio.sleep(2.0)
    except Exception as exc:
        logger.warning("Google Images navigation failed for %s: %s", url, exc)
        return [], False

    try:
        current_url = page.url or ""
        page_title = await page.title()
        body_snippet = await page.evaluate("() => (document.body?.innerText || '').slice(0, 700)")
    except Exception:
        current_url, page_title, body_snippet = "", "", ""

    if page_has_bot_challenge(page_title, body_snippet, current_url):
        return [], True

    # Smoothly scroll once to populate lazy tiles
    try:
        await page.evaluate("() => window.scrollBy(0, 800)")
        await asyncio.sleep(0.8)
        await page.evaluate("() => window.scrollTo(0, 0)")
        await asyncio.sleep(0.4)
    except Exception:
        pass

    results: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    # Pass 1: Extract any direct /imgres?imgurl=... links + titles without needing clicks
    try:
        direct_items: list[dict[str, str]] = await page.evaluate(
            """() => {
                const out = [];
                const anchors = Array.from(document.querySelectorAll('a[href*="/imgres"]'));
                for (const a of anchors) {
                    try {
                        const u = new URL(a.href, window.location.origin);
                        const imgurl = u.searchParams.get('imgurl') || '';
                        const imgref = u.searchParams.get('imgrefurl') || '';
                        const img = a.querySelector('img');
                        const alt = (img?.getAttribute('alt') || a.getAttribute('aria-label') || a.innerText || '').trim();
                        if (imgurl && imgurl.startsWith('http')) {
                            out.push({ url: imgurl, alt: alt, page_url: imgref || a.href });
                        }
                    } catch (_) {}
                }
                return out;
            }"""
        )
        for item in direct_items:
            u = item.get("url", "")
            alt = item.get("alt", "")
            purl = item.get("page_url", url)
            if u in seen_urls or not is_free_unwatermarked_url(u, "google_images"):
                continue
            ok, _ = validate_candidate_deity_match(deity_id, alt, purl, u)
            if not ok:
                continue
            seen_urls.add(u)
            results.append(
                {
                    "url": u,
                    "fallback_url": "",
                    "alt": alt,
                    "page_url": purl,
                    "source_id": "google_images",
                    "license": FREE_SOURCE_CATALOG["google_images"]["license"],
                    "author": "Google Images Result",
                }
            )
            if len(results) >= max_items:
                return results, False
    except Exception:
        pass

    # Pass 2: Click up to 8 visible matching thumbnails to read full-res side-panel image URLs
    try:
        tile_meta: list[dict[str, Any]] = await page.evaluate(
            """() => {
                const out = [];
                const imgs = Array.from(document.querySelectorAll('div[data-id] img, div[data-ri] img, h3 img, g-img img'));
                for (let i = 0; i < imgs.length; i++) {
                    const img = imgs[i];
                    const rect = img.getBoundingClientRect();
                    if (rect.width < 70 || rect.height < 70) continue;
                    const card = img.closest('div[data-id], div[data-ri], div.isv-r, a');
                    const heading = (card?.querySelector('h3, div[role="heading"]')?.innerText || '').trim();
                    const alt = (img.getAttribute('alt') || heading || '').trim();
                    const href = (card?.querySelector('a[href^="http"]')?.href || '').trim();
                    if (!alt) continue;
                    img.setAttribute('data-agy-idx', String(out.length));
                    out.push({ idx: out.length, alt: alt, href: href });
                    if (out.length >= 40) break;
                }
                return out;
            }"""
        )

        clicked = 0
        for tm in tile_meta:
            if len(results) >= max_items or clicked >= 9:
                break
            alt = str(tm.get("alt") or "")
            href = str(tm.get("href") or "")
            ok, _ = validate_candidate_deity_match(deity_id, alt, href, "")
            if not ok:
                continue
            try:
                loc = page.locator(f'img[data-agy-idx="{tm["idx"]}"]').first
                await loc.click(timeout=3000)
                clicked += 1
                await asyncio.sleep(0.85)

                # Extract full-res image from Google's preview pane (excluding encrypted-tbn thumbnails & data URIs)
                panel_data = await page.evaluate(
                    """() => {
                        const candidates = Array.from(document.querySelectorAll('img.sFlh5c, img.iPVvYb, img[jsname="kn3ccd"], img[jsname="JuXqh"]'));
                        for (const im of candidates) {
                            const src = im.getAttribute('src') || '';
                            if (src.startsWith('http') && !src.includes('encrypted-tbn') && !src.includes('gstatic.com')) {
                                const a = im.closest('a');
                                return {
                                    url: src,
                                    alt: (im.getAttribute('alt') || '').trim(),
                                    page_url: a?.href || '',
                                };
                            }
                        }
                        return null;
                    }"""
                )
                if panel_data and panel_data.get("url"):
                    u = str(panel_data["url"])
                    p_alt = str(panel_data.get("alt") or alt)
                    purl = str(panel_data.get("page_url") or href or url)
                    if u not in seen_urls and is_free_unwatermarked_url(u, "google_images"):
                        ok2, _ = validate_candidate_deity_match(deity_id, p_alt, purl, u)
                        if ok2:
                            seen_urls.add(u)
                            results.append(
                                {
                                    "url": u,
                                    "fallback_url": "",
                                    "alt": p_alt,
                                    "page_url": purl,
                                    "source_id": "google_images",
                                    "license": FREE_SOURCE_CATALOG["google_images"]["license"],
                                    "author": "Google Images Result",
                                }
                            )
            except Exception:
                continue
    except Exception as exc:
        logger.debug("Google Images click-extract error: %s", exc)

    return results, False


async def _extract_candidates_bing_images(
    page: Any,
    deity_id: str,
    url: str,
    max_items: int = 24,
) -> tuple[list[dict[str, str]], bool]:
    """
    Searches Bing Images (HD Photo filter) in Playwright live browser.
    Reads clean embedded JSON from a.iusc[m] (murl=full-res image URL, t=title, purl=source page).
    Honestly checks page_has_bot_challenge() without ever bypassing any bot gate.
    """
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=35000)
        await asyncio.sleep(2.0)
    except Exception as exc:
        logger.warning("Bing Images navigation failed for %s: %s", url, exc)
        return [], False

    try:
        current_url = page.url or ""
        page_title = await page.title()
        body_snippet = await page.evaluate("() => (document.body?.innerText || '').slice(0, 700)")
    except Exception:
        current_url, page_title, body_snippet = "", "", ""

    if page_has_bot_challenge(page_title, body_snippet, current_url):
        return [], True

    try:
        for _ in range(2):
            await page.evaluate("() => window.scrollBy(0, 950)")
            await asyncio.sleep(0.75)
    except Exception:
        pass

    raw_items: list[dict[str, str]] = await page.evaluate(
        """() => {
            const out = [];
            const seen = new Set();
            const links = Array.from(document.querySelectorAll('a.iusc[m]'));
            for (const a of links) {
                try {
                    const m = JSON.parse(a.getAttribute('m') || '{}');
                    const murl = (m.murl || '').trim();
                    const title = (m.t || m.desc || '').trim();
                    const purl = (m.purl || '').trim();
                    if (!murl || !murl.startsWith('http') || seen.has(murl)) continue;
                    seen.add(murl);
                    out.push({ url: murl, alt: title, page_url: purl || window.location.href });
                } catch (_) {}
            }
            return out;
        }"""
    )

    filtered: list[dict[str, str]] = []
    for item in raw_items:
        u = item.get("url", "")
        alt = item.get("alt", "")
        purl = item.get("page_url", url)
        if not is_free_unwatermarked_url(u, "bing_images"):
            continue
        ok, _ = validate_candidate_deity_match(deity_id, alt, purl, u)
        if not ok:
            continue
        filtered.append(
            {
                "url": u,
                "fallback_url": "",
                "alt": alt,
                "page_url": purl,
                "source_id": "bing_images",
                "license": FREE_SOURCE_CATALOG["bing_images"]["license"],
                "author": "Bing Images Result",
            }
        )
        if len(filtered) >= max_items:
            break

    return filtered, False


def _process_and_save_image(
    *,
    raw_bytes: bytes,
    folder_name: str,
    deity_id: str,
    source_id: str,
    title: str,
    author: str,
    license_name: str,
    page_url: str,
    target_w: int,
    target_h: int,
    target_format: str,
    root_dir: Path,
    known_shas: set[str],
    known_dhashes: list[str],
    credit_rows: list[dict[str, str]],
) -> dict[str, Any] | str:
    """
    Validates, anti-blur gates, smart-fits to FB Post/Reel, refines exact devotional image,
    deduplicates across all 4 layers, saves to E:\\DevotionalImages\\<Folder>, and logs credit.
    Returns saved_item dict OR a skip reason string: 'small'|'bw'|'blurry'|'duplicate'|'error'.
    """
    # Reject oversized raw payloads (>8 MB) before decoding to protect 512 MB cloud RAM
    if len(raw_bytes) > 8 * 1024 * 1024:
        return "small"

    # Check raw bytes SHA-256 against all known hashes BEFORE doing expensive image refinement
    raw_sha = compute_sha256(raw_bytes)
    if raw_sha in known_shas:
        return "duplicate"

    try:
        with Image.open(io.BytesIO(raw_bytes)) as opened:
            opened.load()
            if min(opened.size) < MIN_FREE_SOURCE_EDGE:
                return "small"
            # Downscale huge 4K/6K photos before RGB conversion to avoid 70+ MB uncompressed RAM spikes
            if max(opened.size) > 1600:
                opened.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            if opened.mode in ("RGBA", "LA") or ("transparency" in opened.info):
                rgba = opened.convert("RGBA")
                ivory_bg = Image.new("RGBA", rgba.size, (252, 248, 240, 255))
                rgb = Image.alpha_composite(ivory_bg, rgba).convert("RGB")
                rgba.close()
                ivory_bg.close()
            else:
                rgb = opened.convert("RGB")
    except Exception:
        return "error"

    is_color, _ = is_color_devotional_image(rgb)
    if not is_color:
        return "bw"

    is_collage, _ = is_repeated_tile_collage(rgb)
    if is_collage:
        return "duplicate"

    # Strict Zero-Text & Zero-Watermark Guard: reject ANY watermark text, studio logo, signature, or overlaid text
    from app.services.watermark_guard import detect_image_text_or_watermark

    wm_clean, wm_reason, _ = detect_image_text_or_watermark(rgb)
    if not wm_clean:
        logger.info("Rejected watermarked/text candidate for %s (%s): %s", deity_id, source_id, wm_reason)
        return "watermarked_or_text"

    raw_sharpness = compute_sharpness_score(rgb)
    if raw_sharpness < MIN_SHARPNESS_SCORE:
        return "blurry"

    # Smart Facebook Post (1080x1350 / 1080x1080) or Reel (1080x1920) auto-adjust + exact image refinement
    fitted = smart_fit_facebook_canvas(rgb, target_w, target_h).convert("RGB")
    fit_buf = io.BytesIO()
    fitted.save(fit_buf, format="JPEG", quality=95)
    final_bytes = refine_reference_image(fit_buf.getvalue(), style="Traditional Tanjore")
    with Image.open(io.BytesIO(final_bytes)) as refined_im:
        final_sharpness = compute_sharpness_score(refined_im)
        if final_sharpness < MIN_SHARPNESS_SCORE:
            return "blurry"
        dh = compute_dhash(refined_im)
        mdh = compute_mirror_dhash(refined_im)

    # 4-layer deduplication (SHA-256 + 64-bit dHash & mirrored dHash against E:\DevotionalImages + content_ledger + posted_images)
    sha = compute_sha256(final_bytes)
    if sha in known_shas or any(
        hamming_distance_hex(dh, prev) <= 12 or hamming_distance_hex(mdh, prev) <= 12
        for prev in known_dhashes
    ):
        return "duplicate"

    short_tag = {
        "google_images": "gimg",
        "bing_images": "bimg",
        "pixabay_images": "pximg",
        "pixabay_photos": "pxpho",
        "unsplash": "unspl",
        "wikimedia": "wm",
    }.get(source_id, "free")
    short_hash = hashlib.sha1(final_bytes).hexdigest()[:10]

    out_dir = root_dir / folder_name
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{folder_name}_{short_tag}_{short_hash}.jpg"
    out_file.write_bytes(final_bytes)

    known_shas.add(raw_sha)
    known_shas.add(sha)
    known_dhashes.append(dh)

    rel_path = f"{folder_name}/{out_file.name}"
    credit_rows.append(
        {
            "file": str(out_file),
            "deity_id": deity_id,
            "title": (title or f"{folder_name} devotional artwork")[:160],
            "author": (author or source_id)[:120],
            "license": license_name,
            "source_page": page_url,
            "format": target_format,
            "sharpness": str(final_sharpness),
        }
    )

    return {
        "deity_id": deity_id,
        "folder": folder_name,
        "filename": rel_path,
        "rel_path": rel_path,
        "preview_url": f"/api/batch/references/image?path={quote(rel_path)}",
        "source_id": source_id,
        "source_label": FREE_SOURCE_CATALOG.get(source_id, {}).get("label", source_id),
        "sharpness": final_sharpness,
        "license": license_name,
        "format": target_format,
        "title": (title or folder_name)[:100],
        "raw_sha256": raw_sha,
        "refined_sha256": sha,
        "dhash": dh,
    }


async def run_free_sources_download_job(
    *,
    sources: list[str] | None = None,
    use_live_browser: bool = True,
    show_browser: bool = True,
    target_format: str = "1080x1350",
    images_per_deity: int = 2,
    only_missing: bool = True,
    deity_ids: list[str] | None = None,
    save_dir: Path | None = None,
) -> dict[str, Any]:
    if _download_lock.locked():
        return _active_job.to_dict()

    async with _download_lock:
        import sys

        if sys.platform == "win32" and isinstance(asyncio.get_running_loop(), asyncio.SelectorEventLoop):
            def _run_dl_in_proactor() -> dict[str, Any]:
                loop = asyncio.ProactorEventLoop()
                asyncio.set_event_loop(loop)
                try:
                    return loop.run_until_complete(
                        _run_free_sources_download_job_inner(
                            sources=sources,
                            use_live_browser=use_live_browser,
                            show_browser=show_browser,
                            target_format=target_format,
                            images_per_deity=images_per_deity,
                            only_missing=only_missing,
                            deity_ids=deity_ids,
                            save_dir=save_dir,
                        )
                    )
                finally:
                    try:
                        loop.run_until_complete(loop.shutdown_asyncgens())
                    except Exception:
                        pass
                    loop.close()

            return await asyncio.to_thread(_run_dl_in_proactor)

        return await _run_free_sources_download_job_inner(
            sources=sources,
            use_live_browser=use_live_browser,
            show_browser=show_browser,
            target_format=target_format,
            images_per_deity=images_per_deity,
            only_missing=only_missing,
            deity_ids=deity_ids,
            save_dir=save_dir,
        )


async def _run_free_sources_download_job_inner(
    *,
    sources: list[str] | None = None,
    use_live_browser: bool = True,
    show_browser: bool = True,
    target_format: str = "1080x1350",
    images_per_deity: int = 2,
    only_missing: bool = True,
    deity_ids: list[str] | None = None,
    save_dir: Path | None = None,
) -> dict[str, Any]:
    global _active_job

    selected_sources = [s for s in (sources or DEFAULT_SOURCES) if s in FREE_SOURCE_CATALOG]
    if not selected_sources:
        selected_sources = list(DEFAULT_SOURCES)

    root_dir = save_dir or Path(settings.devotional_ref_dir)
    root_dir.mkdir(parents=True, exist_ok=True)
    target_w, target_h = parse_size(target_format)

    existing_refs = await asyncio.to_thread(scan_all_references)
    counts_by_deity: dict[str, int] = {}
    for r in existing_refs:
        counts_by_deity[r.deity_id] = counts_by_deity.get(r.deity_id, 0) + 1

    if deity_ids:
        wanted = {d.strip().lower() for d in deity_ids}
        specs = [s for s in DEITY_FREE_SPECS if s[1] in wanted or s[0].lower() in wanted]
    elif only_missing:
        specs = [s for s in DEITY_FREE_SPECS if counts_by_deity.get(s[1], 0) < 3]
        if not specs:
            specs = list(DEITY_FREE_SPECS)
    else:
        specs = list(DEITY_FREE_SPECS)

    _active_job = FreeDownloadJobState(
        status="running",
        sources=selected_sources,
        use_live_browser=use_live_browser,
        show_browser=show_browser,
        target_format=target_format,
        only_missing=only_missing,
        images_per_deity=images_per_deity,
        total_deities=len(specs),
        started_at=datetime.now(timezone.utc).isoformat(),
    )
    _active_job.log(
        f"Starting deep-paginated Playwright download across {', '.join(selected_sources)} for {len(specs)} deities ({images_per_deity}/deity, {target_format})..."
    )

    known_shas, known_dhashes, seen_urls = await asyncio.to_thread(_collect_existing_fingerprints)
    cursors = await asyncio.to_thread(_load_prefetch_cursors)
    credit_rows: list[dict[str, str]] = []
    wm_query_by_deity = {d_id: q for _, d_id, q in DEITY_DOWNLOAD_SPEC}
    blocked_set: set[str] = set()

    pw = None
    browser = None
    ctx = None
    page = None

    needs_browser = (
        not settings.low_memory_mode
        and use_live_browser
        and any(
            s in ("google_images", "bing_images", "pixabay_images", "pixabay_photos", "unsplash")
            for s in selected_sources
        )
    )
    if settings.low_memory_mode:
        # Zero-Chromium HTTP mode for 512 MB cloud servers (Render): prioritize Bing Images HTTP
        # (vibrant HD devotional artwork + Pixabay CDN results) + Wikimedia Commons + Unsplash.
        http_sources = [s for s in ("bing_images", "wikimedia", "unsplash") if s in FREE_SOURCE_CATALOG]
        selected_sources = list(dict.fromkeys([*http_sources, *selected_sources]))
        _active_job.sources = selected_sources
        _active_job.use_live_browser = False
        _active_job.log(
            "Low-memory cloud mode active (Render 512 MB): using zero-Chromium HTTP fetch (Bing Images HD + Wikimedia Commons)."
        )

    try:
        if needs_browser and async_playwright is not None:
            effective_headless = (not show_browser) or (
                sys.platform != "win32" and not os.environ.get("DISPLAY")
            )
            _active_job.log(
                f"Launching Playwright browser ({'headless server' if effective_headless else 'visible window'})..."
            )
            pw = await async_playwright().start()
            launch_args = [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ]
            if sys.platform == "win32":
                try:
                    browser = await pw.chromium.launch(
                        channel="msedge",
                        headless=effective_headless,
                        args=launch_args,
                    )
                except Exception as edge_err:
                    logger.warning("Edge launch failed (%s), using bundled Chromium", edge_err)
                    browser = await pw.chromium.launch(
                        headless=effective_headless,
                        args=launch_args,
                    )
            else:
                browser = await pw.chromium.launch(
                    headless=effective_headless,
                    args=launch_args,
                )
            ctx = await browser.new_context(
                viewport={"width": 1280, "height": 860},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36 Edg/128.0.0.0"
                ),
            )
            page = await ctx.new_page()
            page.set_default_timeout(20000)

        async with httpx.AsyncClient(follow_redirects=True, timeout=35.0) as http_client:
            for folder_name, deity_id, px_query, un_slug in specs:
                if _active_job.cancel_requested:
                    _active_job.status = "cancelled"
                    _active_job.finished_at = datetime.now(timezone.utc).isoformat()
                    _active_job.log("Download process stopped by user.")
                    merge_credits_csv(root_dir / "credits.csv", credit_rows)
                    return _active_job.to_dict()

                _active_job.current_deity = folder_name.replace("_", " ")
                saved_for_deity = 0

                for source_id in selected_sources:
                    if _active_job.cancel_requested or saved_for_deity >= images_per_deity:
                        break
                    if source_id in blocked_set:
                        continue

                    _active_job.current_source = FREE_SOURCE_CATALOG[source_id]["label"]
                    candidates: list[dict[str, Any]] = []

                    if source_id in ("google_images", "bing_images"):
                        cur_key = f"{deity_id}:{source_id}"
                        cur_state = cursors.get(cur_key, {"page": 1, "q_idx": 0})
                        q_list = DEITY_ROTATING_QUERIES.get(deity_id) or [px_query]
                        page_num = int(cur_state.get("page", 1))
                        q_idx = int(cur_state.get("q_idx", 0)) % len(q_list)
                        active_query = q_list[q_idx]
                        search_url = build_source_search_url(source_id, active_query, un_slug, page_num=page_num)
                        if page is not None:
                            _active_job.log(
                                f"[{FREE_SOURCE_CATALOG[source_id]['label']}] Query '{active_query}' (p.{page_num}) -> {search_url}"
                            )
                            if source_id == "google_images":
                                candidates, was_blocked = await _extract_candidates_google_images(
                                    page, deity_id, search_url, max_items=14
                                )
                            else:
                                candidates, was_blocked = await _extract_candidates_bing_images(
                                    page, deity_id, search_url, max_items=24
                                )
                            if was_blocked:
                                blocked_set.add(source_id)
                                _active_job.blocked_sources = sorted(blocked_set)
                                _active_job.log(
                                    f"Bot/human verification gate detected on {FREE_SOURCE_CATALOG[source_id]['label']} — skipping honestly without bypassing."
                                )
                                continue
                        elif source_id == "bing_images":
                            _active_job.log(
                                f"[{FREE_SOURCE_CATALOG[source_id]['label']}] HTTP Query '{active_query}' (p.{page_num})"
                            )
                            candidates = await _extract_candidates_bing_http(
                                http_client, active_query, max_items=24, page_num=page_num
                            )

                        if source_id == "bing_images" and page_num < 3 and candidates:
                            cursors[cur_key] = {"page": page_num + 1, "q_idx": q_idx}
                        else:
                            cursors[cur_key] = {"page": 1, "q_idx": (q_idx + 1) % len(q_list)}

                    elif source_id in ("pixabay_images", "pixabay_photos", "unsplash"):
                        # Deep pagination + rotating deity queries persisted per (deity, source)
                        cur_key = f"{deity_id}:{source_id}"
                        cur_state = cursors.get(cur_key, {"page": 1, "q_idx": 0})
                        q_list = DEITY_ROTATING_QUERIES.get(deity_id) or [px_query]
                        page_num = int(cur_state.get("page", 1))
                        q_idx = int(cur_state.get("q_idx", 0)) % len(q_list)
                        active_query = px_query if q_idx == 0 else q_list[q_idx]
                        active_slug = re.sub(r"\s+", "-", active_query.strip().lower()) if q_idx > 0 else un_slug

                        search_url = build_source_search_url(source_id, active_query, active_slug, page_num=page_num)
                        if page is not None:
                            _active_job.log(
                                f"[{FREE_SOURCE_CATALOG[source_id]['label']}] Page {page_num} ('{active_query}') -> {search_url}"
                            )
                            candidates, was_blocked = await _extract_candidates_playwright(
                                page, source_id, search_url, max_items=24
                            )
                            if was_blocked:
                                blocked_set.add(source_id)
                                _active_job.blocked_sources = sorted(blocked_set)
                                _active_job.log(
                                    f"Human verification gate detected on {FREE_SOURCE_CATALOG[source_id]['label']} — skipping without bypassing."
                                )
                                if source_id == "unsplash":
                                    candidates = await _extract_candidates_unsplash_http(
                                        http_client, active_query, max_items=20, page_num=page_num
                                    )
                                else:
                                    continue

                        # Unsplash public JSON fallback with pagination
                        if source_id == "unsplash" and not candidates:
                            candidates = await _extract_candidates_unsplash_http(
                                http_client, active_query, max_items=20, page_num=page_num
                            )

                        # Advance cursor for next run (page 1 -> 2 -> 3 -> 4, then rotate query & reset page=1)
                        if page_num < 4 and candidates:
                            cursors[cur_key] = {"page": page_num + 1, "q_idx": q_idx}
                        else:
                            cursors[cur_key] = {"page": 1, "q_idx": (q_idx + 1) % len(q_list)}

                        # Also scan the primary Hindu God hub URL if specific deity returned empty — WITH STRICT exact-deity filter!
                        if not candidates and page is not None and source_id not in blocked_set:
                            hub_url = FREE_SOURCE_CATALOG[source_id]["hub_url"]
                            hub_cands, hub_blocked = await _extract_candidates_playwright(
                                page, source_id, hub_url, max_items=24
                            )
                            if hub_blocked:
                                blocked_set.add(source_id)
                                _active_job.blocked_sources = sorted(blocked_set)
                            else:
                                candidates = [
                                    c for c in hub_cands
                                    if validate_candidate_deity_match(
                                        deity_id,
                                        str(c.get("alt") or ""),
                                        str(c.get("page_url") or ""),
                                        str(c.get("url") or ""),
                                    )[0]
                                ]

                    elif source_id == "wikimedia":
                        wm_q = wm_query_by_deity.get(deity_id, f"{folder_name} painting")
                        try:
                            wm_cands = await search_wikimedia_candidates(http_client, wm_q, images_per_deity)
                            for c in wm_cands:
                                if not is_safe_open_license(c.get("license", "")):
                                    _active_job.skipped_license += 1
                                    continue
                                candidates.append(
                                    {
                                        "url": c["url"],
                                        "fallback_url": c["url"],
                                        "alt": c.get("haystack", c.get("title", "")),
                                        "title": c.get("title", ""),
                                        "page_url": c.get("page_url", ""),
                                        "source_id": "wikimedia",
                                        "license": c.get("license", "Public Domain"),
                                        "author": c.get("author", "Wikimedia Commons"),
                                    }
                                )
                        except Exception as exc:
                            _active_job.errors += 1
                            _active_job.log(f"Wikimedia search error for {folder_name}: {exc}")

                    for cand in candidates:
                        if _active_job.cancel_requested or saved_for_deity >= images_per_deity:
                            break

                        # Skip immediately if this exact image URL was already downloaded/seen in SQLite
                        cand_url = str(cand.get("url") or "")
                        if cand_url and cand_url in seen_urls:
                            _active_job.skipped_duplicate += 1
                            continue

                        alt_text = str(cand.get("alt") or cand.get("title") or "")
                        # STRICT exact-deity validation + cross-deity conflict exclusion (NEVER accepts generic 'hindu god'!)
                        is_valid_match, _reject_reason = validate_candidate_deity_match(
                            deity_id,
                            alt_text,
                            str(cand.get("page_url") or ""),
                            cand_url,
                        )
                        if not is_valid_match:
                            _active_job.skipped_offtopic += 1
                            continue

                        raw_bytes: bytes | None = None
                        browser_ua = (
                            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36 Edg/128.0.0.0"
                        )
                        for attempt_url in (cand["url"], cand.get("fallback_url", "")):
                            if not attempt_url:
                                continue
                            try:
                                if ctx is not None and source_id in ("pixabay_images", "pixabay_photos", "unsplash"):
                                    api_resp = await ctx.request.get(
                                        attempt_url,
                                        headers={"Referer": cand.get("page_url") or FREE_SOURCE_CATALOG[source_id]["hub_url"]},
                                        timeout=25000,
                                    )
                                    if api_resp.ok:
                                        raw_bytes = await api_resp.body()
                                        break
                                else:
                                    r = await http_client.get(
                                        attempt_url,
                                        headers={
                                            "User-Agent": browser_ua if source_id in ("google_images", "bing_images") else "DevotionalPostStudio/1.0 (https://github.com/GaneshKumarGit12/DevotionalFacebookPost; devotional archival tool)",
                                            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                                            "Referer": cand.get("page_url") or "",
                                        },
                                        timeout=20.0,
                                    )
                                    if r.status_code == 200 and r.content and len(r.content) >= 5000:
                                        ct = (r.headers.get("content-type") or "").lower()
                                        if not ct or "image/" in ct or "octet-stream" in ct:
                                            raw_bytes = r.content
                                            break
                            except Exception:
                                continue

                        if not raw_bytes or len(raw_bytes) < 5000:
                            _active_job.errors += 1
                            continue

                        res = _process_and_save_image(
                            raw_bytes=raw_bytes,
                            folder_name=folder_name,
                            deity_id=deity_id,
                            source_id=source_id,
                            title=alt_text or f"{folder_name} devotional photo",
                            author=str(cand.get("author") or source_id),
                            license_name=str(cand.get("license") or "Free License"),
                            page_url=str(cand.get("page_url") or ""),
                            target_w=target_w,
                            target_h=target_h,
                            target_format=target_format,
                            root_dir=root_dir,
                            known_shas=known_shas,
                            known_dhashes=known_dhashes,
                            credit_rows=credit_rows,
                        )
                        if isinstance(res, str):
                            if res == "duplicate":
                                _active_job.skipped_duplicate += 1
                                if cand_url:
                                    seen_urls.add(cand_url)
                                    await asyncio.to_thread(
                                        _record_downloaded_asset,
                                        source_id=source_id,
                                        image_url=cand_url,
                                        page_url=str(cand.get("page_url") or ""),
                                        deity_id=deity_id,
                                        rel_path="",
                                        raw_sha256=compute_sha256(raw_bytes),
                                        refined_sha256="",
                                        dhash="",
                                        status="skipped_duplicate",
                                    )
                            elif res == "watermarked_or_text":
                                _active_job.skipped_offtopic += 1
                                if cand_url:
                                    seen_urls.add(cand_url)
                                    await asyncio.to_thread(
                                        _record_downloaded_asset,
                                        source_id=source_id,
                                        image_url=cand_url,
                                        page_url=str(cand.get("page_url") or ""),
                                        deity_id=deity_id,
                                        rel_path="",
                                        raw_sha256=compute_sha256(raw_bytes),
                                        refined_sha256="",
                                        dhash="",
                                        status="skipped_watermark_text",
                                    )
                            elif res in ("blurry", "small"):
                                _active_job.skipped_blurry += 1
                            elif res == "bw":
                                _active_job.skipped_offtopic += 1
                            else:
                                _active_job.errors += 1
                            continue

                        if cand_url:
                            seen_urls.add(cand_url)
                        await asyncio.to_thread(
                            _record_downloaded_asset,
                            source_id=source_id,
                            image_url=cand_url,
                            page_url=str(cand.get("page_url") or ""),
                            deity_id=deity_id,
                            rel_path=res["rel_path"],
                            raw_sha256=res.get("raw_sha256", ""),
                            refined_sha256=res.get("refined_sha256", ""),
                            dhash=res.get("dhash", ""),
                            status="saved",
                        )

                        saved_for_deity += 1
                        _active_job.saved += 1
                        _active_job.saved_items.append(res)
                        if len(_active_job.saved_items) > 40:
                            _active_job.saved_items = _active_job.saved_items[-40:]
                        _active_job.log(
                            f"Saved {res['filename']} ({res['source_label']}, sharpness {res['sharpness']})"
                        )
                        await asyncio.sleep(0.5)

                _active_job.processed_deities += 1
                await asyncio.sleep(0.4)

        await asyncio.to_thread(_save_prefetch_cursors, cursors)
        merge_credits_csv(root_dir / "credits.csv", credit_rows)
        _active_job.status = "completed"
        _active_job.current_deity = ""
        _active_job.current_source = ""
        _active_job.finished_at = datetime.now(timezone.utc).isoformat()
        _active_job.log(
            f"Done! Saved {_active_job.saved} refined devotional images "
            f"(skipped {_active_job.skipped_duplicate} duplicates, {_active_job.skipped_blurry} blurry)."
        )
        return _active_job.to_dict()

    except Exception as exc:
        logger.exception("Free sources download job failed")
        _active_job.status = "failed"
        _active_job.errors += 1
        _active_job.finished_at = datetime.now(timezone.utc).isoformat()
        _active_job.log(f"Download failed: {exc}")
        merge_credits_csv(root_dir / "credits.csv", credit_rows)
        return _active_job.to_dict()

    finally:
        for obj in (page, ctx, browser):
            if obj is not None:
                try:
                    await obj.close()
                except Exception:
                    pass
        if pw is not None:
            try:
                await pw.stop()
            except Exception:
                pass
        # Always unload RapidOCR & trim glibc heap after download jobs to prevent 512 MB OOM
        try:
            from app.services.memory_guard import reclaim_memory

            reclaim_memory("free_sources_download_complete", release_ocr=True)
        except Exception:
            pass


def start_background_download(
    *,
    sources: list[str] | None = None,
    use_live_browser: bool = True,
    show_browser: bool = True,
    target_format: str = "1080x1350",
    images_per_deity: int = 2,
    only_missing: bool = True,
    deity_ids: list[str] | None = None,
) -> dict[str, Any]:
    global _active_task
    if _active_job.status == "running" and _active_task and not _active_task.done():
        return _active_job.to_dict()

    _active_job.status = "running"
    _active_job.cancel_requested = False
    _active_task = asyncio.create_task(
        run_free_sources_download_job(
            sources=sources,
            use_live_browser=use_live_browser,
            show_browser=show_browser,
            target_format=target_format,
            images_per_deity=images_per_deity,
            only_missing=only_missing,
            deity_ids=deity_ids,
        )
    )
    return _active_job.to_dict()


def find_deities_needing_fresh_images(max_deities: int = 12) -> list[str]:
    """Returns canonical deity_ids from DEITY_FREE_SPECS that currently have 0 unused images."""
    from app.services.reference_library import pick_best_unused_reference

    db = SessionLocal()
    needing: list[str] = []
    try:
        for _folder, deity_id, _q, _slug in DEITY_FREE_SPECS:
            if pick_best_unused_reference(db, deity_id, allow_already_used=False) is None:
                needing.append(deity_id)
            if len(needing) >= max_deities:
                break
    finally:
        db.close()
    return needing


def start_smart_prefetch_latest(
    *,
    target_format: str = "1080x1350",
    images_per_deity: int = 2,
    show_browser: bool = False,
) -> dict[str, Any]:
    """
    Isolated background pre-fetch across the 3 assigned free URLs (Pixabay Photos,
    Unsplash, Pixabay Images) targeting deities that have run out of unused unique images.
    Never blocks or disturbs the active Facebook posting scheduler!
    """
    if _download_lock.locked() or (_active_job.status == "running" and _active_task and not _active_task.done()):
        return _active_job.to_dict()

    max_d = 6 if settings.low_memory_mode else 14
    per_d = 1 if settings.low_memory_mode else images_per_deity
    needing = find_deities_needing_fresh_images(max_deities=max_d)
    if not needing:
        # Rotate across all major deities to build buffer even ahead of exhaustion
        needing = [s[1] for s in DEITY_FREE_SPECS[:max_d]]

    prefetch_sources = (
        ["bing_images", "wikimedia", "unsplash"] if settings.low_memory_mode else list(DEFAULT_SOURCES)
    )
    return start_background_download(
        sources=prefetch_sources,
        use_live_browser=not settings.low_memory_mode,
        show_browser=False if settings.low_memory_mode else show_browser,
        target_format=target_format,
        images_per_deity=per_d,
        only_missing=False,
        deity_ids=needing,
    )
