from __future__ import annotations

import logging
import urllib.parse
from typing import Any
import httpx

from app.services.image_providers.base import ImageProvider

logger = logging.getLogger(__name__)


class PollinationsProvider(ImageProvider):
    name = "pollinations"

    def _build_compact_prompt(self, prompt: str, meta: dict[str, Any]) -> str:
        deity_name = str(meta.get("deity_name") or "").strip()
        style = str(meta.get("style") or "Traditional Tanjore").strip()
        iconography = str(meta.get("iconography") or "").strip()
        if deity_name:
            compact = (
                f"Authentic traditional Indian Bharat Hindu devotional painting of {deity_name}, "
                f"Raja Ravi Varma and Tanjore temple calendar art style, carved Indian stone temple arch, "
                f"fully dressed in traditional silk robes, ornate gold crown, sacred tilak, jasmine marigold garlands, "
                f"{iconography[:105]}. {style}, brass diyas, serene Indian devotional darshan, no fantasy, no sci-fi, no westernization"
            )
            return compact[:440]
        return prompt[:440]

    async def generate(
        self,
        prompt: str,
        negative: str,
        width: int,
        height: int,
        seed: int,
        **meta: Any,
    ) -> bytes:
        # Keep dimensions fast and reliable for Pollinations (Pillow upscales cleanly to exact FB target)
        scale = min(1.0, 768.0 / max(width, height))
        gen_w = max(512, int((width * scale) // 32) * 32)
        gen_h = max(512, int((height * scale) // 32) * 32)

        compact = self._build_compact_prompt(prompt, meta)
        q = urllib.parse.quote(compact, safe="")
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DevotionalPostStudio/1.0",
            "Accept": "image/jpeg,image/png,image/webp,*/*",
        }

        urls = [
            f"https://image.pollinations.ai/prompt/{q}?width={gen_w}&height={gen_h}&nologo=true&seed={seed}",
            f"https://image.pollinations.ai/prompt/{q}?width={gen_w}&height={gen_h}&model=flux&nologo=true&seed={seed}",
        ]

        last_err: Exception | None = None
        async with httpx.AsyncClient(timeout=35.0, follow_redirects=True) as client:
            for url in urls:
                try:
                    resp = await client.get(url, headers=headers)
                    resp.raise_for_status()
                    ctype = (resp.headers.get("content-type") or "").lower()
                    if ctype.startswith("image/") and len(resp.content) > 5000:
                        return resp.content
                    last_err = RuntimeError(f"Non-image or tiny response: {ctype} ({len(resp.content)} bytes)")
                except httpx.HTTPStatusError as exc:
                    logger.warning("Pollinations HTTP %s (%s)", exc.response.status_code, url[:80])
                    last_err = exc
                    if exc.response.status_code in (401, 402, 403):
                        break
                except Exception as exc:
                    logger.warning("Pollinations attempt failed (%s): %s", url[:80], exc)
                    last_err = exc

        raise RuntimeError(f"Pollinations failed: {last_err}")

    async def is_available(self) -> tuple[bool, str]:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.head("https://image.pollinations.ai")
                if r.status_code < 500:
                    return True, "Free AI Art • No API key required"
        except Exception as exc:
            return False, f"Unreachable ({exc.__class__.__name__})"
        return False, "Service unavailable"
