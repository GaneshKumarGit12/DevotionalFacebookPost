from __future__ import annotations

from app.services.image_providers.base import ImageProvider, generate_with_fallback
from app.services.image_providers.curated_library import CuratedLibraryProvider
from app.services.image_providers.pollinations import PollinationsProvider
from app.services.image_providers.huggingface import HuggingFaceProvider
from app.services.image_providers.horde import StableHordeProvider
from app.services.image_providers.local_sd import LocalSDProvider
from app.services.image_providers.fallback_art import CuratedFallbackProvider

__all__ = [
    "ImageProvider",
    "generate_with_fallback",
    "CuratedLibraryProvider",
    "PollinationsProvider",
    "HuggingFaceProvider",
    "StableHordeProvider",
    "LocalSDProvider",
    "CuratedFallbackProvider",
]
