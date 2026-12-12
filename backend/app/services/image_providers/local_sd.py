from __future__ import annotations

import base64
from typing import Any
import httpx

from app.config import settings
from app.services.image_providers.base import ImageProvider


class LocalSDProvider(ImageProvider):
    name = "local_sd"

    async def generate(
        self,
        prompt: str,
        negative: str,
        width: int,
        height: int,
        seed: int,
        **meta: Any,
    ) -> bytes:
        base = (settings.local_sd_url or "").strip().rstrip("/")
        if not base:
            raise RuntimeError("LOCAL_SD_URL not configured")
        payload = {
            "prompt": prompt,
            "negative_prompt": negative,
            "width": min(width, 1024),
            "height": min(height, 1024),
            "steps": 24,
            "seed": seed,
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{base}/sdapi/v1/txt2img", json=payload)
            resp.raise_for_status()
            images = resp.json().get("images") or []
            if not images:
                raise RuntimeError("Local SD returned no images")
            return base64.b64decode(images[0].split(",", 1)[-1])

    async def is_available(self) -> tuple[bool, str]:
        base = (settings.local_sd_url or "").strip().rstrip("/")
        if not base:
            return False, "Not configured"
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(f"{base}/sdapi/v1/sd-models")
                if r.status_code == 200:
                    return True, f"Online at {base}"
        except Exception:
            pass
        return False, f"Offline ({base})"
