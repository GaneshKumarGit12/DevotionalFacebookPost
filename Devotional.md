# 🕉️ Devotional Facebook Post Automation Tool

> Select a God / Goddess → auto-generate a beautiful devotional image → auto-write a caption with viral hashtags → preview → post (or schedule) to Facebook.

---

## 1. Goals

| # | Goal |
|---|------|
| 1 | Dropdown/grid selection of **all major Indian deities** (searchable, grouped by category) |
| 2 | Generate a **professional, divine, respectful** devotional image using **free** image tools |
| 3 | Generate a **post caption** (title, message, mantra/shloka, blessing, CTA) + **viral hashtags** |
| 4 | Preview, edit, regenerate, download |
| 5 | One-click **post to Facebook Page** and optional **scheduler** |
| 6 | Keep history in **SQLite** |

---

## 2. Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | **React (latest, 19.x) + Vite (latest)**, TypeScript, Tailwind CSS, shadcn/ui, TanStack Query, Zustand, Framer Motion |
| Backend | **Python 3.12+**, **FastAPI**, Uvicorn, Pydantic v2, SQLAlchemy 2.x, Alembic, httpx, Pillow, APScheduler |
| Database | **SQLite (latest 3.x)** with WAL mode |
| Image (free) | Pollinations.ai (no key) → Hugging Face FLUX.1-schnell (free token) → Stable Horde (free, queue) → Local Stable Diffusion/ComfyUI (offline fallback) |
| Text (free) | Built-in template engine (always works) + optional free LLM: Ollama (local), Google Gemini free tier, Hugging Face Inference |
| Social | Facebook Graph API (Page Access Token) |
| Dev tools | pnpm/npm, uv/pip, ruff, pytest, ESLint, Docker (optional) |

---

## 3. System Architecture

```
┌────────────────────────────┐
│  React + Vite (Frontend)   │
│  Deity picker • Preview    │
│  Editor • History • Schedule│
└─────────────┬──────────────┘
              │ REST / JSON  (+ SSE for progress)
┌─────────────▼──────────────────────────────────────┐
│                FastAPI (Backend)                    │
│ ┌────────────┐ ┌──────────────┐ ┌────────────────┐ │
│ │ Deity API  │ │ Image Service│ │ Caption Service│ │
│ └────────────┘ └──────┬───────┘ └───────┬────────┘ │
│ ┌────────────┐        │ provider chain   │ templates│
│ │ FB Service │  ┌─────▼──────────────┐   │ + LLM    │
│ └─────┬──────┘  │ Pollinations → HF  │   │          │
│       │         │ → Horde → Local SD │   │          │
│ ┌─────▼──────┐  └────────────────────┘ ┌─▼────────┐ │
│ │ Scheduler  │  ┌──────────────────┐   │ Hashtag  │ │
│ │ APScheduler│  │ Pillow Post-proc │   │ Engine   │ │
│ └────────────┘  │ (watermark/frame)│   └──────────┘ │
│                 └──────────────────┘                │
└─────────────┬──────────────────────┬────────────────┘
              │                      │
        ┌─────▼─────┐         ┌──────▼───────┐
        │  SQLite   │         │ /media files │
        └───────────┘         └──────────────┘
                     │
              Facebook Graph API
```

### Request flow
1. User picks deity (+ style, occasion, language, size).
2. `POST /api/generate` → builds prompt from deity iconography data.
3. Image provider chain tries providers in order until one succeeds.
4. Pillow post-processing: resize (1080×1080 / 1200×630 / 1080×1350), optional frame, mantra text overlay, watermark.
5. Caption service builds post text + hashtags.
6. Frontend shows preview → user edits → **Post now** or **Schedule**.
7. FB service uploads photo + caption; result saved in history.

---

## 4. Deity Catalogue (Dropdown Groups)

Store this in `backend/app/data/deities.json` and seed to DB.

### 🔱 Trimurti & Supreme Forms
Lord Brahma • Lord Vishnu • Lord Shiva (Mahadev) • Lord Shiva Family (Shiva–Parvati–Ganesha–Kartikeya) • Adi Shakti

### 🏹 Dashavatara (Vishnu Avatars)
Matsya • Kurma • Varaha • Narasimha • Vamana • Parashurama • **Sri Rama** • **Sri Krishna** • Balarama • Buddha • Kalki

### 🌸 Krishna & Rama Parivar
Sri Krishna (Bal Gopal / Laddu Gopal / Govardhanadhari / Gita Upadesh / Venugopala) • **Sri Radha Rani** • Radha-Krishna • Rukmini • Satyabhama • Meera's Krishna • Sita • Rama Darbar (Rama–Sita–Lakshmana–Hanuman) • Lakshmana • Bharata • Shatrughna

### 🐒 Hanuman
**Sri Hanuman** • Panchamukha Hanuman • Veera Hanuman • Bal Hanuman • Sankat Mochan • Bajrangbali

### 🐘 Ganesha & Kartikeya
Lord Ganesha (Vinayaka, Ganapati) • Siddhi Vinayaka • Lord Kartikeya / Murugan / Subramanya / Skanda • Ayyappa Swamy • Datta (Dattatreya)

### 🌺 Devi (Goddesses)
Goddess Lakshmi • Ashta Lakshmi • Saraswati • Parvati • Durga • Kali • Annapurna • Gayatri • Santoshi Mata • Vaishno Devi • Meenakshi • Kamakshi • Kanaka Durga • Chamundeshwari • Bhavani • Tulja Bhavani • Ambaji • Jagadamba • Lalita Tripura Sundari • Bhuvaneshwari • Chinnamasta • Bagalamukhi • Dhumavati • Tara • Matangi • Kamala • Bhairavi • Mariamman • Yellamma • Renuka Devi • Sheetala Mata • Manasa Devi • Ganga Maa • Yamuna Maa • Tulasi Mata • Bhoomi Devi • Gau Mata • Pochamma • Bonalu Ellamma

### ☀️ Navagraha & Cosmic Devatas
**Surya Dev** • Chandra • Mangala (Kuja) • Budha • Guru (Brihaspati) • Shukra • **Shani Deva** • Rahu • Ketu • **Navagraha (all nine together)**

### ⚡ Vedic Devatas
**Indra Dev** • Agni • Varuna • Vayu • Yama Dharmaraja • Kubera • Soma • Ashwini Kumaras • Ushas • Prithvi • Vishwakarma

### 🌍 Pancha Bhuta (Five Elements)
Prithvi (Earth) • Apas/Jala (Water) • Agni (Fire) • Vayu (Air) • Akasha (Space) • **Pancha Bhuta Combined**

### 🕉️ Shiva Forms
Nataraja • Ardhanarishvara • Dakshinamurthy • Bhairava • Kala Bhairava • Rudra • Neelakanta • Pashupatinath • Kedarnath • Kashi Vishwanath • Somnath • **12 Jyotirlingas** • Veerabhadra • Mallikarjuna

### 🛕 Vishnu Forms & Famous Temples
Venkateswara (Balaji / Tirupati) • Padmanabhaswamy • Jagannath–Balabhadra–Subhadra (Puri) • Ranganatha • Vittala / Panduranga (Pandharpur) • Badrinath • Dwarkadhish • Srinathji • Satyanarayana Swamy • Lakshmi Narasimha • Yadagiri Narasimha • Ahobilam Narasimha

### 🙏 Saints, Gurus & Sacred Beings
**Shirdi Sai Baba** • Sri Satya Sai Baba • Raghavendra Swamy • Guru Nanak (optional) • Adi Shankaracharya • Ramana Maharshi • Swami Vivekananda • Ramakrishna Paramahamsa • Chaitanya Mahaprabhu • Tukaram • Kabir • Sri Venkateshwara Bhakta Prahlada • Hanuman Chalisa Tulsidas

### 🐍 Other Sacred Forms
Nagadevata / Subramanya Naga • Garuda • Nandi • Shesha Naga • Kamadhenu • Tulsi Vivah • Rudraksha Mala • Om / Swastika Symbolic • Gayatri Mantra Art

### 🕯️ Festival / Occasion Presets (optional second dropdown)
Daily Good Morning • Monday (Shiva) • Tuesday (Hanuman) • Wednesday (Ganesha/Vishnu) • Thursday (Guru/Sai/Vishnu) • Friday (Lakshmi/Devi) • Saturday (Shani/Venkateswara) • Sunday (Surya) • Ekadashi • Pradosham • Sankashti Chaturthi • Purnima • Amavasya • Maha Shivaratri • Ugadi • Sri Rama Navami • Hanuman Jayanti • Akshaya Tritiya • Raksha Bandhan • Krishna Janmashtami • Ganesh Chaturthi • Vinayaka Chavithi • Onam • Navaratri / Dasara / Bathukamma • Diwali / Lakshmi Puja • Karthika Masam • Vaikunta Ekadashi • Makar Sankranti / Pongal • Sankranti • Vasant Panchami • Holi • Guru Purnima • Ratha Saptami • Bonalu • Thaipusam • Skanda Shashti • Ayyappa Mandala Deeksha • Karwa Chauth

---

## 5. Free Image Generation Strategy

### 5.1 Provider chain (automatic fallback)

| Priority | Provider | Cost | API Key | Notes |
|---|---|---|---|---|
| 1 | **Pollinations.ai** | Free | None | `https://image.pollinations.ai/prompt/{prompt}?width=1024&height=1024&model=flux&nologo=true&seed=N` — simplest, great default |
| 2 | **Hugging Face Inference** (FLUX.1-schnell / SDXL) | Free tier | Free HF token | Good quality, rate-limited |
| 3 | **Stable Horde (AI Horde)** | Free | Anonymous key `0000000000` or free account | Crowd GPUs, may queue |
| 4 | **Local Stable Diffusion** (diffusers / ComfyUI / Automatic1111 API) | Free | None | Needs GPU; best for privacy and unlimited use |
| 5 | **Curated static library** | Free | None | Pre-downloaded licensed / public-domain art in `/media/library/{deity}/` as last resort |

> Check each provider's current terms for commercial use before publishing at scale.

### 5.2 Prompt builder

Each deity record carries structured iconography so that results are accurate and respectful:

```json
{
  "id": "hanuman",
  "name": "Sri Hanuman",
  "category": "Hanuman",
  "iconography": "muscular devotee with orange-saffron skin glow, golden mace (gada), Sri Rama name on chest, red-orange kumkum tilak, joined palms or lifting Sanjeevani mountain",
  "palette": "saffron, deep orange, gold, sunrise sky",
  "mantra": "ॐ श्री हनुमते नमः",
  "day": "Tuesday, Saturday",
  "keywords": ["bajrangbali", "sankatmochan", "jaibajrangbali"]
}
```

**Master prompt template**

```
Divine devotional portrait of {name}, {iconography}.
Traditional Indian temple art meets modern digital painting, ultra detailed, 
serene compassionate expression, glowing golden halo (prabhavali), 
{palette} color palette, soft divine rays of light, lotus flowers, 
oil lamps (diyas), marigold garlands, sacred temple background, 
cinematic lighting, 8k, sharp focus, symmetrical composition, 
professional devotional wallpaper, respectful, auspicious
```

**Negative prompt** (for providers that support it)
```
distorted face, extra limbs, extra fingers, deformed, blurry, low quality, 
text, watermark, logo, nsfw, scary, demonic, caricature, cartoon mockery, 
disrespectful, modern clothing, bad anatomy, cropped
```

**Style presets (user selectable)**

| Style | Prompt add-on |
|---|---|
| Traditional Tanjore | `Tanjore painting style, gold foil, rich jewels` |
| Raja Ravi Varma | `classical Raja Ravi Varma oil painting style` |
| Modern Digital Art | `cinematic digital art, vibrant glow` |
| Temple Murti | `granite/gold idol in sanctum, abhishekam, flowers` |
| Pichwai / Madhubani | `Pichwai/Madhubani folk art, intricate patterns` |
| Minimal Wallpaper | `minimal clean background, soft gradient, mobile wallpaper` |
| 3D Realistic | `photorealistic 3D render, soft volumetric light` |

**Size presets**: Facebook Square `1080×1080` • Portrait `1080×1350` • Landscape/Link `1200×630` • Story `1080×1920`

### 5.3 Post-processing (Pillow)
- Upscale/crop to selected size
- Optional ornamental gold border / mandala frame (PNG overlay)
- Optional mantra / "Good Morning" / festival greeting overlay (Noto Sans Devanagari / Telugu / Tamil fonts)
- Optional page-name watermark (bottom corner, low opacity)
- Save as optimized `.jpg` / `.webp`

### 5.4 Respectful content rules (hard-coded)
- Never generate deities in humorous, sexual, violent, political or commercial-mockery contexts.
- Always use the negative prompt above and a keyword filter on any custom text.
- Warn the user if the generated face looks distorted; **Regenerate** button + seed control.
- Add AI-generated disclosure option in caption ("Image created with AI") to stay transparent and policy-compliant.

---

## 6. Caption / Post Generator

### 6.1 Output structure
```
🌅 {Greeting based on day/occasion}
🙏 {Deity title line — e.g., "Jai Sri Hanuman!"}

{2–4 line devotional message / significance / blessing}

🕉️ Mantra: {mantra}
✨ Today's Blessing: {short wish}

{CTA — "Share Jai Shri Ram 🚩 with family & friends", "Comment 🙏 if you believe"}

{hashtags}
```

### 6.2 Generation modes
| Mode | How |
|---|---|
| **Template (default, offline)** | Random-pick from `templates/{category}.json` with variable substitution — fast, free, zero failure |
| **LLM (optional)** | Ollama / Gemini free tier / HF with prompt below |

**LLM prompt**
```
Write a short, warm, respectful Facebook devotional post in {language} about {deity} 
for {occasion/day}. Include: greeting, 3 lines of significance, one mantra, a blessing, 
a call-to-action to comment/share, and 1–3 emojis per paragraph. 
Max 120 words. No exaggerated miracle claims or guaranteed outcomes. Return JSON: 
{"title":"", "body":"", "mantra":"", "cta":""}
```

**Languages**: English, Telugu, Hindi, Tamil, Kannada, Malayalam, Marathi, Bengali, Gujarati, Odia, Punjabi (+ "Tenglish"/Hinglish transliteration option).

### 6.3 Hashtag Engine
Final list = **core (3) + deity (4–5) + occasion (2) + reach (3)**, max ~12–15 (Facebook performs best with fewer, relevant tags).

**Core**
`#Devotional #Bhakti #SanatanaDharma #HinduDevotional #Spiritual #Blessings #GodBlessYou #OmNamahShivaya`(rotate)

**Per-deity examples**

| Deity | Hashtags |
|---|---|
| Krishna | `#JaiShriKrishna #HareKrishna #RadheRadhe #Krishna #Janmashtami #BhagavadGita #Govinda #Madhava` |
| Rama | `#JaiShriRam #SriRama #RamNavami #Ayodhya #RamaNama #Ramayan #SitaRam` |
| Hanuman | `#JaiHanuman #Bajrangbali #HanumanChalisa #SankatMochan #JaiBajrangbali #HanumanJi` |
| Radha Rani | `#RadheRadhe #RadhaRani #RadhaKrishna #Vrindavan #Barsana #RadheKrishna` |
| Shiva | `#HarHarMahadev #OmNamahShivaya #Mahadev #Shiva #BholeNath #Shivaratri #Kailash` |
| Ganesha | `#GanpatiBappaMorya #Ganesha #VinayakaChavithi #Vighnaharta #GanapatiBappa` |
| Lakshmi | `#MahaLakshmi #LakshmiDevi #Diwali #Prosperity #FridayBlessings` |
| Durga | `#JaiMataDi #MaaDurga #Navratri #Durga #ShaktiPeeth` |
| Shani | `#ShaniDev #ShaniDeva #SaturdayBlessings #ShaniJayanti` |
| Surya | `#SuryaNamaskar #SuryaDev #RathaSaptami #Sunrise #AdityaHridayam` |
| Shirdi Sai | `#SaiBaba #ShirdiSaiBaba #OmSaiRam #SabkaMalikEk #ThursdayBlessings` |
| Venkateswara | `#Govinda #Venkateswara #Tirupati #Balaji #EdukondalaVada #GovindaGovinda` |
| Navagraha | `#Navagraha #Jyotish #VedicAstrology #NavagrahaPooja` |
| Indra | `#IndraDev #VedicGods #Devatas #Mythology` |
| Pancha Bhuta | `#PanchaBhuta #FiveElements #Nature #VedicWisdom` |
| Ayyappa | `#SwamiyeSaranamAyyappa #Sabarimala #Ayyappa #Harihara` |
| Murugan | `#Murugan #Skanda #VelVelMuruga #Thaipusam #Kartikeya` |

**Reach / daily tags** (rotate): `#GoodMorning #MondayMotivation #TuesdayBlessings #WednesdayWisdom #ThursdayThoughts #FridayFeeling #SaturdayVibes #SundayBlessings #Faith #Peace #Positivity #IndianCulture #Temple #Hindu #Pooja #Mantra #Aarti #Om`

> Tip: avoid banned/spammy tag stuffing and don't reuse the *identical* set every day — the engine shuffles within pools.

---

## 7. Database Design (SQLite)

Enable: `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;`

```sql
CREATE TABLE deities (
  id            TEXT PRIMARY KEY,           -- 'hanuman'
  name          TEXT NOT NULL,
  category      TEXT NOT NULL,
  iconography   TEXT NOT NULL,
  palette       TEXT,
  mantra        TEXT,
  weekday       TEXT,
  hashtags_json TEXT,                       -- JSON array
  is_active     INTEGER DEFAULT 1,
  sort_order    INTEGER DEFAULT 0
);

CREATE TABLE occasions (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, tithi_or_date TEXT,
  hashtags_json TEXT, greeting TEXT
);

CREATE TABLE generations (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  deity_id      TEXT REFERENCES deities(id),
  occasion_id   TEXT REFERENCES occasions(id),
  style         TEXT, size TEXT, language TEXT,
  prompt        TEXT, seed INTEGER, provider TEXT,
  image_path    TEXT,
  caption       TEXT, hashtags TEXT,
  status        TEXT DEFAULT 'draft',       -- draft|scheduled|posted|failed
  created_at    TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE fb_pages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  page_id TEXT NOT NULL, page_name TEXT,
  access_token_enc TEXT NOT NULL,           -- encrypted (Fernet)
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  generation_id INTEGER REFERENCES generations(id),
  fb_page_id INTEGER REFERENCES fb_pages(id),
  scheduled_at TEXT, posted_at TEXT,
  fb_post_id TEXT, error TEXT,
  status TEXT DEFAULT 'pending'
);

CREATE TABLE templates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category TEXT, language TEXT, kind TEXT,   -- greeting|body|cta|blessing
  text TEXT NOT NULL
);

CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX idx_gen_deity ON generations(deity_id);
CREATE INDEX idx_posts_sched ON posts(scheduled_at, status);
```

---

## 8. REST API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/deities?category=&q=` | List/search deities grouped by category |
| GET | `/api/occasions` | Festival/day presets |
| POST | `/api/generate/image` | Body: `{deity_id, style, size, seed?, extra_prompt?}` → image URL |
| POST | `/api/generate/caption` | Body: `{deity_id, occasion_id?, language, mode}` → caption + hashtags |
| POST | `/api/generate` | Image + caption in one call (SSE progress) |
| GET | `/api/generations` | History (paginated) |
| GET/DELETE | `/api/generations/{id}` | Get / delete |
| POST | `/api/facebook/pages` | Save page id + token (encrypted) |
| POST | `/api/facebook/post` | Post now `{generation_id, page_id}` |
| POST | `/api/facebook/schedule` | Schedule `{generation_id, page_id, scheduled_at}` |
| GET | `/api/providers/health` | Which image providers are available |
| GET | `/api/settings` / PUT | App settings |

---

## 9. Facebook Integration

1. Create a **Meta Developer App** → add *Facebook Login for Business / Pages API*.
2. Permissions: `pages_manage_posts`, `pages_read_engagement`, `pages_show_list` (app review required for live mode; development mode works for your own page/admin roles).
3. Generate a **long-lived Page Access Token**.
4. Post photo:

```python
# POST https://graph.facebook.com/v{latest}/{page_id}/photos
files = {"source": open(image_path, "rb")}
data  = {"caption": caption_with_hashtags, "access_token": token, "published": "true"}
r = httpx.post(url, data=data, files=files)
```

5. Scheduling: either API `scheduled_publish_time` (with `published=false`, 10 min–30 days ahead) **or** local APScheduler job.
6. Store tokens encrypted (`cryptography.Fernet`, key in `.env`). Never expose tokens to the frontend.

> Note: Automated posting must follow Meta Platform Terms — post to Pages you manage, keep content original/non-spammy, and respect rate limits.

---

## 10. UI / Wireframes

### 10.1 Main Screen (Create Post)

```
┌──────────────────────────────────────────────────────────────────────┐
│ 🕉️ Devotional Post Studio            [History] [Schedule] [Settings] │
├───────────────────────────┬──────────────────────────────────────────┤
│  1️⃣ Select Deity          │  PREVIEW                                  │
│  ┌─────────────────────┐  │  ┌────────────────────────────────────┐  │
│  │ 🔍 Search deity...  │  │  │                                    │  │
│  └─────────────────────┘  │  │                                    │  │
│  Category: [All ▼]        │  │        [ Generated Image ]         │  │
│  ┌────┐┌────┐┌────┐┌────┐ │  │                                    │  │
│  │🪈  ││🏹  ││🐒  ││🌸  │ │  │                                    │  │
│  │Krish││Rama││Hanu││Radha│ │  └────────────────────────────────────┘  │
│  └────┘└────┘└────┘└────┘ │  [🔄 Regenerate] [🎲 New Seed] [⬇ Save]   │
│  ┌────┐┌────┐┌────┐┌────┐ │                                          │
│  │🔱  ││🐘  ││☀️  ││🪐  │ │  Caption (editable)                      │
│  │Shiva││Gane││Surya││Nava│ │  ┌────────────────────────────────────┐  │
│  └────┘└────┘└────┘└────┘ │  │ 🌅 Good Morning! Jai Hanuman 🙏    │  │
│                           │  │ ...                                │  │
│  2️⃣ Options               │  │ #JaiHanuman #Bajrangbali ...       │  │
│  Style:    [Tanjore ▼]    │  └────────────────────────────────────┘  │
│  Size:     [1080×1080 ▼]  │  Language: [Telugu ▼]  Hashtags: [12 ▼]  │
│  Occasion: [Tuesday ▼]    │  [✨ Rewrite Caption] [# Refresh Tags]    │
│  Frame ☑  Mantra text ☑   │                                          │
│  Watermark ☐              │  Page: [My Devotional Page ▼]            │
│                           │  [📤 Post Now]  [🕒 Schedule…]           │
│  [ ✨ GENERATE ]          │                                          │
└───────────────────────────┴──────────────────────────────────────────┘
```

### 10.2 Mobile (single column)
```
[Deity picker (bottom sheet)] → [Options accordion] → [Generate]
→ [Image preview] → [Caption editor] → [Post / Schedule]
```

### 10.3 History
```
┌ Filters: [Deity ▼] [Status ▼] [Date ▼] ──────────────────────────┐
│ ▢ thumb | Hanuman | Posted ✅ | 28 Nov 07:00 | [View][Repost][🗑] │
│ ▢ thumb | Shiva   | Scheduled 🕒 | 30 Nov     | [Edit][Cancel]    │
└───────────────────────────────────────────────────────────────────┘
```

### 10.4 Schedule Calendar
Month view; auto-suggest weekday deity (Mon→Shiva, Tue→Hanuman, Wed→Ganesha, Thu→Sai/Vishnu, Fri→Lakshmi/Devi, Sat→Shani/Venkateswara, Sun→Surya) with **"Auto-plan next 7 days"** button.

### 10.5 UX / Design Tokens
- Theme: saffron `#FF9933`, deep maroon `#7A1F2B`, gold `#D4AF37`, cream `#FFF8E7`, night `#1B1033`
- Fonts: *Poppins* (UI), *Noto Serif Devanagari/Telugu* (mantra)
- Light/Dark mode, skeleton loaders, toast notifications, diya-style loading animation
- Accessible: keyboard nav, alt text on all images, contrast ≥ 4.5

---

## 11. Project Structure

```
devotional-tool/
├── README.md
├── Devotional.md
├── docker-compose.yml
├── .env.example
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── routers/
│   │   │   ├── deities.py
│   │   │   ├── generate.py
│   │   │   ├── facebook.py
│   │   │   └── history.py
│   │   ├── services/
│   │   │   ├── prompt_builder.py
│   │   │   ├── image_providers/
│   │   │   │   ├── base.py
│   │   │   │   ├── pollinations.py
│   │   │   │   ├── huggingface.py
│   │   │   │   ├── horde.py
│   │   │   │   └── local_sd.py
│   │   │   ├── image_post.py          # Pillow
│   │   │   ├── caption.py
│   │   │   ├── hashtags.py
│   │   │   ├── facebook.py
│   │   │   └── scheduler.py
│   │   └── data/
│   │       ├── deities.json
│   │       ├── occasions.json
│   │       └── templates/*.json
│   ├── media/{generated,library,frames,fonts}/
│   └── tests/
└── frontend/
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── main.tsx
        ├── App.tsx
        ├── api/client.ts
        ├── store/useStudio.ts
        ├── components/
        │   ├── DeityGrid.tsx
        │   ├── DeitySelect.tsx
        │   ├── OptionsPanel.tsx
        │   ├── ImagePreview.tsx
        │   ├── CaptionEditor.tsx
        │   ├── HashtagChips.tsx
        │   └── PostActions.tsx
        └── pages/{Create,History,Schedule,Settings}.tsx
```

---

## 12. Key Code Skeletons

### Backend — provider chain (`services/image_providers/base.py`)
```python
from abc import ABC, abstractmethod

class ImageProvider(ABC):
    name: str
    @abstractmethod
    async def generate(self, prompt: str, negative: str, w: int, h: int, seed: int) -> bytes: ...

async def generate_with_fallback(providers, **kw) -> tuple[str, bytes]:
    errors = []
    for p in providers:
        try:
            return p.name, await p.generate(**kw)
        except Exception as e:
            errors.append(f"{p.name}: {e}")
    raise RuntimeError("All providers failed: " + " | ".join(errors))
```

### Pollinations provider
```python
import httpx, urllib.parse
from .base import ImageProvider

class Pollinations(ImageProvider):
    name = "pollinations"
    async def generate(self, prompt, negative, w, h, seed):
        q = urllib.parse.quote(prompt)
        url = f"https://image.pollinations.ai/prompt/{q}?width={w}&height={h}&model=flux&nologo=true&seed={seed}"
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.get(url); r.raise_for_status()
            return r.content
```

### FastAPI endpoint
```python
@router.post("/generate")
async def generate(req: GenerateRequest, db=Depends(get_db)):
    d = db.get(Deity, req.deity_id)
    prompt = build_prompt(d, req.style)
    provider, raw = await generate_with_fallback(PROVIDERS, prompt=prompt,
        negative=NEGATIVE, w=req.w, h=req.h, seed=req.seed or random.randint(1, 10**9))
    path = postprocess(raw, d, req)
    caption, tags = make_caption(d, req.occasion_id, req.language, req.mode)
    gen = save_generation(db, d, req, prompt, provider, path, caption, tags)
    return {"id": gen.id, "image_url": f"/media/generated/{path.name}",
            "caption": caption, "hashtags": tags, "provider": provider}
```

### Frontend — calling the API (React Query)
```tsx
const generate = useMutation({
  mutationFn: (body: GenerateBody) =>
    fetch("/api/generate", {method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify(body)}).then(r => r.json()),
});
```

### Vite proxy (`vite.config.ts`)
```ts
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:8000", "/media": "http://localhost:8000" } },
});
```

---

## 13. Setup & Run

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install fastapi "uvicorn[standard]" sqlalchemy alembic pydantic-settings \
            httpx pillow apscheduler cryptography python-multipart
uvicorn app.main:app --reload --port 8000

# Frontend
cd frontend
npm create vite@latest . -- --template react-ts
npm i @tanstack/react-query zustand framer-motion axios
npm i -D tailwindcss @tailwindcss/vite
npm run dev
```

`.env.example`
```
DATABASE_URL=sqlite:///./devotional.db
HF_TOKEN=            # optional, free
HORDE_KEY=0000000000
GEMINI_API_KEY=      # optional
OLLAMA_URL=http://localhost:11434
FERNET_KEY=          # generate: python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
FB_GRAPH_VERSION=    # use current Graph API version
```

---

## 14. Additional Features (Added Suggestions)

- ✅ **Auto Daily Mode**: pick deity by weekday/tithi, generate at 5:30 AM, post at 6:00 AM
- ✅ **Bulk generate** a week/month of posts
- ✅ **Multi-language caption** + mantra in native script
- ✅ **Video/Reel maker** (image + bhajan/mantra audio + Ken Burns zoom via FFmpeg/MoviePy — use only royalty-free audio)
- ✅ **Panchangam integration** (free APIs) for tithi/festival auto-detection
- ✅ **Favorite prompts / seeds** library
- ✅ **A/B captions** and engagement tracking via Graph API insights
- ✅ **Cross-post**: Instagram (Business), WhatsApp Channel export, Telegram
- ✅ **Export ZIP** (image + caption.txt) for manual posting
- ✅ **Duplicate detection** to avoid repeating same image/caption
- ✅ **Role-based login (JWT)** if multi-user

---

## 15. Security, Legal & Ethics Checklist

- [ ] Tokens encrypted at rest; `.env` never committed
- [ ] Rate-limit endpoints; retry with exponential backoff for providers
- [ ] CORS locked to your frontend origin
- [ ] Respectful-content filter on custom prompts
- [ ] Disclose AI-generated imagery where required
- [ ] Check licensing of fonts, frames, audio, and AI provider terms
- [ ] Avoid misleading claims ("guaranteed results", "miracle") in captions
- [ ] Follow Meta Platform & Community Standards

---

## 16. Roadmap

| Phase | Deliverable |
|---|---|
| **MVP (Week 1)** | Deity picker, Pollinations image, template caption + hashtags, preview, download |
| **v0.2** | SQLite history, regenerate, styles/sizes, Pillow frames/mantra overlay |
| **v0.3** | Facebook post-now + page token management |
| **v0.4** | Scheduler, weekday auto-plan, multi-language, LLM captions |
| **v1.0** | Fallback providers (HF/Horde/Local), analytics, bulk mode, Docker |
| **v1.1** | Reels/video, Instagram cross-post, Panchangam |

---

## 17. One-Shot Build Prompt (paste into an AI coding assistant)

```
Build "Devotional Post Studio" exactly as described in Devotional.md.
Frontend: React (latest) + Vite + TypeScript + Tailwind + TanStack Query + Zustand.
Backend: Python 3.12, FastAPI, SQLAlchemy 2, SQLite (WAL), Pillow, APScheduler, httpx.
Implement: deity dropdown/grid with categories & search (seed from deities.json), 
free image provider fallback chain (Pollinations → Hugging Face → Stable Horde → local), 
Pillow post-processing, template-based caption + hashtag engine with optional LLM, 
history, Facebook Graph API post & schedule, encrypted token storage, 
saffron/gold devotional UI with light/dark mode, responsive layout and tests. 
Follow the wireframes, DB schema, API table and respectful-content rules in the document.
Deliver runnable code, README and .env.example.
```

---

🙏 *Jai Shri Ram • Har Har Mahadev • Jai Shri Krishna • Om Sai Ram*
