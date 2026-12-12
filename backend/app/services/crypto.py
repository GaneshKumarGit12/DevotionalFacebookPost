from __future__ import annotations

from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken

from app.config import BACKEND_DIR, settings

_KEY_FILE = BACKEND_DIR / ".fernet.key"
_cached_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    global _cached_fernet
    if _cached_fernet is not None:
        return _cached_fernet

    raw_key = (settings.fernet_key or "").strip()
    if raw_key:
        key_bytes = raw_key.encode("utf-8")
    elif _KEY_FILE.exists():
        key_bytes = _KEY_FILE.read_text(encoding="utf-8").strip().encode("utf-8")
    else:
        key_bytes = Fernet.generate_key()
        _KEY_FILE.write_text(key_bytes.decode("utf-8"), encoding="utf-8")

    _cached_fernet = Fernet(key_bytes)
    return _cached_fernet


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return ""
