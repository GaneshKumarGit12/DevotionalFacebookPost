import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, ExternalLink, RefreshCw, ShieldAlert, Upload } from "lucide-react";

import { api } from "../api/client";
import { useStudio } from "../store/useStudio";
import type { FbPage } from "../types";
import { DeityGrid } from "../components/DeityGrid";
import { OptionsPanel } from "../components/OptionsPanel";
import { ReferenceImageFrame, type ReferenceImageState } from "../components/ReferenceImageFrame";
import { ImagePreview } from "../components/ImagePreview";
import { CaptionEditor } from "../components/CaptionEditor";
import { HashtagChips } from "../components/HashtagChips";
import { PostActions } from "../components/PostActions";
import { ScheduleModal } from "../components/ScheduleModal";

interface CreatePageProps {
  pages: FbPage[];
}

export function CreatePage({ pages }: CreatePageProps) {
  const queryClient = useQueryClient();
  const [scheduleOpen, setScheduleOpen] = useState(false);
  const uploadInputRef = useRef<HTMLInputElement | null>(null);
  const [referenceImage, setReferenceImage] = useState<ReferenceImageState>({
    file: null,
    previewUrl: "",
    mode: "refine",
    saveToLibrary: false,
  });

  const selectedDeityId = useStudio((s) => s.selectedDeityId);
  const searchQuery = useStudio((s) => s.searchQuery);
  const activeGroup = useStudio((s) => s.activeGroup);
  const style = useStudio((s) => s.style);
  const size = useStudio((s) => s.size);
  const occasionId = useStudio((s) => s.occasionId);
  const language = useStudio((s) => s.language);
  const captionMode = useStudio((s) => s.captionMode);
  const addFrame = useStudio((s) => s.addFrame);
  const addMantraOverlay = useStudio((s) => s.addMantraOverlay);
  const addWatermark = useStudio((s) => s.addWatermark);
  const watermarkText = useStudio((s) => s.watermarkText);
  const includeAiDisclosure = useStudio((s) => s.includeAiDisclosure);
  const extraPrompt = useStudio((s) => s.extraPrompt);
  const selectedPageId = useStudio((s) => s.selectedPageId);

  const generationId = useStudio((s) => s.generationId);
  const generatedDeityId = useStudio((s) => s.generatedDeityId);
  const generatedOccasionId = useStudio((s) => s.generatedOccasionId);
  const imageUrl = useStudio((s) => s.imageUrl);
  const provider = useStudio((s) => s.provider);
  const seed = useStudio((s) => s.seed);
  const caption = useStudio((s) => s.caption);
  const hashtags = useStudio((s) => s.hashtags);
  const lastPostResult = useStudio((s) => s.lastPostResult);

  const selectDeity = useStudio((s) => s.selectDeity);
  const setSelectedPageId = useStudio((s) => s.setSelectedPageId);
  const setCaption = useStudio((s) => s.setCaption);
  const setHashtags = useStudio((s) => s.setHashtags);
  const addHashtag = useStudio((s) => s.addHashtag);
  const removeHashtag = useStudio((s) => s.removeHashtag);
  const loadGenerationIntoStudio = useStudio((s) => s.loadGenerationIntoStudio);
  const updateGeneratedImage = useStudio((s) => s.updateGeneratedImage);
  const setLastPostResult = useStudio((s) => s.setLastPostResult);
  const pushToast = useStudio((s) => s.pushToast);

  // Sync default Facebook page selection
  useEffect(() => {
    if (selectedPageId === null && pages.length > 0) {
      const def = pages.find((p) => p.is_default) || pages[0];
      setSelectedPageId(def.id);
    }
  }, [pages, selectedPageId, setSelectedPageId]);

  const { data: deities = [], isLoading: deitiesLoading } = useQuery({
    queryKey: ["deities", activeGroup, searchQuery],
    queryFn: () => api.getDeities({ group: activeGroup, q: searchQuery }),
  });

  const { data: occasions = [] } = useQuery({
    queryKey: ["occasions"],
    queryFn: api.getOccasions,
  });

  const { data: meta } = useQuery({
    queryKey: ["meta-options"],
    queryFn: api.getOptionsMeta,
  });

  // AUTO-SYNC: When user switches category pill (e.g. All -> Vishnu), if currently selected
  // deity (e.g. Hanuman) is NOT in this category, automatically select the matching deity
  // (e.g. Lord Vishnu) and update occasion + caption + hashtags immediately!
  useEffect(() => {
    if (deitiesLoading || deities.length === 0 || activeGroup === "All") return;
    const isCurrentVisible = deities.some((d) => d.id === selectedDeityId);
    if (!isCurrentVisible) {
      const exactMatch = deities.find(
        (d) =>
          d.id === activeGroup.toLowerCase() ||
          d.short_name.toLowerCase() === activeGroup.toLowerCase()
      );
      selectDeity(exactMatch || deities[0], occasions);
    }
  }, [activeGroup, deities, deitiesLoading, occasions, selectedDeityId, selectDeity]);

  const selectedDeity = deities.find((d) => d.id === selectedDeityId);

  const generateMutation = useMutation({
    mutationFn: () => {
      if (referenceImage.file) {
        return api.generateWithReference({
          file: referenceImage.file,
          deity_id: selectedDeityId,
          occasion_id: occasionId || null,
          style,
          size,
          language,
          caption_mode: captionMode,
          reference_mode: referenceImage.mode,
          extra_prompt: extraPrompt,
          add_frame: addFrame,
          add_mantra_overlay: addMantraOverlay,
          add_watermark: addWatermark,
          watermark_text: watermarkText,
          include_ai_disclosure: includeAiDisclosure,
          save_to_library: referenceImage.saveToLibrary,
          hashtag_count: 6,
        });
      }
      return api.generateFull({
        deity_id: selectedDeityId,
        occasion_id: occasionId || null,
        style,
        size,
        language,
        caption_mode: captionMode,
        extra_prompt: extraPrompt,
        add_frame: addFrame,
        add_mantra_overlay: addMantraOverlay,
        add_watermark: addWatermark,
        watermark_text: watermarkText,
        include_ai_disclosure: includeAiDisclosure,
        hashtag_count: 6,
      });
    },
    onSuccess: (gen) => {
      setLastPostResult(null);
      loadGenerationIntoStudio(gen);
      queryClient.invalidateQueries({ queryKey: ["generations"] });
      pushToast("success", `Generated ${gen.deity_name} post via ${gen.provider}`);
    },
    onError: (err: Error) => {
      pushToast("error", err.message || "Failed to generate devotional post");
    },
  });

  const regenerateImageMutation = useMutation({
    mutationFn: () =>
      api.regenerateImage({
        deity_id: selectedDeityId,
        style,
        size,
        extra_prompt: extraPrompt,
        add_frame: addFrame,
        add_mantra_overlay: addMantraOverlay,
        add_watermark: addWatermark,
        watermark_text: watermarkText,
        generation_id: generatedDeityId === selectedDeityId ? generationId : null,
      }),
    onSuccess: (res) => {
      updateGeneratedImage(res.image_url, res.provider, res.seed);
      queryClient.invalidateQueries({ queryKey: ["generations"] });
      pushToast("success", `Fresh artwork created (seed ${res.seed})`);
    },
    onError: (err: Error) => {
      pushToast("error", err.message || "Could not regenerate image");
    },
  });

  const rewriteCaptionMutation = useMutation({
    mutationFn: (override?: { occId?: string; lang?: string }) =>
      api.rewriteCaption({
        deity_id: selectedDeityId,
        occasion_id: (override?.occId ?? occasionId) || null,
        language: override?.lang ?? language,
        mode: captionMode,
        include_ai_disclosure: includeAiDisclosure,
        hashtag_count: 6,
      }),
    onSuccess: (res) => {
      setCaption(res.caption);
      setHashtags(res.hashtags);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  // Also refresh localized Telugu/English/Hindi caption automatically whenever deity changes
  useEffect(() => {
    if (!selectedDeityId || generatedDeityId === selectedDeityId) return;
    rewriteCaptionMutation.mutate({ occId: occasionId, lang: language });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedDeityId]);

  const refreshTagsMutation = useMutation({
    mutationFn: () => api.refreshHashtags(selectedDeityId, occasionId || null, 6),
    onSuccess: (res) => {
      setHashtags(res.hashtags);
      pushToast("info", "Viral hashtags refreshed");
    },
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) =>
      api.uploadCustomImage({
        file,
        deity_id: selectedDeityId,
        occasion_id: occasionId || null,
        language,
        size,
        add_frame: addFrame,
        add_mantra_overlay: addMantraOverlay,
        add_watermark: addWatermark,
        watermark_text: watermarkText,
      }),
    onSuccess: (gen) => {
      setLastPostResult(null);
      loadGenerationIntoStudio(gen);
      queryClient.invalidateQueries({ queryKey: ["generations"] });
      pushToast("success", `Loaded your custom ${gen.deity_name} photo!`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const postNowMutation = useMutation({
    mutationFn: async () => {
      if (!selectedPageId) {
        throw new Error("Please configure a Facebook Page in Settings first.");
      }

      // Require user to review a generated or uploaded image matching the active deity before posting
      if (!generationId || !imageUrl || generatedDeityId !== selectedDeityId) {
        throw new Error(
          `Please click "Generate Image & Caption" (or Upload a photo) for ${selectedDeity?.name || selectedDeityId} and review the artwork before posting.`
        );
      }

      return api.postNow({
        generation_id: generationId,
        page_id: selectedPageId,
        caption,
        hashtags,
      });
    },
    onSuccess: (res) => {
      setLastPostResult(res);
      queryClient.invalidateQueries({ queryKey: ["generations"] });
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      pushToast(
        "success",
        res.verified_in_feed
          ? `Published & verified live on ${res.page_name}!`
          : `Submitted to ${res.page_name} — check proof preview below.`
      );
    },
    onError: (err: Error) => {
      pushToast("error", err.message || "Facebook publishing failed");
    },
  });

  const scheduleMutation = useMutation({
    mutationFn: async (scheduledAtIso: string) => {
      if (!selectedPageId) {
        throw new Error("Select a Facebook Page first.");
      }
      let activeGenId = generationId;
      let activeCaption = caption;
      let activeHashtags = hashtags;
      if (!activeGenId || generatedDeityId !== selectedDeityId) {
        const freshGen = await api.generateFull({
          deity_id: selectedDeityId,
          occasion_id: occasionId || null,
          style,
          size,
          language,
          caption_mode: captionMode,
          add_frame: addFrame,
          add_mantra_overlay: addMantraOverlay,
          add_watermark: addWatermark,
          watermark_text: watermarkText,
        });
        loadGenerationIntoStudio(freshGen);
        activeGenId = freshGen.id;
        activeCaption = freshGen.caption;
        activeHashtags = freshGen.hashtags;
      }
      return api.schedulePost({
        generation_id: activeGenId,
        page_id: selectedPageId,
        scheduled_at: scheduledAtIso,
        caption: activeCaption,
        hashtags: activeHashtags,
      });
    },
    onSuccess: (res) => {
      setScheduleOpen(false);
      queryClient.invalidateQueries({ queryKey: ["generations"] });
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      pushToast("success", `Scheduled for ${res.page_name}`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const handleDownload = () => {
    if (!imageUrl) {
      pushToast("info", "Generate an image first to download.");
      return;
    }
    const a = document.createElement("a");
    a.href = imageUrl;
    a.download = `${selectedDeityId}_devotional.jpg`;
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const handleCopyCaption = async () => {
    const full = `${caption.trim()}\n\n${hashtags.join(" ")}`.trim();
    try {
      await navigator.clipboard.writeText(full);
      pushToast("success", "Caption & hashtags copied to clipboard");
    } catch {
      pushToast("error", "Clipboard access blocked by browser");
    }
  };

  const isBusyImage =
    generateMutation.isPending ||
    regenerateImageMutation.isPending ||
    (postNowMutation.isPending && generatedDeityId !== selectedDeityId);

  const activePage = pages.find((p) => p.id === selectedPageId) || pages[0];

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-5">
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* STEP 1 — Left Column Card */}
        <section className="lg:col-span-5 studio-card p-5 space-y-4">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-wider text-[#5A87B8]">
              Step 1
            </p>
            <h1 className="text-xl font-bold text-[#0F2442] mt-0.5">Select Deity</h1>
          </div>

          <DeityGrid deities={deities} occasions={occasions} loading={deitiesLoading} />

          <ReferenceImageFrame
            value={referenceImage}
            deityShortName={selectedDeity?.short_name || selectedDeityId}
            onChange={setReferenceImage}
            onNotify={pushToast}
          />

          <OptionsPanel
            occasions={occasions}
            selectedDeity={selectedDeity}
            meta={meta}
            isGenerating={generateMutation.isPending}
            onGenerate={() => generateMutation.mutate()}
            onOccasionOrLanguageChange={(nextOccId, nextLang) =>
              rewriteCaptionMutation.mutate({ occId: nextOccId, lang: nextLang })
            }
          />
        </section>

        {/* STEP 2 — Right Column Card */}
        <section className="lg:col-span-7 studio-card p-5 sm:p-6 space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-wider text-[#5A87B8]">
                Step 2
              </p>
              <h2 className="text-xl font-bold text-[#0F2442] mt-0.5">
                Preview &amp; Post{" "}
                {selectedDeity ? (
                  <span className="text-sm font-semibold text-[#0B6BCB] ml-1">
                    • {selectedDeity.name}
                  </span>
                ) : null}
              </h2>
            </div>

            <div className="flex items-center gap-2">
              <input
                ref={uploadInputRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) uploadMutation.mutate(file);
                  e.target.value = "";
                }}
              />
              <button
                type="button"
                disabled={uploadMutation.isPending}
                onClick={() => uploadInputRef.current?.click()}
                title="Upload your own sacred devotional photo"
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[#D4E6F8] bg-white hover:bg-[#F1F8FE] text-xs font-semibold text-[#0B6BCB] disabled:opacity-50 transition-colors cursor-pointer"
              >
                <Upload className="w-3.5 h-3.5" />
                Upload
              </button>
              <button
                type="button"
                disabled={isBusyImage}
                onClick={() =>
                  generationId && generatedDeityId === selectedDeityId
                    ? regenerateImageMutation.mutate()
                    : generateMutation.mutate()
                }
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#D4E6F8] bg-white hover:bg-[#F1F8FE] text-xs font-semibold text-[#0B6BCB] disabled:opacity-50 transition-colors cursor-pointer"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${isBusyImage ? "animate-spin" : ""}`} />
                Regenerate
              </button>
              <button
                type="button"
                onClick={handleDownload}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#D4E6F8] bg-white hover:bg-[#F1F8FE] text-xs font-semibold text-[#0B6BCB] transition-colors cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                Download
              </button>
            </div>
          </div>

          {/* Side-by-side Image Preview & Editable Caption */}
          <div className="grid grid-cols-1 md:grid-cols-12 gap-5 items-stretch">
            <div className="md:col-span-5">
              <ImagePreview
                imageUrl={imageUrl}
                deityName={selectedDeity?.name || selectedDeityId}
                provider={provider}
                seed={seed}
                generationId={generationId}
                isLoading={isBusyImage}
                onNewSeed={() =>
                  generationId && generatedDeityId === selectedDeityId
                    ? regenerateImageMutation.mutate()
                    : generateMutation.mutate()
                }
              />
            </div>

            <div className="md:col-span-7 flex flex-col">
              <CaptionEditor
                caption={caption}
                onChange={setCaption}
                onRewrite={() => rewriteCaptionMutation.mutate({})}
                onCopy={handleCopyCaption}
                isRewriting={rewriteCaptionMutation.isPending}
              />
            </div>
          </div>

          {/* Hashtags Chips Row */}
          <HashtagChips
            hashtags={hashtags}
            onAdd={addHashtag}
            onRemove={removeHashtag}
            onRefresh={() => refreshTagsMutation.mutate()}
            isRefreshing={refreshTagsMutation.isPending}
          />

          {/* Bottom Page Picker + Schedule / Post Now */}
          <PostActions
            pages={pages}
            selectedPageId={selectedPageId}
            onSelectPage={setSelectedPageId}
            onOpenSchedule={() => setScheduleOpen(true)}
            onPostNow={() => postNowMutation.mutate()}
            isPosting={postNowMutation.isPending}
            canPublish={Boolean(pages.length > 0 && selectedDeityId)}
          />

          {/* Live Facebook Post Verification & Proof Review Banner */}
          {lastPostResult && (
            <div
              className={`rounded-2xl border p-4 flex flex-col sm:flex-row items-start sm:items-center gap-4 ${
                lastPostResult.verified_in_feed
                  ? "bg-emerald-50/70 border-emerald-200"
                  : "bg-sky-50/80 border-[#C8E2FA]"
              }`}
            >
              {lastPostResult.proof_screenshot_url && (
                <a
                  href={lastPostResult.proof_screenshot_url}
                  target="_blank"
                  rel="noreferrer"
                  className="shrink-0 block rounded-xl overflow-hidden border border-white shadow-sm w-28 h-20 bg-white"
                  title="Click to open full Facebook Page proof screenshot"
                >
                  <img
                    src={lastPostResult.proof_screenshot_url}
                    alt="Facebook Page post verification proof"
                    className="w-full h-full object-cover"
                  />
                </a>
              )}
              <div className="flex-1 min-w-0 space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  {lastPostResult.verified_in_feed ? (
                    <span className="inline-flex items-center gap-1 text-xs font-bold text-emerald-700">
                      <CheckCircle2 className="w-4 h-4" />
                      Post Verified on {lastPostResult.page_name} Page
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-xs font-bold text-[#0B6BCB]">
                      <ShieldAlert className="w-4 h-4" />
                      Post Submitted to {lastPostResult.page_name}
                    </span>
                  )}
                </div>
                <p className="text-xs text-[#3B526E] leading-relaxed">
                  {lastPostResult.verification_note || "Published successfully to your Facebook Page."}
                </p>
                {activePage?.page_url && (
                  <a
                    href={activePage.page_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-xs font-semibold text-[#0B6BCB] hover:underline"
                  >
                    Open Facebook Page
                    <ExternalLink className="w-3 h-3" />
                  </a>
                )}
              </div>
            </div>
          )}
        </section>
      </div>

      <ScheduleModal
        open={scheduleOpen}
        onClose={() => setScheduleOpen(false)}
        onConfirm={(iso) => scheduleMutation.mutate(iso)}
        isSubmitting={scheduleMutation.isPending}
      />
    </div>
  );
}
