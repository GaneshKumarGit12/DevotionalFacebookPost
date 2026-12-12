from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

logger = logging.getLogger(__name__)


class ImageProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        negative: str,
        width: int,
        height: int,
        seed: int,
        **meta: Any,
    ) -> bytes:
        ...

    async def is_available(self) -> tuple[bool, str]:
        return True, "Ready"


async def generate_with_fallback(
    providers: list[ImageProvider],
    *,
    prompt: str,
    negative: str,
    width: int,
    height: int,
    seed: int,
    **meta: Any,
) -> tuple[str, bytes]:
    errors: list[str] = []
    for provider in providers:
        try:
            data = await provider.generate(
                prompt=prompt,
                negative=negative,
                width=width,
                height=height,
                seed=seed,
                **meta,
            )
            if data and len(data) > 2048:
                return provider.name, data
            errors.append(f"{provider.name}: empty or tiny image response")
        except Exception as exc:
            logger.warning("Image provider '%s' failed: %s", provider.name, exc)
            errors.append(f"{provider.name}: {exc}")

    raise RuntimeError("All image providers failed: " + " | ".join(errors))
