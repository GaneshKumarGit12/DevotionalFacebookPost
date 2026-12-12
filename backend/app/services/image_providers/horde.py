from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
import httpx

from app.config import settings
from app.services.image_providers.base import ImageProvider

logger = logging.getLogger(__name__)
_horde_cooldown_until: float = 0.0


class StableHordeProvider(ImageProvider):
    name = "stable_horde"
    BASE_URL = "https://aihorde.net/api/v2"

    async def generate(
        self,
        prompt: str,
        negative: str,
        width: int,
        height: int,
        seed: int,
        **meta: Any,
    ) -> bytes:
        global _horde_cooldown_until
        api_key = (settings.horde_key or "0000000000").strip()
        if time.monotonic() < _horde_cooldown_until:
            raise RuntimeError("AI Horde paused after HTTP 401/403 (set free HORDE_KEY from aihorde.net/register)")

        # AI Horde prefers multiples of 64, <= 768 for anonymous free workers
        w = max(512, min(768, (width // 64) * 64))
        h = max(512, min(768, (height // 64) * 64))

        headers = {
            "apikey": api_key,
            "Client-Agent": "DevotionalPostStudio:1.0:https://github.com/GaneshKumarGit12/DevotionalFacebookPost",
        }
        payload = {
            "prompt": f"{prompt} ### {negative}",
            "params": {
                "width": w,
                "height": h,
                "steps": 20,
                "seed": str(seed),
                "n": 1,
            },
            "nsfw": False,
            "censor_nsfw": True,
            "r2": True,
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            sub = await client.post(f"{self.BASE_URL}/generate/async", headers=headers, json=payload)
            if sub.status_code in (401, 403):
                _horde_cooldown_until = time.monotonic() + 1800
                logger.info("AI Horde returned HTTP %s; pausing for 30m (set free HORDE_KEY from aihorde.net).", sub.status_code)
            sub.raise_for_status()
            job_id = sub.json().get("id")
            if not job_id:
                raise RuntimeError("No Stable Horde job ID returned")

            # Bounded wait so free crowd GPUs can finish generating authentic deity art
            for _ in range(18):
                await asyncio.sleep(2.5)
                chk = await client.get(f"{self.BASE_URL}/generate/check/{job_id}", headers=headers)
                chk.raise_for_status()
                state = chk.json()
                if state.get("done"):
                    break
                if state.get("faulted"):
                    raise RuntimeError("Stable Horde job faulted")
                if state.get("wait_time", 0) > 120:
                    raise RuntimeError("Stable Horde queue wait too long (>120s)")
            else:
                raise RuntimeError("Stable Horde timed out")

            st = await client.get(f"{self.BASE_URL}/generate/status/{job_id}", headers=headers)
            st.raise_for_status()
            gens = st.json().get("generations") or []
            if not gens:
                raise RuntimeError("No generations returned")
            img_url = gens[0].get("img")
            if not img_url or not str(img_url).startswith("http"):
                raise RuntimeError("Unexpected Stable Horde image payload")
            img_resp = await client.get(img_url)
            img_resp.raise_for_status()
            return img_resp.content

    async def is_available(self) -> tuple[bool, str]:
        key = (settings.horde_key or "").strip()
        if key and key != "0000000000":
            return True, "Free Crowd GPUs • Custom key"
        return True, "Free Crowd GPUs • Anonymous queue"
