import { create } from "zustand";
import type { Deity, Generation, Occasion, ScheduledPost, TabKey } from "../types";

export interface ToastItem {
  id: string;
  kind: "success" | "error" | "info";
  message: string;
}

const WEEKDAY_TO_OCCASION: Record<string, string> = {
  monday: "monday_shiva",
  tuesday: "tuesday_hanuman",
  wednesday: "wednesday_ganesha",
  thursday: "thursday_sai",
  friday: "friday_lakshmi",
  saturday: "saturday_shani",
  sunday: "sunday_surya",
};

export function pickBestOccasionForDeity(deity: Deity, occasions: Occasion[]): string {
  // 1. Direct deity default occasion match (e.g. vishnu -> ekadashi, hanuman -> tuesday_hanuman, shiva -> monday_shiva)
  const direct = occasions.find((o) => o.default_deity_id === deity.id);
  if (direct) return direct.id;

  // 2. Match by primary weekday of the deity
  const rawDay = (deity.weekday || "").split(",")[0].trim().toLowerCase();
  const byWeekday = WEEKDAY_TO_OCCASION[rawDay];
  if (byWeekday && occasions.some((o) => o.id === byWeekday)) {
    return byWeekday;
  }

  // 3. Fallback to Daily Good Morning
  return occasions.some((o) => o.id === "daily_good_morning")
    ? "daily_good_morning"
    : occasions[0]?.id || "daily_good_morning";
}

function buildInitialHashtags(deity: Deity, occasion?: Occasion): string[] {
  const tags: string[] = [];
  const seen = new Set<string>();
  const push = (t: string) => {
    const clean = t.trim().startsWith("#") ? t.trim() : `#${t.trim()}`;
    if (!clean || clean === "#") return;
    if (seen.has(clean.toLowerCase())) return;
    seen.add(clean.toLowerCase());
    tags.push(clean);
  };
  (deity.hashtags || []).slice(0, 4).forEach(push);
  (occasion?.hashtags || []).slice(0, 2).forEach(push);
  ["#Bhakti", "#Devotional", "#SanatanaDharma"].forEach(push);
  return tags.slice(0, 6);
}

interface StudioState {
  activeTab: TabKey;
  selectedDeityId: string;
  searchQuery: string;
  activeGroup: string;
  style: string;
  size: string;
  occasionId: string;
  language: string;
  captionMode: "template" | "llm";
  addFrame: boolean;
  addMantraOverlay: boolean;
  addWatermark: boolean;
  watermarkText: string;
  includeAiDisclosure: boolean;
  extraPrompt: string;
  selectedPageId: number | null;

  // Current Studio draft (Step 2)
  generationId: number | null;
  generatedDeityId: string | null;
  generatedOccasionId: string | null;
  imageUrl: string;
  provider: string;
  seed: number | null;
  caption: string;
  hashtags: string[];
  lastPostResult: ScheduledPost | null;

  toasts: ToastItem[];

  setActiveTab: (tab: TabKey) => void;
  selectDeity: (deity: Deity, occasions?: Occasion[]) => void;
  setSearchQuery: (q: string) => void;
  setActiveGroup: (g: string) => void;
  setStyle: (s: string) => void;
  setSize: (s: string) => void;
  setOccasionId: (o: string) => void;
  setLanguage: (l: string) => void;
  setCaptionMode: (m: "template" | "llm") => void;
  setAddFrame: (v: boolean) => void;
  setAddMantraOverlay: (v: boolean) => void;
  setAddWatermark: (v: boolean) => void;
  setWatermarkText: (v: string) => void;
  setIncludeAiDisclosure: (v: boolean) => void;
  setExtraPrompt: (v: string) => void;
  setSelectedPageId: (id: number | null) => void;

  setCaption: (c: string) => void;
  setHashtags: (tags: string[]) => void;
  addHashtag: (tag: string) => void;
  removeHashtag: (tag: string) => void;
  loadGenerationIntoStudio: (gen: Generation) => void;
  updateGeneratedImage: (imageUrl: string, provider: string, seed: number) => void;
  setLastPostResult: (post: ScheduledPost | null) => void;
  pushToast: (kind: ToastItem["kind"], message: string) => void;
  dismissToast: (id: string) => void;
}

export const useStudio = create<StudioState>((set) => ({
  activeTab: "create",
  selectedDeityId: "hanuman",
  searchQuery: "",
  activeGroup: "All",
  style: "Traditional Tanjore",
  size: "1080x1080",
  occasionId: "tuesday_hanuman",
  language: "Telugu",
  captionMode: "template",
  addFrame: false,
  addMantraOverlay: false,
  addWatermark: false,
  watermarkText: "Devotional Post Studio",
  includeAiDisclosure: false,
  extraPrompt: "",
  selectedPageId: null,

  generationId: null,
  generatedDeityId: null,
  generatedOccasionId: null,
  imageUrl: "",
  provider: "",
  seed: null,
  caption:
    "Good Morning! Jai Sri Hanuman 🙏\n\n[Devotional message appears here]\n\nMantra: ॐ श्री हनुमते नमः\nMay Bajrangbali bless you with strength and peace today.",
  hashtags: ["#JaiHanuman", "#Bajrangbali", "#SankatMochan", "#TuesdayBlessings", "#Bhakti"],
  lastPostResult: null,

  toasts: [],

  setActiveTab: (activeTab) => set({ activeTab }),

  selectDeity: (deity, occasions = []) =>
    set((state) => {
      const switchedDeity = state.selectedDeityId !== deity.id;
      const nextOccasionId = occasions.length
        ? pickBestOccasionForDeity(deity, occasions)
        : state.occasionId;
      const matchedOcc = occasions.find((o) => o.id === nextOccasionId);

      // Always clear previous deity's generated image & draft when switching deities
      // so stale Hanuman artwork never lingers after selecting Vishnu or another deity!
      return {
        selectedDeityId: deity.id,
        occasionId: switchedDeity ? nextOccasionId : state.occasionId,
        generationId: switchedDeity ? null : state.generationId,
        generatedDeityId: switchedDeity ? null : state.generatedDeityId,
        generatedOccasionId: switchedDeity ? null : state.generatedOccasionId,
        imageUrl: switchedDeity ? "" : state.imageUrl,
        provider: switchedDeity ? "" : state.provider,
        seed: switchedDeity ? null : state.seed,
        lastPostResult: switchedDeity ? null : state.lastPostResult,
        caption: switchedDeity
          ? `🌅 ${matchedOcc?.greeting || "Good Morning!"} Jai ${deity.name} 🙏\n\nMay the divine grace of ${deity.name} bring peace, clarity, and auspicious blessings to your home today.\n\n🕉️ Mantra: ${deity.mantra}\n✨ May ${deity.short_name} bless you and your family with harmony and strength.`
          : state.caption,
        hashtags: switchedDeity ? buildInitialHashtags(deity, matchedOcc) : state.hashtags,
      };
    }),

  setSearchQuery: (searchQuery) => set({ searchQuery }),
  setActiveGroup: (activeGroup) => set({ activeGroup }),
  setStyle: (style) => set({ style }),
  setSize: (size) => set({ size }),
  setOccasionId: (occasionId) => set({ occasionId }),
  setLanguage: (language) => set({ language }),
  setCaptionMode: (captionMode) => set({ captionMode }),
  setAddFrame: (addFrame) => set({ addFrame }),
  setAddMantraOverlay: (addMantraOverlay) => set({ addMantraOverlay }),
  setAddWatermark: (addWatermark) => set({ addWatermark }),
  setWatermarkText: (watermarkText) => set({ watermarkText }),
  setIncludeAiDisclosure: (includeAiDisclosure) => set({ includeAiDisclosure }),
  setExtraPrompt: (extraPrompt) => set({ extraPrompt }),
  setSelectedPageId: (selectedPageId) => set({ selectedPageId }),

  setCaption: (caption) => set({ caption }),
  setHashtags: (hashtags) => set({ hashtags }),

  addHashtag: (raw) =>
    set((state) => {
      const cleaned = raw.trim().replace(/\s+/g, "");
      if (!cleaned) return state;
      const tag = cleaned.startsWith("#") ? cleaned : `#${cleaned}`;
      if (state.hashtags.some((h) => h.toLowerCase() === tag.toLowerCase())) return state;
      return { hashtags: [...state.hashtags, tag] };
    }),

  removeHashtag: (tag) =>
    set((state) => ({
      hashtags: state.hashtags.filter((h) => h !== tag),
    })),

  loadGenerationIntoStudio: (gen) =>
    set({
      selectedDeityId: gen.deity_id,
      occasionId: gen.occasion_id || "daily_good_morning",
      style: gen.style,
      size: gen.size,
      language: gen.language,
      generationId: gen.id,
      generatedDeityId: gen.deity_id,
      generatedOccasionId: gen.occasion_id || "daily_good_morning",
      imageUrl: gen.image_url,
      provider: gen.provider,
      seed: gen.seed,
      caption: gen.caption,
      hashtags: gen.hashtags,
      activeTab: "create",
    }),

  updateGeneratedImage: (imageUrl, provider, seed) =>
    set((state) => ({
      imageUrl,
      provider,
      seed,
      generatedDeityId: state.selectedDeityId,
      generatedOccasionId: state.occasionId,
    })),

  setLastPostResult: (lastPostResult) => set({ lastPostResult }),

  pushToast: (kind, message) => {
    const id = `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
    set((state) => ({ toasts: [...state.toasts, { id, kind, message }] }));
    setTimeout(() => {
      set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) }));
    }, 5000);
  },

  dismissToast: (id) =>
    set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) })),
}));
