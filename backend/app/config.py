from __future__ import annotations

import os
from pathlib import Path
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
MEDIA_DIR = BACKEND_DIR / "media"
GENERATED_DIR = MEDIA_DIR / "generated"
LIBRARY_DIR = MEDIA_DIR / "library"
TEMP_REF_DIR = MEDIA_DIR / "tmp_refs"
FRAMES_DIR = MEDIA_DIR / "frames"
FONTS_DIR = MEDIA_DIR / "fonts"
SCREENSHOTS_DIR = MEDIA_DIR / "screenshots"
DATA_DIR = Path(__file__).resolve().parent / "data"

for _d in (GENERATED_DIR, LIBRARY_DIR, TEMP_REF_DIR, FRAMES_DIR, FONTS_DIR, SCREENSHOTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'devotional.db').as_posix()}"

    # Image providers
    hf_token: str = ""
    horde_key: str = "0000000000"
    pollinations_api_key: str = ""
    local_sd_url: str = "http://127.0.0.1:7860"

    # Optional LLMs
    gemini_api_key: str = ""
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"

    # Security
    fernet_key: str = ""

    # Facebook Graph API
    fb_graph_version: str = "v21.0"

    # Facebook Browser Automation (local persistent Edge profile — override in .env)
    fb_browser_session_dir: str = str(PROJECT_ROOT / "user_data" / "automation_session")
    fb_default_page_name: str = "My Devotional Page"
    fb_default_page_url: str = "https://www.facebook.com/"

    # Private Facebook credentials (loaded strictly from .env, never serialized or logged)
    facebook_account: SecretStr = SecretStr("")
    facebook_username: SecretStr = SecretStr("")
    facebook_password: SecretStr = SecretStr("")

    # Server-Side Temporary Reference Images Directory (no local E:\ drive dependency)
    devotional_ref_dir: str = str(TEMP_REF_DIR)
    # Automatically remove temporary downloaded & generated images after a verified Facebook publish
    # (permanent cryptographic + perceptual dedupe fingerprints remain in SQLite)
    ephemeral_media_cleanup: bool = True
    # Low-memory mode (auto-enabled on Render 512 MB instances): disables headless Chromium in
    # background pre-fetch, caps ONNX/OCR threads to 1, and auto-unloads OCR + trims heap after jobs.
    low_memory_mode: bool = (
        os.environ.get("RENDER", "").lower() == "true"
        or os.environ.get("LOW_MEMORY_MODE", "").lower() == "true"
    )
    # On 512 MB cloud containers, loading RapidOCR ONNX Runtime C++ arenas inside Uvicorn
    # can push RSS past 512 MB; disable in-process ONNX by default in low_memory_mode
    # (visual corner-logo, frame-mockup, and URL/license watermark guards remain active).
    enable_ocr_in_low_memory: bool = False

    # Server
    backend_port: int = 8000
    cors_allowed_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:8000,http://127.0.0.1:8000,"
        "https://ganeshkumargit12.github.io"
    )

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    def resolve_fb_session_dir(self) -> Path:
        configured = Path(self.fb_browser_session_dir)
        if configured.exists():
            return configured
        local_dir = PROJECT_ROOT / "user_data" / "automation_session"
        local_dir.mkdir(parents=True, exist_ok=True)
        return local_dir


settings = Settings()
