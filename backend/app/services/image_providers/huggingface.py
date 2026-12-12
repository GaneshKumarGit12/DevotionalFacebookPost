from __future__ import annotations

from typing import Any
import httpx

from app.config import settings
from app.services.image_providers.base import ImageProvider


class HuggingFaceProvider(ImageProvider):
    name = "huggingface"
    MODEL_URL = "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell"

    async def generate(
        self,
        prompt: str,
        negative: str,
        width: int,
        height: int,
        seed: int,
        **meta: Any,
    ) -> bytes:
        token = (settings.hf_token or "").strip()
        if not token:
            raise RuntimeError("HF_TOKEN not configured")

        payload = {
            "inputs": prompt,
            "parameters": {
                "width": min(width, 1024),
                "height": min(height, 1024),
                "seed": seed,
            },
        }
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "image/png",
        }
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(self.MODEL_URL, headers=headers, json=payload)
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").lower()
            if not ctype.startswith("image/"):
                raise RuntimeError(f"Unexpected response type: {ctype}")
            return resp.content

    async def is_available(self) -> tuple[bool, str]:
        if (settings.hf_token or "").strip():
            return True, "FLUX.1-schnell • Token configured"
        return False, "Set HF_TOKEN in .env (free tier)"
