from __future__ import annotations

from typing import Any
from app.services.image_providers.base import ImageProvider
from app.services.reference_library import (
    load_reference_bytes_clean,
    pick_best_unused_reference,
    scan_all_references,
)


class CuratedLibraryProvider(ImageProvider):
    """
    Priority #1 provider selecting the highest-quality, unused authentic Bharat
    devotional reference image from backend/media/library/{deity_id}/ AND
    E:\\DevotionalImages (while checking ContentLedger to avoid duplicates).
    """

    name = "curated_library"

    async def generate(
        self,
        prompt: str,
        negative: str,
        width: int,
        height: int,
        seed: int,
        **meta: Any,
    ) -> bytes:
        if meta.get("skip_library"):
            raise RuntimeError("Skipping curated/reference library for fresh AI generation")
        deity_id = str(meta.get("deity_id") or "").strip()
        if not deity_id:
            raise RuntimeError("No deity_id provided")

        db = meta.get("db")
        allow_used = bool(meta.get("allow_used_reference", False))
        best = pick_best_unused_reference(db, deity_id, allow_already_used=allow_used)
        if best is None:
            raise RuntimeError(f"No unused reference images left for {deity_id}")

        return load_reference_bytes_clean(best)

    async def is_available(self) -> tuple[bool, str]:
        refs = scan_all_references()
        ext_count = sum(1 for r in refs if r.source == "external_ref")
        loc_count = sum(1 for r in refs if r.source == "curated_library")
        if refs:
            return True, f"{len(refs)} Bharat references ({ext_count} server temp, {loc_count} curated library)"
        return True, "Server-side online sources (Bing, Google, Pixabay, Unsplash) + curated library"
