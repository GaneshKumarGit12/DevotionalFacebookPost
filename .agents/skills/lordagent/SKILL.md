---
name: lordagent
description: >-
  All-in-one full-stack master skill for LordAgent and Devotional Post Studio
  (C:\DevotionalFacebookpostTool) covering UI (React 19 + Tailwind white & sky-blue theme),
  Backend (FastAPI + Pillow + APScheduler + Playwright/Graph API), Database (SQLite WAL +
  SQLAlchemy 2.x), Business Logic (52+ Indian deities, 13 languages, respectful rules,
  Facebook Page automation), and System Architecture. Activate whenever the user
  invokes /lordagent or asks to update, extend, debug, or architect any layer of Devotional Post Studio.
---

# LordAgent — Complete Full-Stack Master Runbook

`LordAgent` is the unified full-stack engineer & architect for **Devotional Post Studio** (`C:\DevotionalFacebookpostTool`). Use this specification to make coordinated, verified updates across **UI + Backend + DB + Business Logic + Architecture** in a single seamless workflow.

---

## 1. Architecture Overview

```text
C:\DevotionalFacebookpostTool\
├── Devotional.md                   # Original product specification
├── README.md                       # Setup & operations guide
├── .env.example                    # Environment template (no secrets committed)
├── OPEN_FACEBOOK_IN_EDGE.bat       # Launches Edge with persistent FB session profile
├── START_DEVOTIONAL_STUDIO.bat     # Starts FastAPI (:8000) + Vite dev (:5173)
├── backend/
│   ├── pyproject.toml              # Python deps & pytest pythonpath
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py                 # FastAPI app, lifespan seeding, APScheduler, /media & static dist
│   │   ├── config.py               # Pydantic Settings + persistent Edge session resolver
│   │   ├── db.py                   # SQLAlchemy 2.x + SQLite WAL + PRAGMA foreign_keys=ON
│   │   ├── models.py               # Deity, Occasion, Generation, FbPage, Post, Template, Setting
│   │   ├── schemas.py              # Pydantic v2 request/response schemas
│   │   ├── seed.py                 # Idempotent seeding for deities, occasions, templates, default FB page
│   │   ├── data/                   # deities.json (52+), occasions.json (26+), templates.json (13 langs)
│   │   ├── routers/                # deities.py, generate.py, facebook.py, history.py, batch.py
│   │   └── services/
│   │       ├── crypto.py           # Fernet encryption for Graph API tokens
│   │       ├── prompt_builder.py   # Master devotional prompt, 6 styles, negative prompt, safety filter
│   │       ├── image_providers/    # CuratedLibraryProvider ONLY (real search-sourced images; AI deity generation disabled)
│   │       ├── free_sources_downloader.py # Playwright automated Google Images ("Hindu Deities") & Bing Images ("Hindu Deities 4K") collector + AI-art rejection + 4-layer dedupe
│   │       ├── image_post.py       # Pillow crop/resize, gold temple frame, mantra overlay, watermark
│   │       ├── caption.py          # 13-language template engine + optional Gemini/Ollama LLM
│   │       ├── hashtags.py         # Shuffled balanced hashtag pools (core + deity + occasion + reach)
│   │       ├── facebook_browser.py # Playwright + Edge persistent session publisher
│   │       ├── facebook.py         # Unified publisher (Edge browser automation OR Meta Graph API)
│   │       └── scheduler.py        # APScheduler 30s due-post poller + 7-day weekday auto-planner
│   └── tests/test_api.py           # Pytest API integration suite
└── frontend/
    ├── vite.config.ts              # Proxies /api and /media to http://127.0.0.1:8000
    └── src/
        ├── index.css               # Tailwind v4 + White & Sky-Blue design tokens
        ├── api/client.ts           # Typed REST client
        ├── store/useStudio.ts      # Zustand studio state & toast stack
        ├── components/             # Header, DeityGrid, OptionsPanel, ImagePreview, CaptionEditor, HashtagChips, PostActions, ScheduleModal
        └── pages/                  # Create, History, Schedule, Settings
```

---

## 2. UI Design System (White + Sky-Blue Theme)

Always preserve the clean, serene devotional aesthetic:
- **Canvas**: `#F3F8FD` (soft icy sky-blue background)
- **Cards**: `#FFFFFF`, `1px solid #E2EEF9`, `rounded-2xl` (`.studio-card`)
- **Primary Sky/Royal Blue**: `#0B6BCB` / `#0284C7` (hover `#0859AC`), CTA gradient `from-[#0284C7] via-[#0B6BCB] to-[#1D70D8]`
- **Soft Accents**: `#E8F4FD` (pills & hashtag chips), `#EAF5FF` (selected deity card)
- **Typography**: `Plus Jakarta Sans` for UI + `Noto Serif Devanagari` / `Noto Serif Telugu` (`.font-mantra`) for mantras and regional captions
- **Layout Guard**: Keep Step 1's `Generate Image & Caption` CTA cleanly above the fold on `1280×800` desktop screens.

---

## 3. Database & Schema Rules

- Engine: SQLite with `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;`.
- Tables: `deities`, `occasions`, `generations`, `fb_pages`, `posts`, `templates`, `settings`.
- When adding columns to existing SQLite tables on an already-created `devotional.db`, include safe startup migration logic (`ALTER TABLE ... ADD COLUMN` guarded by `PRAGMA table_info`) or Alembic migration so existing user history and Facebook page configs are preserved.

---

## 4. Business, Respectful Content & Facebook Publishing Rules

1. **Strict Zero AI-Generated Deity Images & Zero Human-Portrait Policy**:
   - **NEVER** use AI image generation (Pollinations, Hugging Face, Stable Horde, Local SD, Midjourney, DALL-E, etc.) for any Hindu deity content. AI deity images appear unnatural, distorted, or disrespectful.
   - **NEVER** select or publish photos of ordinary people, politicians, celebrities, actors, models, influencers, devotees, or non-deity portraits (e.g., human names matching deity names like "Venkateswara Rao" or "Dr. Balaji").
   - Source **only real, authentic, high-quality Hindu Lord/Goddess images** via Playwright automated image search:
     - **Google Images**: Open Google Images via Playwright and search for `"Hindu Deities"` (plus deity-specific sacred queries with negative exclusions `-politician -actor -mla -mp -person -portrait -news -biography`), honestly skipping any CAPTCHA/bot gate without bypassing.
     - **Bing Images**: Open Bing Images via Playwright, automatically enter `"Hindu Deities 4K"` into the Bing Images search box (plus deity-specific sacred 4K queries with negative exclusions), and collect clean high-resolution deity images.
   - Every candidate MUST pass **all 5 automated gates** before download and before Facebook publishing:
     1. Exact deity match **AND** explicit sacred devotional/temple/idol/painting context (`DEVOTIONAL_CONTEXT_PATTERN`) + blocked human/politician/celebrity/surname/news/social domains.
     2. Zero-Text & Zero-Watermark Guard (`watermark_guard.py`) — rejects watermarks, logos, branding, quotes, banners, and promotional overlays.
     3. Authentic Deity Visual Guard (`deity_visual_guard.py`) — rejects ordinary human headshots/studio portraits visually AND via optional Gemini Vision verification before download, auto-approval, and Facebook posting.
     4. Strict 4-layer deduplication & permanent blacklist (`posted_images` + `content_ledger` + `downloaded_assets`) so previously posted or rejected images are never reused.
     5. Full Facebook policy & community standards compliance (`compliance.py`).
2. **Respectful Devotional Guardrails**:
   - Never remove or weaken `DISALLOWED_PATTERNS` or `NEGATIVE_PROMPT` in `backend/app/services/prompt_builder.py`.
   - Keep captions warm, authentic, timeless (no Day/Date/Time), and respectful — never make guaranteed miracle claims.
3. **Windows Indic Font Rendering**:
   - In Pillow (`fallback_art.py`, `image_post.py`), always prioritize `Nirmala.ttc` (Windows 11 TrueType Collection, index 0 regular / 1 bold) so Devanagari (`ॐ`), Telugu, Tamil, and Kannada glyphs never render as tofu boxes.
4. **Dual Facebook Publishing**:
   - **Edge Browser Automation**: Uses the persistent Edge profile configured in `.env` (`FB_BROWSER_SESSION_DIR`, defaulting to `./user_data/automation_session`, never committed to Git). Uses `page.keyboard.insert_text()` line-by-line with `Shift+Enter` so Telugu/Hindi/emoji text never drops characters.
   - **Graph API**: Encrypts all Page Access Tokens with Fernet (`services/crypto.py`); never return plaintext tokens in API responses or logs.

---

## 5. Mandatory Verification & Production Deployment Protocol

After ANY edit to code, schema, business logic, or UI:
1. **Frontend build**: `cd C:\DevotionalFacebookpostTool\frontend && npm run build` and `npm run build:pages` (must exit 0 with zero TS errors so both `frontend/dist` and GitHub Pages `docs/` + `index.html` stay in sync).
2. **Backend tests**: `cd C:\DevotionalFacebookpostTool\backend && .\.venv\Scripts\pytest.exe -v` (all tests must pass; add tests for new endpoints/features).
3. **Production sync**: Because `backend/app/main.py` serves `frontend/dist` at `http://127.0.0.1:8000`, always run `npm run build` after frontend edits and restart uvicorn if backend Python files changed.
4. **Commit & Push to Production Server (MANDATORY)**:
   - Once everything is completed, commit the changes and push them to the production server (`git push origin main`, which triggers Render production deployment and updates GitHub Pages). Always include this step in the LordAgent workflow whenever committing or deploying changes.
