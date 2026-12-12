# 🕉️ Devotional Post Studio (`DevotionalFacebookPost`)

> Select a Deity → generate a serene devotional artwork → auto-write a multi-language caption & viral hashtags → preview, edit, download, schedule, or post directly to your Facebook Page.
>
> **Live Web Studio Preview (GitHub Pages):** [https://ganeshkumargit12.github.io/DevotionalFacebookPost/](https://ganeshkumargit12.github.io/DevotionalFacebookPost/)

---

## ✨ Key Features

- **Serene White & Sky-Blue Studio UI**: Clean 2-step workflow (`Step 1: Select Deity` → `Step 2: Preview & Post`) with `Create`, `History`, `Schedule`, and `Settings` tabs built with React 19, Vite, Tailwind CSS v4, Zustand, and TanStack Query.
- **52+ Indian Deities Catalogue**: Searchable and filterable by category (`Vishnu`, `Shiva`, `Devi`, `Navagraha`, `Hanuman`, `Ganesha`, `Saints`, `Vedic`, and more) with authentic iconography and Sanskrit mantras.
- **Multi-Provider Free Image Pipeline**:
  1. **Pollinations.ai** (FLUX, free, no API key required)
  2. **Hugging Face Inference** (`FLUX.1-schnell`, optional free `HF_TOKEN`)
  3. **Stable Horde** (community GPU pool)
  4. **Local Stable Diffusion** (Automatic1111 WebUI API)
  5. **Curated Reference Library & Offline Studio Art** (guaranteed offline devotional card fallback)
- **Pillow Post-Processing & Quality Guards**:
  - Smart aspect-ratio framing (`1080×1080`, `1080×1350`, `1200×630`, `1080×1920`), optional Gold Temple Frame, Mantra Banner overlay, and Page Watermark.
  - **4-Layer Deduplication Ledger** (SHA-256 + 64-bit dHash/aHash/mirror/center-crop + caption Jaccard similarity) and **RapidOCR Watermark/Text Guard** to ensure every scheduled Facebook post is crisp, original, and watermark-free.
  - **Respectful Devotional Content Guardrails** blocking disrespectful, fantasy, or inappropriate prompts.
- **13-Language Caption & Hashtag Engine**: Telugu, English, Hindi, Tamil, Kannada, Malayalam, Marathi, Bengali, Gujarati, Odia, Punjabi, Tenglish, and Hinglish — powered by offline devotional templates with optional **Gemini** or **Ollama** enhancement.
- **Dual Facebook Page Publishing**:
  - **Persistent Microsoft Edge Automation (Playwright)**: Publishes using a local Edge profile with Unicode-safe line-by-line input and live feed verification.
  - **Meta Graph API**: Optional Page ID + Fernet-encrypted Page Access Token.
- **Batch Review Queue, Overnight IST Drip Scheduler & History Archive**: SQLite WAL persistence, ZIP export, 7-day auto-planner, and live scheduler monitor powered by APScheduler.

---

## 🏗️ Architecture

```text
DevotionalFacebookPost/
├── .env.example                    # Safe environment configuration template (never commit .env!)
├── .githooks/pre-commit            # Local secret & sensitive-file commit guard
├── SECURITY.md                     # Credential hygiene & secret protection policy
├── OPEN_FACEBOOK_IN_EDGE.bat       # Launches Edge with configured persistent FB profile
├── START_DEVOTIONAL_STUDIO.bat     # Starts FastAPI (:8000) + Vite dev (:5173)
├── docker-compose.yml              # Optional containerized backend + frontend setup
├── backend/
│   ├── pyproject.toml              # Python dependencies & pytest configuration
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py                 # FastAPI app, lifespan seeding, APScheduler, /media & dist
│   │   ├── config.py               # Pydantic Settings (SecretStr for credentials)
│   │   ├── db.py                   # SQLAlchemy 2.x + SQLite WAL + safe startup migrations
│   │   ├── models.py               # Deity, Occasion, Generation, FbPage, Post, Ledger, etc.
│   │   ├── routers/                # deities, generate, facebook, history, batch
│   │   └── services/               # prompt_builder, image_providers, caption, dedupe, watermark_guard, facebook, scheduler
│   └── tests/test_api.py           # Pytest integration & safety guard suite
└── frontend/
    └── src/
        ├── api/client.ts           # Typed REST API client
        ├── store/useStudio.ts      # Zustand studio state & toast notifications
        ├── components/             # Header, DeityGrid, OptionsPanel, ImagePreview, CaptionEditor, etc.
        └── pages/                  # Create, History, Schedule, Settings
```

---

## 🚀 Quick Start (Windows / Local Development)

### 1. Clone & Enable Local Secret Guard

```bash
git clone https://github.com/GaneshKumarGit12/DevotionalFacebookPost.git
cd DevotionalFacebookPost
git config core.hooksPath .githooks
```

### 2. Configure Private Environment Variables

Copy `.env.example` to `.env` and fill in your own optional keys and local Facebook Page settings:

```powershell
Copy-Item .env.example .env
```

> **Security Note:** `.env`, `*.db`, `*.key`, `user_data/`, and `backend/media/screenshots/` are strictly excluded via `.gitignore`. Never commit real API keys, access tokens, or login credentials. See [SECURITY.md](SECURITY.md).

### 3. Install Backend & Frontend Dependencies

```powershell
# Backend (Python 3.11+)
cd backend
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\playwright.exe install

# Frontend (Node.js 20+)
cd ..\frontend
npm install
```

### 4. Run the Studio

Double-click **`START_DEVOTIONAL_STUDIO.bat`**, or start both servers manually:

```powershell
# Terminal 1: FastAPI Backend
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000

# Terminal 2: React Frontend
cd frontend
npm run dev
```

Open **`http://localhost:5173`** (or build the frontend with `npm run build` and open **`http://localhost:8000`** for unified production mode).

### 5. Connect Facebook Page

- **Edge Browser Automation**: Run **`OPEN_FACEBOOK_IN_EDGE.bat`** (or click **Open Facebook in Edge** in **Settings**), sign in to Facebook once, verify your Page, and close Edge before posting.
- **Meta Graph API**: Add your Page ID and Long-Lived Page Access Token in **Settings** (encrypted at rest using Fernet).

---

## 🧪 Verification & Testing

```powershell
# Backend integration & safety tests
cd backend
.\.venv\Scripts\pytest.exe -v

# Frontend TypeScript check & production build
cd frontend
npm run build
```

---

## 📄 License

Licensed under the [MIT License](LICENSE).
