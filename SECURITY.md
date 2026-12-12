# Security & Credential Hygiene Policy

## Never Commit Secrets or Local Session State

This repository is designed so that **all credentials, tokens, browser cookies, databases, and personal Facebook Page configurations live strictly outside Git**:

| Sensitive Asset | Where It Lives | Protection |
| --- | --- | --- |
| API Keys & Login Credentials (`HF_TOKEN`, `GEMINI_API_KEY`, `FERNET_KEY`, `FACEBOOK_*`) | Local `.env` (copied from `.env.example`) | Ignored by `.gitignore`; loaded via Pydantic `SecretStr` and never logged or serialized |
| Meta Graph API Page Access Tokens | Encrypted in local `devotional.db` (`access_token_enc`) | Encrypted at rest using `cryptography.fernet.Fernet`; UI only receives `has_token: boolean` |
| Auto-generated Fernet Key | `backend/.fernet.key` (if `FERNET_KEY` not set in `.env`) | Ignored by `.gitignore` (`*.key`, `.fernet.key`) |
| Persistent Edge Browser Profile / Cookies | `user_data/` or custom `FB_BROWSER_SESSION_DIR` | Ignored by `.gitignore`; never stored in source control |
| SQLite Database & Proof Screenshots | `backend/*.db*`, `backend/media/screenshots/*` | Ignored by `.gitignore` so logged-in Facebook UI screenshots and history are never published |

## Local Pre-Commit Secret Guard

Enable the repository's built-in pre-commit hook on every machine where you maintain this repo:

```bash
git config core.hooksPath .githooks
```

The hook automatically blocks commits containing:
- `.env` files (anything other than `.env.example`), `*.key`, `*.pem`, `*.db`, `user_data/`, or proof screenshots.
- Common hardcoded secret patterns (Google/Gemini `AIza...`, Meta `EAA...`, Hugging Face `hf_...`, GitHub `ghp_...`, OpenAI `sk-...`, private key headers, or non-empty `FACEBOOK_PASSWORD=...`).

## If a Secret Is Ever Exposed

1. Immediately rotate/revoke the exposed key, token, or password with the provider (Meta, Google, Hugging Face, etc.).
2. Update your local `.env` with the new value.
3. Scrub the secret from Git history (e.g., using `git filter-repo` or BFG Repo-Cleaner) and force-push.
