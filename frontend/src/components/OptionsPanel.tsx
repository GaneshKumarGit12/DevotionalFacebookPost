import { useMemo, useState } from "react";
import { ChevronDown, ChevronUp, Loader2, Sparkles } from "lucide-react";
import type { Deity, Occasion, StudioOptionsMeta } from "../types";
import { useStudio } from "../store/useStudio";

interface OptionsPanelProps {
  occasions: Occasion[];
  selectedDeity?: Deity;
  meta?: StudioOptionsMeta;
  isGenerating: boolean;
  onGenerate: () => void;
  onOccasionOrLanguageChange: (nextOccasionId: string, nextLanguage: string) => void;
}

const DEFAULT_STYLES = [
  "Traditional Tanjore",
  "Raja Ravi Varma",
  "Modern Digital Art",
  "Temple Murti",
  "Pichwai / Madhubani",
  "Minimal Wallpaper",
  "3D Realistic",
];

const DEFAULT_SIZES = [
  { value: "1080x1080", label: "1080 × 1080" },
  { value: "1080x1350", label: "1080 × 1350" },
  { value: "1200x630", label: "1200 × 630" },
  { value: "1080x1920", label: "1080 × 1920" },
];

const DEFAULT_LANGUAGES = [
  "Telugu",
  "English",
  "Hindi",
  "Tamil",
  "Kannada",
  "Malayalam",
  "Marathi",
  "Bengali",
  "Gujarati",
  "Odia",
  "Punjabi",
  "Tenglish",
  "Hinglish",
];

export function OptionsPanel({
  occasions,
  selectedDeity,
  meta,
  isGenerating,
  onGenerate,
  onOccasionOrLanguageChange,
}: OptionsPanelProps) {
  const style = useStudio((s) => s.style);
  const size = useStudio((s) => s.size);
  const occasionId = useStudio((s) => s.occasionId);
  const language = useStudio((s) => s.language);
  const captionMode = useStudio((s) => s.captionMode);
  const addFrame = useStudio((s) => s.addFrame);
  const addMantraOverlay = useStudio((s) => s.addMantraOverlay);
  const addWatermark = useStudio((s) => s.addWatermark);
  const includeAiDisclosure = useStudio((s) => s.includeAiDisclosure);
  const extraPrompt = useStudio((s) => s.extraPrompt);

  const setStyle = useStudio((s) => s.setStyle);
  const setSize = useStudio((s) => s.setSize);
  const setOccasionId = useStudio((s) => s.setOccasionId);
  const setLanguage = useStudio((s) => s.setLanguage);
  const setCaptionMode = useStudio((s) => s.setCaptionMode);
  const setAddFrame = useStudio((s) => s.setAddFrame);
  const setAddMantraOverlay = useStudio((s) => s.setAddMantraOverlay);
  const setAddWatermark = useStudio((s) => s.setAddWatermark);
  const setIncludeAiDisclosure = useStudio((s) => s.setIncludeAiDisclosure);
  const setExtraPrompt = useStudio((s) => s.setExtraPrompt);

  const [showAdvanced, setShowAdvanced] = useState(false);

  const styles = meta?.styles?.length ? meta.styles : DEFAULT_STYLES;
  const sizes = meta?.sizes?.length ? meta.sizes : DEFAULT_SIZES;
  const languages = meta?.languages?.length ? meta.languages : DEFAULT_LANGUAGES;

  // Place occasions best suited for the selected deity right at the top of the dropdown
  const { recommendedOccasions, otherOccasions } = useMemo(() => {
    if (!selectedDeity) return { recommendedOccasions: [] as Occasion[], otherOccasions: occasions };
    const weekdays = (selectedDeity.weekday || "")
      .toLowerCase()
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const rec: Occasion[] = [];
    const rest: Occasion[] = [];
    for (const o of occasions) {
      const isDirect = o.default_deity_id === selectedDeity.id;
      const isDaily = o.id === "daily_good_morning";
      const isWeekdayMatch = weekdays.some((w) => o.tithi_or_date.toLowerCase().includes(w));
      const isGroupMatch =
        selectedDeity.filter_group === "Vishnu" &&
        ["ekadashi", "vaikunta_ekadashi", "thursday_sai", "krishna_janmashtami", "sri_rama_navami"].includes(o.id);
      if (isDirect || isDaily || isWeekdayMatch || isGroupMatch) {
        rec.push(o);
      } else {
        rest.push(o);
      }
    }
    return { recommendedOccasions: rec, otherOccasions: rest };
  }, [occasions, selectedDeity]);

  return (
    <div className="space-y-4 pt-4 border-t border-[#EAF2FA]">
      {/* 2x2 Dropdown Grid matching uploaded design */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
        <div>
          <label htmlFor="style-select" className="block text-xs font-medium text-[#5C728D] mb-1.5">
            Style
          </label>
          <select
            id="style-select"
            value={style}
            onChange={(e) => setStyle(e.target.value)}
            className="studio-select w-full px-3 py-2.5 text-sm"
          >
            {styles.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="size-select" className="block text-xs font-medium text-[#5C728D] mb-1.5">
            Size
          </label>
          <select
            id="size-select"
            value={size}
            onChange={(e) => setSize(e.target.value)}
            className="studio-select w-full px-3 py-2.5 text-sm"
          >
            {sizes.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="occasion-select" className="block text-xs font-medium text-[#5C728D] mb-1.5">
            Occasion
          </label>
          <select
            id="occasion-select"
            value={occasionId}
            onChange={(e) => {
              const next = e.target.value;
              setOccasionId(next);
              onOccasionOrLanguageChange(next, language);
            }}
            className="studio-select w-full px-3 py-2.5 text-sm"
          >
            {recommendedOccasions.length > 0 && (
              <optgroup label={`Best for ${selectedDeity?.short_name || "Selected Deity"}`}>
                {recommendedOccasions.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.name}
                  </option>
                ))}
              </optgroup>
            )}
            <optgroup label="All Occasions & Festivals">
              {otherOccasions.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </optgroup>
          </select>
        </div>

        <div>
          <label htmlFor="language-select" className="block text-xs font-medium text-[#5C728D] mb-1.5">
            Language
          </label>
          <select
            id="language-select"
            value={language}
            onChange={(e) => {
              const next = e.target.value;
              setLanguage(next);
              onOccasionOrLanguageChange(occasionId, next);
            }}
            className="studio-select w-full px-3 py-2.5 text-sm"
          >
            {languages.map((lang) => (
              <option key={lang} value={lang}>
                {lang}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Subtle Collapsible Finishing Options */}
      <div>
        <button
          type="button"
          onClick={() => setShowAdvanced((v) => !v)}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[#0B6BCB] hover:text-[#0859AC] cursor-pointer"
        >
          {showAdvanced ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          {showAdvanced ? "Hide finishing options" : "Frame, mantra overlay & AI options"}
        </button>

        {showAdvanced && (
          <div className="mt-2.5 p-3.5 rounded-xl bg-[#F6FAFE] border border-[#E1EFFB] space-y-3">
            <div className="grid grid-cols-2 gap-2.5 text-xs text-[#2B4666]">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={addFrame}
                  onChange={(e) => setAddFrame(e.target.checked)}
                  className="rounded border-sky-300 text-[#0B6BCB] focus:ring-sky-400"
                />
                Gold Temple Frame
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={addMantraOverlay}
                  onChange={(e) => setAddMantraOverlay(e.target.checked)}
                  className="rounded border-sky-300 text-[#0B6BCB] focus:ring-sky-400"
                />
                Mantra Banner
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={addWatermark}
                  onChange={(e) => setAddWatermark(e.target.checked)}
                  className="rounded border-sky-300 text-[#0B6BCB] focus:ring-sky-400"
                />
                Page Watermark
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeAiDisclosure}
                  onChange={(e) => setIncludeAiDisclosure(e.target.checked)}
                  className="rounded border-sky-300 text-[#0B6BCB] focus:ring-sky-400"
                />
                AI Art Note
              </label>
            </div>

            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="text-[#5C728D] font-medium">Caption Engine</span>
              <div className="inline-flex rounded-lg border border-[#D4E6F7] bg-white p-0.5">
                <button
                  type="button"
                  onClick={() => setCaptionMode("template")}
                  className={`px-2.5 py-1 rounded-md font-medium cursor-pointer ${
                    captionMode === "template"
                      ? "bg-[#0B6BCB] text-white"
                      : "text-[#4D6480] hover:text-[#0B6BCB]"
                  }`}
                >
                  Templates
                </button>
                <button
                  type="button"
                  onClick={() => setCaptionMode("llm")}
                  className={`px-2.5 py-1 rounded-md font-medium cursor-pointer ${
                    captionMode === "llm"
                      ? "bg-[#0B6BCB] text-white"
                      : "text-[#4D6480] hover:text-[#0B6BCB]"
                  }`}
                >
                  LLM (Free)
                </button>
              </div>
            </div>

            <div>
              <input
                type="text"
                value={extraPrompt}
                onChange={(e) => setExtraPrompt(e.target.value)}
                placeholder="Optional sacred detail (e.g., blooming white lotuses, sunrise temple bells)"
                className="studio-input w-full px-3 py-2 text-xs"
              />
            </div>
          </div>
        )}
      </div>

      {/* Primary Generate Button matching attached design */}
      <button
        type="button"
        disabled={isGenerating}
        onClick={onGenerate}
        className="w-full py-3.5 px-5 rounded-xl font-semibold text-sm text-white bg-gradient-to-r from-[#0284C7] via-[#0B6BCB] to-[#1D70D8] hover:from-[#0369A1] hover:via-[#0859AC] hover:to-[#1758B0] active:scale-[0.99] disabled:opacity-65 disabled:cursor-not-allowed shadow-[0_8px_20px_-6px_rgba(11,107,203,0.48)] transition-all flex items-center justify-center gap-2 cursor-pointer"
      >
        {isGenerating ? (
          <>
            <Loader2 className="w-4 h-4 animate-spin" />
            Generating Sacred Artwork &amp; Caption...
          </>
        ) : (
          <>
            <Sparkles className="w-4 h-4" />
            Generate Image &amp; Caption
          </>
        )}
      </button>
    </div>
  );
}
