"""
CLI Wrapper for Devotional Post Studio's Multi-Source Free Wallpaper Service (Playwright Live Browser).
Downloads authentic, free-licensed Indian devotional images from:
  - Pixabay Hindu God Images : https://pixabay.com/images/search/hindu%20god/
  - Pixabay Hindu God Photos : https://pixabay.com/photos/search/hindu-god/
  - Unsplash Hindu Deity     : https://unsplash.com/s/photos/hindu-deity
  - Google & Bing HD Images  : Free unwatermarked Hindu deity artwork (Wiki/Wikipedia excluded)

Saves refined, deduplicated images into E:\\DevotionalImages\\<Deity>\\ with smart Facebook Post/Reel
auto-framing (1080x1350 / 1080x1080 / 1080x1920), anti-blur gating, exact image refinement,
4-layer perceptual deduplication, and non-destructive credits.csv merge.

Run (using project venv):
    backend\\.venv\\Scripts\\python.exe download_devotional_wallpapers.py --format 1080x1350 --per-deity 2
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import init_db  # noqa: E402
from app.services.free_sources_downloader import (  # noqa: E402
    DEFAULT_SOURCES,
    run_free_sources_download_job,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Download refined Bharat devotional wallpapers from Pixabay & Unsplash via Playwright")
    parser.add_argument(
        "--sources",
        nargs="+",
        default=DEFAULT_SOURCES,
        choices=["bing_images", "google_images", "pixabay_images", "pixabay_photos", "unsplash"],
    )
    parser.add_argument("--format", dest="target_format", default="1080x1350", choices=["1080x1350", "1080x1080", "1080x1920"])
    parser.add_argument("--per-deity", type=int, default=2, help="Max new images per deity (default: 2)")
    parser.add_argument("--all", dest="all_deities", action="store_true", help="Download for all 23 deities instead of only missing ones")
    parser.add_argument("--deities", nargs="*", help="Optional specific deity IDs (e.g. hanuman ganesha krishna)")
    parser.add_argument("--headless", action="store_true", help="Run Playwright browser in background instead of visible window")
    args = parser.parse_args()

    init_db()
    result = asyncio.run(
        run_free_sources_download_job(
            sources=args.sources,
            use_live_browser=True,
            show_browser=not args.headless,
            target_format=args.target_format,
            images_per_deity=args.per_deity,
            only_missing=not args.all_deities,
            deity_ids=args.deities,
        )
    )
    print(
        f"\nCompleted ({result['status']}): saved={result['saved']}, "
        f"duplicates_skipped={result['skipped_duplicate']}, "
        f"blurry_rejected={result['skipped_blurry']}, "
        f"blocked_sources={result.get('blocked_sources', [])}"
    )


if __name__ == "__main__":
    main()
