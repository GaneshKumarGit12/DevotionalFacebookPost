import deitiesRaw from "../data/deities.json";
import occasionsRaw from "../data/occasions.json";
import templatesRaw from "../data/templates.json";
import type {
  BatchReviewItem,
  BatchStatusResponse,
  Deity,
  DownloadJobStatus,
  FbPage,
  Generation,
  Occasion,
  ProviderHealth,
  ReferenceSummaryResponse,
  ScheduledPost,
  SchedulerLiveState,
  StudioOptionsMeta,
} from "../types";

const API_SERVER_URL_KEY = "devotional_studio_api_server_url_v1";
export const DEFAULT_CLOUD_SERVER_URL = "https://devotional-facebook-post.onrender.com";
const STATIC_OFFLINE_SENTINEL = "__static__";

export function isHostedOnGitHubPages(): boolean {
  if (typeof window !== "undefined") {
    const host = window.location.hostname.toLowerCase();
    if (host.endsWith(".github.io") || host === "github.io") {
      return true;
    }
  }
  return import.meta.env.VITE_STATIC_MODE === "true";
}

export function getConfiguredServerUrl(): string {
  if (typeof window === "undefined") return "";
  try {
    const params = new URLSearchParams(window.location.search);
    const qServer = (params.get("server") || "").trim();
    if (qServer.toLowerCase() === "offline" || qServer.toLowerCase() === "static") {
      localStorage.setItem(API_SERVER_URL_KEY, STATIC_OFFLINE_SENTINEL);
      return "";
    }
    if (/^https?:\/\/[^/\s]+/i.test(qServer)) {
      const normalized = qServer.replace(/\/+$/, "");
      localStorage.setItem(API_SERVER_URL_KEY, normalized);
      return normalized;
    }
    const saved = (localStorage.getItem(API_SERVER_URL_KEY) || "").trim();
    if (saved === STATIC_OFFLINE_SENTINEL) {
      return "";
    }
    if (/^https?:\/\/[^/\s]+/i.test(saved)) {
      return saved.replace(/\/+$/, "");
    }
    // On GitHub Pages, automatically connect to the live Render backend server by default!
    if (isHostedOnGitHubPages()) {
      return DEFAULT_CLOUD_SERVER_URL;
    }
  } catch {
    // ignore storage/URL errors
  }
  return "";
}

export function setConfiguredServerUrl(url: string): void {
  if (typeof window === "undefined") return;
  const cleaned = (url || "").trim().replace(/\/+$/, "");
  try {
    if (!cleaned || cleaned === STATIC_OFFLINE_SENTINEL) {
      localStorage.setItem(API_SERVER_URL_KEY, STATIC_OFFLINE_SENTINEL);
    } else if (/^https?:\/\/[^/\s]+/i.test(cleaned)) {
      localStorage.setItem(API_SERVER_URL_KEY, cleaned);
    }
  } catch {
    // ignore
  }
}

export function isStaticStudioMode(): boolean {
  // If connected to a live FastAPI/Render server URL, run in live server mode!
  if (getConfiguredServerUrl()) {
    return false;
  }
  return isHostedOnGitHubPages();
}

const STORAGE_GENS_KEY = "devotional_studio_static_generations_v1";

const DISALLOWED_PATTERNS: RegExp[] = [
  /\b(nsfw|nude|naked|sexy|erotic|porn|bikini)\b/i,
  /\b(mock|mockery|meme|funny|joke|parody|caricature|ridicule|insult|hate)\b/i,
  /\b(blood|gore|kill|murder|terror|gun|rifle|violent|horror|zombie|demon)\b/i,
  /\b(election|politician|vote\s+for|party\s+propaganda)\b/i,
  /\b(alcohol|beer|whiskey|cigarette|smoking|drugs)\b/i,
  /\b(sci-fi|cyberpunk|futuristic|anime|alien|superhero)\b/i,
];

const STYLES = [
  "Traditional Tanjore",
  "Raja Ravi Varma",
  "Temple Murti",
  "Pichwai / Madhubani",
  "Sacred Calendar Art",
  "Minimal Wallpaper",
];

const SIZES: { value: string; label: string }[] = [
  { value: "1080x1080", label: "1080 × 1080" },
  { value: "1080x1350", label: "1080 × 1350 (Portrait)" },
  { value: "1200x630", label: "1200 × 630 (Landscape)" },
  { value: "1080x1920", label: "1080 × 1920 (Story)" },
];

const ALL_DEITIES: Deity[] = (deitiesRaw as Deity[])
  .map((d) => ({
    ...d,
    short_name: d.short_name || d.name,
    filter_group: d.filter_group || "Other",
    palette: d.palette || "sky blue, gold, sacred white",
    mantra: d.mantra || "ॐ नमः",
    weekday: d.weekday || "Daily",
    hashtags: Array.isArray(d.hashtags) ? d.hashtags : [],
    sort_order: typeof d.sort_order === "number" ? d.sort_order : 100,
  }))
  .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name));

const ALL_OCCASIONS: Occasion[] = (occasionsRaw as Occasion[]).map((o) => ({
  ...o,
  hashtags: Array.isArray(o.hashtags) ? o.hashtags : [],
}));

interface TemplateGroup {
  greetings?: string[];
  bodies?: string[];
  blessings?: string[];
  ctas?: string[];
}

const TEMPLATE_DATA = templatesRaw as {
  languages: string[];
  templates: Record<string, TemplateGroup>;
};

const CORE_HASHTAGS = [
  "#Devotional",
  "#Bhakti",
  "#SanatanaDharma",
  "#IndianCulture",
  "#DailyBlessings",
  "#HinduDevotional",
  "#DivineGrace",
  "#SpiritualVibes",
];

function pick<T>(arr: T[], seed?: number): T {
  const idx =
    typeof seed === "number"
      ? Math.abs(seed) % arr.length
      : Math.floor(Math.random() * arr.length);
  return arr[idx];
}

function validateExtraPrompt(extraPrompt?: string): void {
  const cleaned = (extraPrompt || "").trim();
  if (!cleaned) return;
  for (const pat of DISALLOWED_PATTERNS) {
    if (pat.test(cleaned)) {
      throw new Error(
        "Custom prompt contains disrespectful, fantasy/sci-fi, or inappropriate terms blocked by Bharat Devotional Rules."
      );
    }
  }
}

function parseCanvasSize(sizeStr: string): [number, number] {
  const map: Record<string, [number, number]> = {
    "1080x1080": [1080, 1080],
    "1080x1350": [1080, 1350],
    "1200x630": [1200, 630],
    "1080x1920": [1080, 1920],
  };
  return map[sizeStr] || [1080, 1080];
}

function pickPaletteColors(deity: Deity): [string, string, string, string] {
  const p = (deity.palette || "").toLowerCase();
  if (p.includes("saffron") || p.includes("vermilion") || p.includes("sindoor")) {
    return ["#FFF5E8", "#F9A84D", "#C84B11", "#7A1F08"];
  }
  if (p.includes("crimson") || p.includes("lotus pink") || p.includes("rose")) {
    return ["#FFF1F4", "#F48FB1", "#AD1457", "#5E0B2E"];
  }
  if (p.includes("indigo") || p.includes("moonlight") || p.includes("himalayan")) {
    return ["#EEF6FF", "#60A5FA", "#1D4ED8", "#0F2442"];
  }
  if (p.includes("peacock") || p.includes("emerald") || p.includes("teal")) {
    return ["#ECFDF7", "#38BDF8", "#0B6BCB", "#0C3559"];
  }
  return ["#F2F8FF", "#7CC4FA", "#0B6BCB", "#0F2442"];
}

function renderDevotionalCanvas(opts: {
  deity: Deity;
  style: string;
  size: string;
  seed: number;
  addFrame?: boolean;
  addMantraOverlay?: boolean;
  addWatermark?: boolean;
  watermarkText?: string;
  baseImage?: HTMLImageElement | null;
}): string {
  const [w, h] = parseCanvasSize(opts.size);
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) return "";

  const [light, mid, primary, deep] = pickPaletteColors(opts.deity);

  if (opts.baseImage) {
    // Center-cover fit user reference photo
    const img = opts.baseImage;
    const scale = Math.max(w / img.width, h / img.height);
    const dw = img.width * scale;
    const dh = img.height * scale;
    ctx.drawImage(img, (w - dw) / 2, (h - dh) / 2, dw, dh);
  } else {
    // Serene devotional sky-and-temple-gold backdrop
    const bgGrad = ctx.createLinearGradient(0, 0, 0, h);
    bgGrad.addColorStop(0, deep);
    bgGrad.addColorStop(0.45, primary);
    bgGrad.addColorStop(0.85, mid);
    bgGrad.addColorStop(1, light);
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, w, h);

    // Radiant golden halo
    const cx = w / 2;
    const cy = h * 0.44;
    const haloRadius = Math.min(w, h) * 0.42;
    const halo = ctx.createRadialGradient(cx, cy, 10, cx, cy, haloRadius);
    halo.addColorStop(0, "rgba(255, 251, 230, 0.96)");
    halo.addColorStop(0.35, "rgba(255, 224, 130, 0.55)");
    halo.addColorStop(0.7, "rgba(255, 215, 100, 0.16)");
    halo.addColorStop(1, "rgba(255, 255, 255, 0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(cx, cy, haloRadius, 0, Math.PI * 2);
    ctx.fill();

    // Subtle sacred sunburst rays (seeded angle)
    const rayCount = 24;
    const baseAngle = ((opts.seed % 360) * Math.PI) / 180;
    ctx.save();
    ctx.translate(cx, cy);
    for (let i = 0; i < rayCount; i++) {
      const a = baseAngle + (i * Math.PI * 2) / rayCount;
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.arc(0, 0, haloRadius * 1.08, a, a + Math.PI / (rayCount * 1.8));
      ctx.closePath();
      ctx.fillStyle = "rgba(255, 245, 200, 0.08)";
      ctx.fill();
    }
    ctx.restore();

    // Temple arch (Prabhavali) outline
    const archMargin = Math.min(w, h) * 0.085;
    ctx.strokeStyle = "rgba(255, 225, 145, 0.65)";
    ctx.lineWidth = Math.max(3, Math.round(w * 0.004));
    ctx.beginPath();
    ctx.roundRect(archMargin, archMargin, w - archMargin * 2, h - archMargin * 2, 36);
    ctx.stroke();

    // Concentric lotus mandala circles
    for (const factor of [0.24, 0.2, 0.16]) {
      ctx.beginPath();
      ctx.arc(cx, cy, Math.min(w, h) * factor, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(255, 236, 179, 0.55)";
      ctx.lineWidth = 2.5;
      ctx.stroke();
    }

    // Center sacred medallion with ॐ
    const medR = Math.min(w, h) * 0.145;
    const medGrad = ctx.createRadialGradient(cx, cy - medR * 0.2, 8, cx, cy, medR);
    medGrad.addColorStop(0, "#FFFFFF");
    medGrad.addColorStop(1, "#FEF3C7");
    ctx.fillStyle = medGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, medR, 0, Math.PI * 2);
    ctx.fill();
    ctx.lineWidth = 5;
    ctx.strokeStyle = "#D4AF37";
    ctx.stroke();

    ctx.fillStyle = primary;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = `700 ${Math.round(medR * 0.95)}px "Noto Serif Devanagari", Georgia, serif`;
    ctx.fillText("ॐ", cx, cy + medR * 0.06);

    // Deity title card
    const titleY = cy + medR + Math.min(w, h) * 0.1;
    ctx.fillStyle = "#FFFFFF";
    ctx.shadowColor = "rgba(15, 36, 66, 0.45)";
    ctx.shadowBlur = 14;
    ctx.font = `800 ${Math.round(Math.min(w, h) * 0.05)}px "Plus Jakarta Sans", sans-serif`;
    ctx.fillText(opts.deity.name, cx, titleY);

    ctx.shadowBlur = 0;
    ctx.fillStyle = "rgba(255, 248, 225, 0.95)";
    ctx.font = `600 ${Math.round(Math.min(w, h) * 0.024)}px "Plus Jakarta Sans", sans-serif`;
    ctx.fillText(`${opts.style}  •  ${opts.deity.weekday} Blessings`, cx, titleY + Math.min(w, h) * 0.052);
  }

  // Optional Gold Temple Frame
  if (opts.addFrame) {
    const pad = Math.round(Math.min(w, h) * 0.025);
    ctx.strokeStyle = "#D4AF37";
    ctx.lineWidth = Math.max(8, Math.round(Math.min(w, h) * 0.012));
    ctx.strokeRect(pad, pad, w - pad * 2, h - pad * 2);
    ctx.strokeStyle = "rgba(255, 245, 200, 0.85)";
    ctx.lineWidth = 3;
    ctx.strokeRect(pad + 14, pad + 14, w - (pad + 14) * 2, h - (pad + 14) * 2);
  }

  // Optional Sanskrit Mantra Overlay Banner
  if (opts.addMantraOverlay && opts.deity.mantra) {
    const barH = Math.round(h * 0.11);
    const barY = h - barH - Math.round(h * 0.045);
    ctx.fillStyle = "rgba(15, 36, 66, 0.72)";
    ctx.beginPath();
    ctx.roundRect(w * 0.07, barY, w * 0.86, barH, 18);
    ctx.fill();
    ctx.strokeStyle = "rgba(212, 175, 55, 0.8)";
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.fillStyle = "#FEF3C7";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = `600 ${Math.round(Math.min(w, h) * 0.032)}px "Noto Serif Devanagari", serif`;
    ctx.fillText(opts.deity.mantra, w / 2, barY + barH / 2);
  }

  // Optional Page Watermark
  if (opts.addWatermark && opts.watermarkText?.trim()) {
    ctx.fillStyle = "rgba(255, 255, 255, 0.82)";
    ctx.textAlign = "right";
    ctx.textBaseline = "bottom";
    ctx.font = `600 ${Math.round(Math.min(w, h) * 0.022)}px "Plus Jakarta Sans", sans-serif`;
    ctx.fillText(opts.watermarkText.trim(), w - 36, h - 26);
  }

  return canvas.toDataURL("image/jpeg", 0.9);
}

function buildStaticHashtags(deity: Deity, occasion?: Occasion | null, count = 6): string[] {
  const pool: string[] = [
    ...(deity.hashtags || []),
    ...(occasion?.hashtags || []),
    ...CORE_HASHTAGS,
  ];
  const unique = Array.from(new Set(pool.filter(Boolean)));
  // Light shuffle while keeping top deity hashtags first
  const head = unique.slice(0, Math.min(3, count));
  const rest = unique.slice(3).sort(() => Math.random() - 0.5);
  return [...head, ...rest].slice(0, Math.max(4, count));
}

function buildStaticCaption(
  deity: Deity,
  occasion: Occasion | null,
  language: string,
  includeAiDisclosure = false
): string {
  const group =
    TEMPLATE_DATA.templates[language] ||
    TEMPLATE_DATA.templates.English || {
      greetings: ["Jai {deity} 🙏"],
      bodies: ["May the divine grace of {deity} fill your heart with peace and strength."],
      blessings: ["May {short_name} bless you and your family with lasting harmony."],
      ctas: ["Share these sacred blessings with your loved ones 🙏"],
    };

  const honorificTe = /devi|lakshmi|durga|saraswati|parvati|kali|radha|sita|annapurna|tulsi|ganga|gayatri/i.test(
    `${deity.name} ${deity.category}`
  )
    ? "అమ్మవారు"
    : "స్వామివారు";

  const fill = (tpl: string) =>
    tpl
      .replace(/\{deity\}/g, deity.name)
      .replace(/\{short_name\}/g, deity.short_name)
      .replace(/\{mantra\}/g, deity.mantra)
      .replace(/\{honorific_te\}/g, honorificTe);

  const greeting = fill(pick(group.greetings || ["Jai {deity} 🙏"]));
  const body = fill(pick(group.bodies || ["May {deity} bless your home with serenity."]));
  const blessing = fill(pick(group.blessings || ["Wishing you peace and divine grace."]));
  const cta = fill(pick(group.ctas || ["Comment 🙏 and share with your family."]));

  const lines = [greeting];
  if (occasion?.greeting) {
    lines.push(`✨ ${occasion.name} — ${occasion.greeting}`);
  }
  lines.push("", body, "", `🕉️ ${deity.mantra}`, "", blessing, "", cta);
  if (includeAiDisclosure) {
    lines.push("", "🎨 Created with Devotional Post Studio.");
  }
  return lines.join("\n");
}

function loadStoredGenerations(): Generation[] {
  try {
    const raw = localStorage.getItem(STORAGE_GENS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as Generation[]) : [];
  } catch {
    return [];
  }
}

function saveStoredGenerations(items: Generation[]): void {
  try {
    // Keep latest 18 items to stay comfortably within localStorage quota
    localStorage.setItem(STORAGE_GENS_KEY, JSON.stringify(items.slice(0, 18)));
  } catch {
    // ignore storage quota errors
  }
}

function loadFileAsImage(file: File): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("Could not read uploaded image file."));
    };
    img.src = url;
  });
}

function localBackendOnlyError(feature: string): never {
  throw new Error(
    `${feature} requires a connected live server. Click "Connect Live Server" in the top bar (e.g. ${DEFAULT_CLOUD_SERVER_URL}) to enable live Facebook automation.`
  );
}

export const staticDemoApi = {
  getDeities: async (params?: { group?: string; q?: string }): Promise<Deity[]> => {
    let items = ALL_DEITIES;
    if (params?.group && params.group !== "All") {
      const grp = params.group.toLowerCase();
      items = items.filter((d) => d.filter_group.toLowerCase() === grp);
    }
    if (params?.q && params.q.trim()) {
      const needle = params.q.trim().toLowerCase();
      items = items.filter(
        (d) =>
          d.name.toLowerCase().includes(needle) ||
          d.short_name.toLowerCase().includes(needle) ||
          d.category.toLowerCase().includes(needle) ||
          d.filter_group.toLowerCase().includes(needle) ||
          d.hashtags.some((h) => h.toLowerCase().includes(needle))
      );
    }
    return items;
  },

  getOccasions: async (): Promise<Occasion[]> => ALL_OCCASIONS,

  getOptionsMeta: async (): Promise<StudioOptionsMeta> => ({
    styles: STYLES,
    sizes: SIZES,
    languages: TEMPLATE_DATA.languages || ["Telugu", "English", "Hindi"],
  }),

  generateFull: async (body: {
    deity_id: string;
    occasion_id: string | null;
    style: string;
    size: string;
    language: string;
    caption_mode: "template" | "llm";
    seed?: number | null;
    extra_prompt?: string;
    add_frame?: boolean;
    add_mantra_overlay?: boolean;
    add_watermark?: boolean;
    watermark_text?: string;
    include_ai_disclosure?: boolean;
    hashtag_count?: number;
  }): Promise<Generation> => {
    validateExtraPrompt(body.extra_prompt);
    const deity = ALL_DEITIES.find((d) => d.id === body.deity_id) || ALL_DEITIES[0];
    const occasion = ALL_OCCASIONS.find((o) => o.id === body.occasion_id) || null;
    const seed = body.seed ?? Math.floor(Math.random() * 999_999_999);
    const imageUrl = renderDevotionalCanvas({
      deity,
      style: body.style,
      size: body.size,
      seed,
      addFrame: body.add_frame,
      addMantraOverlay: body.add_mantra_overlay,
      addWatermark: body.add_watermark,
      watermarkText: body.watermark_text,
    });
    const caption = buildStaticCaption(deity, occasion, body.language, body.include_ai_disclosure);
    const hashtags = buildStaticHashtags(deity, occasion, body.hashtag_count ?? 6);
    const gen: Generation = {
      id: Date.now(),
      deity_id: deity.id,
      deity_name: deity.name,
      occasion_id: occasion?.id ?? null,
      style: body.style,
      size: body.size,
      language: body.language,
      prompt: `Authentic traditional Indian devotional artwork of ${deity.name}, ${body.style}`,
      seed,
      provider: "web-studio-canvas",
      image_url: imageUrl,
      caption,
      hashtags,
      status: "draft",
      created_at: new Date().toISOString(),
    };
    const existing = loadStoredGenerations();
    saveStoredGenerations([gen, ...existing]);
    return gen;
  },

  regenerateImage: async (body: {
    deity_id: string;
    style: string;
    size: string;
    seed?: number | null;
    extra_prompt?: string;
    add_frame?: boolean;
    add_mantra_overlay?: boolean;
    add_watermark?: boolean;
    watermark_text?: string;
    generation_id?: number | null;
  }) => {
    validateExtraPrompt(body.extra_prompt);
    const deity = ALL_DEITIES.find((d) => d.id === body.deity_id) || ALL_DEITIES[0];
    const seed = body.seed ?? Math.floor(Math.random() * 999_999_999);
    const image_url = renderDevotionalCanvas({
      deity,
      style: body.style,
      size: body.size,
      seed,
      addFrame: body.add_frame,
      addMantraOverlay: body.add_mantra_overlay,
      addWatermark: body.add_watermark,
      watermarkText: body.watermark_text,
    });
    if (body.generation_id) {
      const items = loadStoredGenerations().map((g) =>
        g.id === body.generation_id ? { ...g, image_url, seed } : g
      );
      saveStoredGenerations(items);
    }
    return {
      image_url,
      provider: "web-studio-canvas",
      seed,
      prompt: `Authentic traditional Indian devotional artwork of ${deity.name}, ${body.style}`,
    };
  },

  rewriteCaption: async (body: {
    deity_id: string;
    occasion_id: string | null;
    language: string;
    mode: "template" | "llm";
    include_ai_disclosure?: boolean;
    hashtag_count?: number;
  }) => {
    const deity = ALL_DEITIES.find((d) => d.id === body.deity_id) || ALL_DEITIES[0];
    const occasion = ALL_OCCASIONS.find((o) => o.id === body.occasion_id) || null;
    return {
      caption: buildStaticCaption(deity, occasion, body.language, body.include_ai_disclosure),
      hashtags: buildStaticHashtags(deity, occasion, body.hashtag_count ?? 6),
    };
  },

  refreshHashtags: async (deity_id: string, occasion_id?: string | null, count = 6) => {
    const deity = ALL_DEITIES.find((d) => d.id === deity_id) || ALL_DEITIES[0];
    const occasion = ALL_OCCASIONS.find((o) => o.id === occasion_id) || null;
    return { hashtags: buildStaticHashtags(deity, occasion, count) };
  },

  uploadCustomImage: async (params: {
    file: File;
    deity_id: string;
    occasion_id: string | null;
    language: string;
    size: string;
    add_frame: boolean;
    add_mantra_overlay: boolean;
    add_watermark: boolean;
    watermark_text: string;
  }): Promise<Generation> => {
    const deity = ALL_DEITIES.find((d) => d.id === params.deity_id) || ALL_DEITIES[0];
    const occasion = ALL_OCCASIONS.find((o) => o.id === params.occasion_id) || null;
    const img = await loadFileAsImage(params.file);
    const seed = Math.floor(Math.random() * 999_999_999);
    const image_url = renderDevotionalCanvas({
      deity,
      style: "Uploaded Reference",
      size: params.size,
      seed,
      addFrame: params.add_frame,
      addMantraOverlay: params.add_mantra_overlay,
      addWatermark: params.add_watermark,
      watermarkText: params.watermark_text,
      baseImage: img,
    });
    const gen: Generation = {
      id: Date.now(),
      deity_id: deity.id,
      deity_name: deity.name,
      occasion_id: occasion?.id ?? null,
      style: "Uploaded Photo",
      size: params.size,
      language: params.language,
      prompt: `Uploaded sacred reference for ${deity.name}`,
      seed,
      provider: "browser-upload",
      image_url,
      caption: buildStaticCaption(deity, occasion, params.language),
      hashtags: buildStaticHashtags(deity, occasion, 6),
      status: "draft",
      created_at: new Date().toISOString(),
    };
    saveStoredGenerations([gen, ...loadStoredGenerations()]);
    return gen;
  },

  generateWithReference: async (params: {
    file: File;
    deity_id: string;
    occasion_id: string | null;
    style: string;
    size: string;
    language: string;
    caption_mode: "template" | "llm";
    reference_mode: "refine";
    extra_prompt?: string;
    add_frame: boolean;
    add_mantra_overlay: boolean;
    add_watermark: boolean;
    watermark_text: string;
    include_ai_disclosure: boolean;
    save_to_library: boolean;
    hashtag_count?: number;
  }): Promise<Generation> => {
    validateExtraPrompt(params.extra_prompt);
    return staticDemoApi.uploadCustomImage({
      file: params.file,
      deity_id: params.deity_id,
      occasion_id: params.occasion_id,
      language: params.language,
      size: params.size,
      add_frame: params.add_frame,
      add_mantra_overlay: params.add_mantra_overlay,
      add_watermark: params.add_watermark,
      watermark_text: params.watermark_text,
    });
  },

  getGenerations: async (params?: { deity_id?: string; status?: string }): Promise<Generation[]> => {
    let items = loadStoredGenerations();
    if (params?.deity_id && params.deity_id !== "all") {
      items = items.filter((g) => g.deity_id === params.deity_id);
    }
    if (params?.status && params.status !== "all") {
      items = items.filter((g) => g.status === params.status);
    }
    return items;
  },

  updateGeneration: async (id: number, body: { caption?: string; hashtags?: string[] }): Promise<Generation> => {
    const items = loadStoredGenerations();
    let updated: Generation | undefined;
    const next = items.map((g) => {
      if (g.id !== id) return g;
      updated = {
        ...g,
        caption: body.caption ?? g.caption,
        hashtags: body.hashtags ?? g.hashtags,
      };
      return updated;
    });
    saveStoredGenerations(next);
    if (!updated) throw new Error("Draft not found in browser history");
    return updated;
  },

  deleteGeneration: async (id: number) => {
    saveStoredGenerations(loadStoredGenerations().filter((g) => g.id !== id));
    return { deleted: true };
  },

  getFbPages: async (): Promise<FbPage[]> => [],

  createFbPage: async () => localBackendOnlyError("Connecting a Facebook Page"),
  deleteFbPage: async () => localBackendOnlyError("Removing a Facebook Page"),
  openEdgeSession: async () => localBackendOnlyError("Opening Microsoft Edge session"),
  postNow: async () => localBackendOnlyError("Direct Facebook posting"),
  schedulePost: async () => localBackendOnlyError("Scheduling Facebook posts"),
  getSchedule: async (): Promise<ScheduledPost[]> => [],
  cancelScheduled: async () => localBackendOnlyError("Cancelling scheduled posts"),
  autoPlanWeek: async () => localBackendOnlyError("7-day auto-planning"),

  getProvidersHealth: async (): Promise<{ providers: ProviderHealth[] }> => ({
    providers: [
      {
        name: "Web Studio Canvas (GitHub Pages)",
        available: true,
        detail: "Active in browser preview • Generates sacred devotional cards & 13-language captions",
      },
      {
        name: 'Playwright Image Search (Google "Hindu Deities" & Bing "Hindu Deities 4K")',
        available: false,
        detail: "Real non-AI deity image search runs via the connected FastAPI/Render server (AI deity generation disabled)",
      },
      {
        name: "Facebook Edge & Graph API Automation",
        available: false,
        detail: "Local-only for credential security • Never exposed on public GitHub Pages",
      },
    ],
  }),

  getSettings: async () => ({ values: {} as Record<string, string> }),
  updateSettings: async (values: Record<string, string>) => ({ values }),

  generateUniqueBatch: async () => localBackendOnlyError("10-Post Batch Automation"),
  rearrangeBatch: async () => localBackendOnlyError("Rearranging Batch Queue"),
  getBatchReview: async () => ({ pending_count: 0, excluded_duplicates: 0, items: [] as BatchReviewItem[] }),
  approveBatchItem: async () => localBackendOnlyError("Approving Batch Items"),
  rejectBatchItem: async () => localBackendOnlyError("Rejecting Batch Items"),
  regenerateBatchItem: async () => localBackendOnlyError("Regenerating Batch Items"),
  approveAllBatch: async () => localBackendOnlyError("Approving All Batch Items"),

  getBatchStatus: async (): Promise<BatchStatusResponse> => ({
    auto_mode: {
      enabled: false,
      auto_approve: false,
      page_id: 1,
      language: "Telugu",
      size: "1080x1350",
      target_buffer_posts: 10,
    },
    ist_windows: [
      { key: "night_drip", label: "10:00 PM – 10:00 AM IST" },
    ],
    next_open_slots: [],
    stats: {
      ledger_tracked_posts: 0,
      posted_total: 0,
      posted_history_total: 0,
      scheduled_total: 0,
      pending_review: 0,
    },
  }),

  updateAutoMode: async () => localBackendOnlyError("Auto-Mode Scheduling"),
  replaceBatchItemImage: async () => localBackendOnlyError("Replacing Batch Item Image"),
  refineBatchItemImage: async () => localBackendOnlyError("Refining Batch Item Image"),
  getHeldDeities: async () => ({ held_deities: [] }),

  getReferenceSummary: async (): Promise<ReferenceSummaryResponse> => ({
    reference_dir: "Local Reference Library (available when running locally)",
    total: 0,
    excluded_posted_count: 0,
    posted_history_count: 0,
    by_deity: {},
    sources_catalog: [],
    items: [],
  }),

  refineReferenceImage: async () => localBackendOnlyError("Refining Reference Library"),
  deleteReferenceImage: async () => localBackendOnlyError("Deleting Reference Image"),
  approveReferenceToQueue: async () => localBackendOnlyError("Approving Reference Image to Queue"),
  startReferenceDownload: async () => localBackendOnlyError("Reference Wallpaper Downloader"),

  getReferenceDownloadStatus: async (): Promise<DownloadJobStatus> => ({
    status: "idle",
    progress_percent: 0,
    target_format: "1080x1350",
    only_missing: true,
    images_per_deity: 2,
    current_deity: "",
    processed_deities: 0,
    total_deities: 0,
    saved: 0,
    skipped_duplicate: 0,
    skipped_blurry: 0,
    skipped_license: 0,
    skipped_offtopic: 0,
    errors: 0,
    saved_items: [],
    logs: [],
    started_at: "",
    finished_at: "",
  }),

  cancelReferenceDownload: async () => staticDemoApi.getReferenceDownloadStatus(),
  setDeityApproval: async () => localBackendOnlyError("Updating Deity Approval"),

  getSchedulerLive: async (): Promise<SchedulerLiveState> => ({
    scheduler_running: false,
    poll_interval_seconds: 30,
    poll_count: 0,
    last_poll_ist: "—",
    next_poll_ist: "—",
    last_poll_note: "GitHub Pages Web Preview — Run START_DEVOTIONAL_STUDIO.bat locally to activate the live Facebook scheduler.",
    current_ist_time: new Date().toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" }),
    scheduled_count: 0,
    posted_today_count: 0,
    next_due_post: null,
    active_run: {
      status: "idle",
      trigger: "",
      post_id: null,
      deity_name: "",
      page_name: "",
      image_url: "",
      started_at_ist: "",
      finished_at_ist: "",
      error: "",
      steps: [],
    },
    completed_post: null,
    recent_runs: [],
    logs: [],
  }),

  runScheduleNow: async () => localBackendOnlyError("Running Scheduler Now"),
  startAutoCycle: async () => localBackendOnlyError("Starting Auto-Cycle Drip"),
  stopAutoCycle: async () => staticDemoApi.getSchedulerLive(),
  updateAutoCycle: async () => localBackendOnlyError("Updating Auto-Cycle"),
  prefetchLatestGodImages: async () => localBackendOnlyError("Prefetching Reference Images"),
};
