import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  ArrowRight,
  CalendarDays,
  CheckCheck,
  CheckCircle2,
  Clock,
  DownloadCloud,
  ExternalLink,
  Eye,
  Fingerprint,
  Globe,
  Images,
  ImageUp,
  Loader2,
  Play,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  Terminal,
  Trash2,
  Wand2,
  XCircle,
  Zap,
} from "lucide-react";

import { api } from "../api/client";
import { useStudio } from "../store/useStudio";
import type { FbPage } from "../types";

interface SchedulePageProps {
  pages: FbPage[];
}

const IST_SLOTS_DISPLAY = [
  { key: "night", title: "Night Slot", window: "10:00 PM – 2:00 AM IST", badge: "Shayan Aarti & Night" },
  { key: "brahma_muhurta", title: "Brahma Muhurta", window: "2:00 AM – 6:00 AM IST", badge: "Pre-Dawn Sacred Hours" },
  { key: "morning", title: "Morning Slot", window: "6:00 AM – 10:00 AM IST", badge: "Suprabhatam & Darshan" },
];

const FREE_SOURCE_OPTIONS = [
  {
    id: "google_images",
    label: 'Google Images ("Hindu Deities")',
    url: "https://www.google.com/imghp",
  },
  {
    id: "bing_images",
    label: 'Bing Images ("Hindu Deities 4K")',
    url: "https://www.bing.com/images",
  },
  {
    id: "pixabay_images",
    label: "Pixabay Hindu God Images",
    url: "https://pixabay.com/images/search/hindu%20god/",
  },
  {
    id: "pixabay_photos",
    label: "Pixabay Hindu God Photos",
    url: "https://pixabay.com/photos/search/hindu-god/",
  },
  {
    id: "unsplash",
    label: "Unsplash Hindu Deity Photos",
    url: "https://unsplash.com/s/photos/hindu-deity",
  },
];

export function SchedulePage({ pages }: SchedulePageProps) {
  const queryClient = useQueryClient();
  const pushToast = useStudio((s) => s.pushToast);
  const language = useStudio((s) => s.language);

  const [selectedPageId, setSelectedPageId] = useState<number>(() => pages[0]?.id ?? 1);
  const [batchCount, setBatchCount] = useState(10);
  const [batchLanguage, setBatchLanguage] = useState(language || "Telugu");
  const [batchSize, setBatchSize] = useState("1080x1350");
  const [sourceMode, setSourceMode] = useState<"best_quality" | "refined_reference">("best_quality");
  const [dlSources, setDlSources] = useState<string[]>([
    "google_images",
    "bing_images",
  ]);
  const [dlGoogleQuery, setDlGoogleQuery] = useState("Hindu Deities");
  const [dlBingQuery, setDlBingQuery] = useState("Hindu Deities 4K");
  const [dlUseLiveBrowser, setDlUseLiveBrowser] = useState(true);
  const [dlShowBrowser, setDlShowBrowser] = useState(true);
  const [dlFormat, setDlFormat] = useState("1080x1350");
  const [dlOnlyMissing, setDlOnlyMissing] = useState(true);
  const [dlPerDeity, setDlPerDeity] = useState(2);
  const [cyclePacingMins, setCyclePacingMins] = useState(5);
  const [cycleDailyCap, setCycleDailyCap] = useState(10);
  const [cycleAutoRegen, setCycleAutoRegen] = useState(true);
  const [cycleIstOnly, setCycleIstOnly] = useState(true);
  const [cycleAutoShutdown, setCycleAutoShutdown] = useState(true);
  const [windowStartIst, setWindowStartIst] = useState("22:00");
  const [windowEndIst, setWindowEndIst] = useState("10:00");
  const [galleryTab, setGalleryTab] = useState<"all" | "recent">("all");
  const [galleryDeity, setGalleryDeity] = useState("all");
  const [galleryExpanded, setGalleryExpanded] = useState(true);
  const [galleryVersion, setGalleryVersion] = useState(() => Date.now());
  const [replacingGenId, setReplacingGenId] = useState<number | null>(null);
  const [recreatingGenId, setRecreatingGenId] = useState<number | null>(null);
  const replaceInputRef = useRef<HTMLInputElement | null>(null);
  const gallerySectionRef = useRef<HTMLElement | null>(null);
  const batchSectionRef = useRef<HTMLElement | null>(null);
  const schedulerSectionRef = useRef<HTMLElement | null>(null);
  const prevDlStatusRef = useRef<string>("idle");
  const prevDlSavedRef = useRef<number>(0);
  const prevSchedRunRef = useRef<string>("idle");

  const activePageId = selectedPageId || pages[0]?.id || 1;

  const toggleDlSource = (srcId: string) => {
    setDlSources((prev) => {
      if (prev.includes(srcId)) {
        return prev.length > 1 ? prev.filter((s) => s !== srcId) : prev;
      }
      return [...prev, srcId];
    });
  };

  const { data: posts = [], isLoading: postsLoading } = useQuery({
    queryKey: ["schedule"],
    queryFn: api.getSchedule,
  });

  const { data: reviewData, isLoading: reviewLoading } = useQuery({
    queryKey: ["batch-review"],
    queryFn: api.getBatchReview,
  });

  const { data: batchStatus } = useQuery({
    queryKey: ["batch-status"],
    queryFn: api.getBatchStatus,
  });

  const { data: heldData } = useQuery({
    queryKey: ["held-deities"],
    queryFn: api.getHeldDeities,
  });

  const { data: refSummary } = useQuery({
    queryKey: ["ref-summary"],
    queryFn: () => api.getReferenceSummary(),
  });

  const { data: dlStatus } = useQuery({
    queryKey: ["ref-download-status"],
    queryFn: api.getReferenceDownloadStatus,
    refetchInterval: (q) => (q.state.data?.status === "running" ? 1500 : false),
  });

  const { data: schedulerLive } = useQuery({
    queryKey: ["scheduler-live"],
    queryFn: api.getSchedulerLive,
    refetchInterval: (q) =>
      q.state.data?.active_run?.status === "running" || q.state.data?.auto_cycle?.enabled
        ? 1500
        : 6000,
  });

  useEffect(() => {
    const curRun = schedulerLive?.active_run?.status || "idle";
    if (prevSchedRunRef.current === "running" && curRun === "completed") {
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      pushToast(
        "success",
        `Scheduled Facebook post completed: ${schedulerLive?.completed_post?.deity_name || "Devotional Post"} is live!`
      );
    } else if (prevSchedRunRef.current === "running" && curRun === "failed") {
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      pushToast("error", schedulerLive?.active_run?.error || "Scheduled run failed — inspect step log.");
    }
    prevSchedRunRef.current = curRun;
  }, [
    schedulerLive?.active_run?.status,
    schedulerLive?.active_run?.error,
    schedulerLive?.completed_post?.deity_name,
    queryClient,
    pushToast,
  ]);

  const runScheduleNowMutation = useMutation({
    mutationFn: (opts?: { mode?: "run_next" | "check_due"; post_id?: number }) =>
      api.runScheduleNow(opts),
    onSuccess: (_res, opts) => {
      queryClient.invalidateQueries({ queryKey: ["scheduler-live"] });
      if (opts?.mode === "check_due") {
        pushToast("info", "Checked due scheduled posts immediately.");
      } else {
        pushToast("info", "Started background Schedule Run — watch live step-by-step progress below!");
        schedulerSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const startAutoCycleMutation = useMutation({
    mutationFn: () =>
      api.startAutoCycle({
        pacing_minutes: cyclePacingMins,
        daily_post_cap: cycleDailyCap,
        batch_size: batchCount,
        language: batchLanguage,
        size: batchSize,
        page_id: activePageId,
        auto_regenerate: cycleAutoRegen,
        respect_ist_window: cycleIstOnly,
        auto_shutdown_at_window_end: cycleAutoShutdown,
        window_start_ist: windowStartIst,
        window_end_ist: windowEndIst,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["scheduler-live"] });
      pushToast(
        "success",
        `Auto-Cycle STARTED (${cyclePacingMins}m delay, ${cycleDailyCap > 0 ? `${cycleDailyCap}/day FB cap` : "no daily cap"}, Auto-Regenerate ${cycleAutoRegen ? "ON" : "OFF"})!`
      );
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const prefetchLatestMutation = useMutation({
    mutationFn: () =>
      api.prefetchLatestGodImages({
        target_format: dlFormat,
        images_per_deity: 2,
        show_browser: false,
        google_query: dlGoogleQuery,
        bing_query: dlBingQuery,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ref-download-status"] });
      queryClient.invalidateQueries({ queryKey: ["scheduler-live"] });
      pushToast(
        "info",
        `Playwright image search started: Google ("${dlGoogleQuery}") & Bing ("${dlBingQuery}") — zero AI images!`
      );
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const stopAutoCycleMutation = useMutation({
    mutationFn: api.stopAutoCycle,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["scheduler-live"] });
      pushToast("info", "Auto-Cycle paused cleanly.");
    },
  });

  const updateAutoCycleMutation = useMutation({
    mutationFn: (body: {
      pacing_minutes?: number;
      daily_post_cap?: number;
      auto_regenerate?: boolean;
      respect_ist_window?: boolean;
      auto_shutdown_at_window_end?: boolean;
      window_start_ist?: string;
      window_end_ist?: string;
    }) => api.updateAutoCycle(body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["scheduler-live"] });
      pushToast("success", "Auto-Cycle settings updated live!");
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  useEffect(() => {
    if (schedulerLive?.auto_cycle) {
      if (typeof schedulerLive.auto_cycle.daily_post_cap === "number") {
        setCycleDailyCap(schedulerLive.auto_cycle.daily_post_cap);
      }
      if (typeof schedulerLive.auto_cycle.pacing_minutes === "number") {
        setCyclePacingMins(schedulerLive.auto_cycle.pacing_minutes);
      }
      if (typeof schedulerLive.auto_cycle.auto_regenerate === "boolean") {
        setCycleAutoRegen(schedulerLive.auto_cycle.auto_regenerate);
      }
      if (typeof schedulerLive.auto_cycle.respect_ist_window === "boolean") {
        setCycleIstOnly(schedulerLive.auto_cycle.respect_ist_window);
      }
      if (typeof schedulerLive.auto_cycle.auto_shutdown_at_window_end === "boolean") {
        setCycleAutoShutdown(schedulerLive.auto_cycle.auto_shutdown_at_window_end);
      }
      if (schedulerLive.auto_cycle.window_start_ist) {
        setWindowStartIst(schedulerLive.auto_cycle.window_start_ist);
      }
      if (schedulerLive.auto_cycle.window_end_ist) {
        setWindowEndIst(schedulerLive.auto_cycle.window_end_ist);
      }
    }
  }, [
    schedulerLive?.auto_cycle?.daily_post_cap,
    schedulerLive?.auto_cycle?.pacing_minutes,
    schedulerLive?.auto_cycle?.auto_regenerate,
    schedulerLive?.auto_cycle?.respect_ist_window,
    schedulerLive?.auto_cycle?.auto_shutdown_at_window_end,
    schedulerLive?.auto_cycle?.window_start_ist,
    schedulerLive?.auto_cycle?.window_end_ist,
  ]);

  useEffect(() => {
    const cur = dlStatus?.status || "idle";
    const curSaved = dlStatus?.saved ?? 0;
    // Live-refresh Stage 2 Verification & Approval gallery immediately as images are saved!
    if (curSaved > prevDlSavedRef.current) {
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      setGalleryVersion(Date.now());
      setGalleryExpanded(true);
    }
    prevDlSavedRef.current = curSaved;

    if (prevDlStatusRef.current === "running" && (cur === "completed" || cur === "cancelled")) {
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      queryClient.invalidateQueries({ queryKey: ["providers-health"] });
      setGalleryVersion(Date.now());
      if (curSaved > 0) {
        setGalleryTab("recent");
        setGalleryExpanded(true);
      }
      pushToast(
        curSaved > 0 ? "success" : "info",
        curSaved > 0
          ? `Download complete! Saved ${curSaved} verified authentic deity images — review & approve them in Stage 2 below.`
          : `Download finished (0 new images saved; ${dlStatus?.skipped_duplicate ?? 0} duplicates, ${dlStatus?.skipped_offtopic ?? 0} filtered).`
      );
    }
    prevDlStatusRef.current = cur;
  }, [dlStatus?.status, dlStatus?.saved, dlStatus?.skipped_duplicate, dlStatus?.skipped_offtopic, queryClient, pushToast]);

  const startDownloadMutation = useMutation({
    mutationFn: () =>
      api.startReferenceDownload({
        sources: dlSources,
        use_live_browser: dlUseLiveBrowser,
        show_browser: dlShowBrowser,
        target_format: dlFormat,
        images_per_deity: dlPerDeity,
        only_missing: dlOnlyMissing,
        google_query: dlGoogleQuery,
        bing_query: dlBingQuery,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ref-download-status"] });
      pushToast(
        "info",
        `Playwright live-browser search started (Google: "${dlGoogleQuery}", Bing: "${dlBingQuery}") — strictly real non-AI deity images + deduplication active!`
      );
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const cancelDownloadMutation = useMutation({
    mutationFn: api.cancelReferenceDownload,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ref-download-status"] });
      pushToast("info", "Stopping download process...");
    },
  });

  const refineRefMutation = useMutation({
    mutationFn: (relPath: string) => api.refineReferenceImage(relPath, dlFormat),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      setGalleryVersion(Date.now());
      pushToast("success", `Refined ${res.rel_path} to ${res.width}×${res.height} (Sharpness ${res.sharpness_score})!`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const deleteRefMutation = useMutation({
    mutationFn: (relPath: string) => api.deleteReferenceImage(relPath),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      pushToast("info", "Removed image from Stage 2 verification gallery");
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const approveRefMutation = useMutation({
    mutationFn: (item: { rel_path: string; source: string; deity_id: string }) =>
      api.approveReferenceToQueue({
        rel_path: item.rel_path,
        source: item.source,
        deity_id: item.deity_id,
        page_id: activePageId,
        language: batchLanguage,
        size: batchSize,
      }),
    onSuccess: (post) => {
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      queryClient.invalidateQueries({ queryKey: ["scheduler-live"] });
      pushToast("success", `Approved ${post.deity_name} — moved to Stage 3 Posting Queue!`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const replaceImageMutation = useMutation({
    mutationFn: ({ genId, file }: { genId: number; file: File }) =>
      api.replaceBatchItemImage(genId, file, { add_frame: false, save_to_library: true }),
    onSuccess: (item) => {
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      pushToast("success", `Replaced & verified unique Bharat artwork for ${item.deity_name}!`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const refineImageMutation = useMutation({
    mutationFn: (genId: number) => api.refineBatchItemImage(genId, true),
    onSuccess: (item) => {
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      pushToast("success", `Refined ${item.deity_name} image with traditional gold temple frame!`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const approveDeityMutation = useMutation({
    mutationFn: ({ deityId, approved }: { deityId: string; approved: boolean }) =>
      api.setDeityApproval(deityId, approved),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["held-deities"] });
      pushToast(
        "info",
        res.allow_auto_schedule
          ? `${res.name} approved for automatic scheduling.`
          : `${res.name} held back from automatic scheduling.`
      );
    },
  });

  const generateBatchMutation = useMutation({
    mutationFn: () =>
      api.generateUniqueBatch({
        count: batchCount,
        language: batchLanguage,
        size: batchSize,
        source_mode: sourceMode,
        add_frame: false,
        add_mantra_overlay: false,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      queryClient.invalidateQueries({ queryKey: ["generations"] });
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      queryClient.invalidateQueries({ queryKey: ["ref-download-status"] });
      pushToast(
        res.notice ? "info" : "success",
        res.notice ||
          `Generated ${res.count} strictly unique, never-posted & FB-compliant Lord posts ready for your review!`
      );
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const rearrangeBatchMutation = useMutation({
    mutationFn: () =>
      api.rearrangeBatch({
        count: batchCount,
        language: batchLanguage,
        size: batchSize,
        source_mode: sourceMode,
        add_frame: false,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      queryClient.invalidateQueries({ queryKey: ["ref-download-status"] });
      pushToast(
        res.notice ? "info" : "success",
        res.notice ||
          `Cleared ${res.cleared_count} stale items & generated ${res.count} crisp never-posted Hindu Gods for your review!`
      );
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const approveAllMutation = useMutation({
    mutationFn: () => api.approveAllBatch(activePageId),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      queryClient.invalidateQueries({ queryKey: ["generations"] });
      // Once approved, automatically start or continue the 10-image continuous rotation loop
      if (!schedulerLive?.auto_cycle?.enabled) {
        startAutoCycleMutation.mutate();
      } else {
        updateAutoCycleMutation.mutate({
          pacing_minutes: cyclePacingMins,
          auto_regenerate: true,
        });
      }
      pushToast(
        "success",
        `Approved & scheduled ${res.scheduled_count} unique posts — continuous 10-image loop (${cyclePacingMins}m delay) active!`
      );
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const approveOneMutation = useMutation({
    mutationFn: (genId: number) => api.approveBatchItem(genId, activePageId),
    onSuccess: (post) => {
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      pushToast("success", `Scheduled ${post.deity_name} into next open IST slot!`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const instantPostMutation = useMutation({
    mutationFn: (genId: number) =>
      api.postNow({ generation_id: genId, page_id: activePageId }),
    onSuccess: (post) => {
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      pushToast("success", `Published ${post.deity_name} live to ${post.page_name}!`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const regenOneMutation = useMutation({
    mutationFn: (genId: number) => api.regenerateBatchItem(genId),
    onMutate: (genId: number) => {
      setRecreatingGenId(genId);
      pushToast(
        "info",
        "Recreating card: fetching fresh zero-text, never-posted deity artwork & timeless caption..."
      );
    },
    onSuccess: (item) => {
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
      setGalleryVersion(Date.now());
      pushToast(
        "success",
        `Recreated ${item.deity_name} with fresh zero-text art (Unique ${item.uniqueness_score}%, FB Policy ${item.compliance_score}%)!`
      );
    },
    onError: (err: Error) => pushToast("error", err.message),
    onSettled: () => setRecreatingGenId(null),
  });

  const rejectOneMutation = useMutation({
    mutationFn: (genId: number) => api.rejectBatchItem(genId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["batch-review"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      pushToast("info", "Removed item from review queue");
    },
  });

  const cancelScheduledMutation = useMutation({
    mutationFn: (postId: number) => api.cancelScheduled(postId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["schedule"] });
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      pushToast("info", "Cancelled scheduled post");
    },
  });

  const toggleAutoModeMutation = useMutation({
    mutationFn: (nextEnabled: boolean) =>
      api.updateAutoMode({
        enabled: nextEnabled,
        auto_approve: batchStatus?.auto_mode?.auto_approve ?? false,
        page_id: activePageId,
        language: batchLanguage,
        size: batchSize,
        target_buffer_posts: 9,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["batch-status"] });
      pushToast(
        "success",
        res.auto_mode.enabled
          ? "Continuous Daily Auto-Post enabled (3 IST slots/day)!"
          : "Continuous Daily Auto-Post paused"
      );
    },
  });

  const reviewItems = reviewData?.items || [];

  const galleryDeities = useMemo(() => {
    const counts = refSummary?.by_deity || {};
    return Object.entries(counts).sort((a, b) => b[1] - a[1]);
  }, [refSummary?.by_deity]);

  const displayedGalleryItems = useMemo(() => {
    const allItems = refSummary?.items || [];
    if (galleryTab === "recent" && (dlStatus?.saved_items?.length ?? 0) > 0) {
      const recentPaths = new Set(
        (dlStatus?.saved_items || []).map((s) => s.rel_path || s.filename)
      );
      const matched = allItems.filter((it) => recentPaths.has(it.rel_path));
      if (matched.length > 0) {
        return galleryDeity === "all"
          ? matched
          : matched.filter((it) => it.deity_id === galleryDeity);
      }
    }
    return galleryDeity === "all"
      ? allItems
      : allItems.filter((it) => it.deity_id === galleryDeity);
  }, [refSummary?.items, galleryTab, galleryDeity, dlStatus?.saved_items]);

  const calendar = useMemo(() => {
    const now = new Date();
    const year = now.getFullYear();
    const month = now.getMonth();
    const first = new Date(year, month, 1);
    const startOffset = first.getDay();
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    const monthLabel = now.toLocaleString(undefined, { month: "long", year: "numeric" });

    const byDate: Record<string, typeof posts> = {};
    for (const p of posts) {
      const raw = p.scheduled_at || p.posted_at;
      if (!raw || p.status === "cancelled") continue;
      const d = new Date(raw);
      const key = `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
      if (!byDate[key]) byDate[key] = [];
      byDate[key].push(p);
    }
    return { year, month, startOffset, daysInMonth, monthLabel, byDate };
  }, [posts]);

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">
      {/* Live Background Scheduler Monitor & Step-by-Step Facebook Run Proof */}
      <section ref={schedulerSectionRef} className="studio-card p-5 sm:p-6 space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-bold ${
                  schedulerLive?.scheduler_running
                    ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                    : "bg-rose-50 text-rose-700 border border-rose-200"
                }`}
              >
                <span
                  className={`w-2 h-2 rounded-full ${
                    schedulerLive?.scheduler_running ? "bg-emerald-500 animate-pulse" : "bg-rose-500"
                  }`}
                />
                {schedulerLive?.scheduler_running
                  ? `Scheduler RUNNING • Auto-polls every ${schedulerLive.poll_interval_seconds}s`
                  : "Scheduler Stopped"}
              </span>
              <span className="text-[11px] text-[#5C728D] font-medium">
                Last check: <strong>{schedulerLive?.last_poll_ist || "..."}</strong>
                {schedulerLive?.next_poll_ist ? ` • Next check: ${schedulerLive.next_poll_ist}` : ""}
              </span>
            </div>
            <h2 className="text-lg font-bold text-[#0F2442] flex items-center gap-2">
              <Activity className="w-5 h-5 text-[#0B6BCB]" />
              Background Schedule Run Monitor &amp; Live Facebook Post Proof
            </h2>
            <p className="text-xs text-[#5C728D]">
              {schedulerLive?.last_poll_note ||
                "Monitors scheduled IST slots every 30s and publishes automatically with step-by-step live verification."}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              disabled={
                prefetchLatestMutation.isPending ||
                schedulerLive?.prefetch?.status === "running"
              }
              onClick={() => prefetchLatestMutation.mutate()}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-semibold disabled:opacity-50 cursor-pointer"
            >
              {schedulerLive?.prefetch?.status === "running" ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  Fetching Google &amp; Free ({schedulerLive.prefetch.saved} saved)...
                </>
              ) : (
                <>
                  <DownloadCloud className="w-3.5 h-3.5" />
                  Fetch Latest God Images (Google + Free)
                </>
              )}
            </button>
            <button
              type="button"
              disabled={
                runScheduleNowMutation.isPending ||
                schedulerLive?.active_run?.status === "running"
              }
              onClick={() => runScheduleNowMutation.mutate({ mode: "check_due" })}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#B6DAF8] bg-[#F5FAFF] hover:bg-[#E7F3FF] text-[#0B6BCB] text-xs font-semibold disabled:opacity-50 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Check Due Now
            </button>
            <button
              type="button"
              disabled={
                runScheduleNowMutation.isPending ||
                schedulerLive?.active_run?.status === "running" ||
                !schedulerLive?.next_due_post
              }
              onClick={() => runScheduleNowMutation.mutate({ mode: "run_next" })}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-[#0284C7] via-[#0B6BCB] to-[#1D70D8] hover:from-[#0369A1] hover:to-[#1758B0] text-white text-xs font-bold shadow-sm disabled:opacity-50 cursor-pointer"
            >
              {schedulerLive?.active_run?.status === "running" ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Schedule Run In Progress...
                </>
              ) : (
                <>
                  <Play className="w-3.5 h-3.5 fill-current" />
                  Start Schedule Run Now
                </>
              )}
            </button>
          </div>
        </div>

        {/* Continuous 10-Post Facebook Policy Drip Auto-Cycle (AutomatePinterest Style) */}
        <div
          className={`rounded-xl border p-3.5 space-y-2.5 ${
            schedulerLive?.auto_cycle?.enabled
              ? "border-emerald-200 bg-emerald-50/50"
              : "border-[#D4E7FA] bg-[#F4F9FF]"
          }`}
        >
          <div className="flex flex-col gap-3">
            <div className="space-y-1 min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-bold text-[#0F2442] flex items-center gap-1.5">
                  <Sparkles className="w-4 h-4 text-[#0B6BCB]" />
                  Continuous 10-Post Facebook Policy Auto-Cycle
                </span>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                    schedulerLive?.auto_cycle?.enabled
                      ? schedulerLive.auto_cycle.status === "paused_daily_cap"
                        ? "bg-amber-100 text-amber-800 border border-amber-300"
                        : schedulerLive.auto_cycle.status === "paused_night"
                        ? "bg-indigo-100 text-indigo-800 border border-indigo-300"
                        : "bg-emerald-600 text-white"
                      : "bg-slate-200 text-slate-700"
                  }`}
                >
                  {schedulerLive?.auto_cycle?.enabled
                    ? schedulerLive.auto_cycle.status === "paused_daily_cap"
                      ? `PAUSED: DAILY CAP (${schedulerLive.auto_cycle.posted_in_cycle}/${schedulerLive.auto_cycle.batch_size})`
                      : schedulerLive.auto_cycle.status === "paused_night"
                      ? "PAUSED: OUTSIDE WINDOW"
                      : `Cycle #${schedulerLive.auto_cycle.cycle_number} • ${schedulerLive.auto_cycle.posted_in_cycle}/${schedulerLive.auto_cycle.batch_size} Posted`
                    : "OFF"}
                </span>

                {schedulerLive?.auto_cycle?.enabled &&
                  schedulerLive.auto_cycle.status === "waiting_delay" &&
                  schedulerLive.auto_cycle.delay_countdown_text && (
                    <span className="px-2 py-0.5 rounded-full bg-[#E8F4FD] text-[#0B6BCB] text-[10px] font-bold">
                      Next Post In: {schedulerLive.auto_cycle.delay_countdown_text}
                    </span>
                  )}

                {schedulerLive?.auto_cycle?.enabled &&
                  schedulerLive.auto_cycle.status === "paused_daily_cap" && (
                    <span className="px-2.5 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200 text-[10px] font-bold">
                      {schedulerLive.auto_cycle.delay_countdown_text || "Daily Cap Reached (Resumes 10:00 PM IST)"}
                    </span>
                  )}

                {schedulerLive?.auto_cycle?.enabled &&
                  schedulerLive.auto_cycle.status === "paused_night" && (
                    <span className="px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200 text-[10px] font-bold">
                      {schedulerLive.auto_cycle.delay_countdown_text || "Outside Window (Resumes 10:00 PM IST)"}
                    </span>
                  )}

                {schedulerLive?.active_window && (
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                      !schedulerLive.active_window.enabled
                        ? "bg-slate-50 text-slate-600 border-slate-200"
                        : schedulerLive.active_window.is_active_now
                        ? "bg-sky-50 text-[#0B6BCB] border-[#B6DAF8]"
                        : "bg-indigo-50 text-indigo-700 border-indigo-200"
                    }`}
                  >
                    {schedulerLive.active_window.enabled
                      ? `Window: ${schedulerLive.active_window.label} • ${
                          schedulerLive.active_window.is_active_now ? "ACTIVE NOW" : "STANDBY"
                        }`
                      : "Window: 24/7"}
                  </span>
                )}
              </div>
              <p className="text-[11px] text-[#4D6480]">
                {schedulerLive?.auto_cycle?.note ||
                  "Automatically posts 10 Hindu Gods with Facebook-compliant anti-spam delay, then auto-regenerates 10 fresh unique Lords and loops continuously."}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Daily Facebook post cap"
                value={cycleDailyCap}
                onChange={(e) => {
                  const val = Number(e.target.value);
                  setCycleDailyCap(val);
                  if (schedulerLive?.auto_cycle?.enabled) {
                    updateAutoCycleMutation.mutate({ daily_post_cap: val });
                  }
                }}
                className="studio-select px-2.5 py-1.5 text-xs font-medium cursor-pointer"
              >
                <option value={10}>Cap: 10 / day (FB Safe)</option>
                <option value={15}>Cap: 15 / day</option>
                <option value={20}>Cap: 20 / day</option>
                <option value={35}>Cap: 35 / day</option>
                <option value={50}>Cap: 50 / day</option>
                <option value={0}>No Daily Cap (Unlimited)</option>
              </select>

              {schedulerLive?.auto_cycle?.enabled &&
                schedulerLive.auto_cycle.status === "paused_daily_cap" && (
                  <button
                    type="button"
                    disabled={updateAutoCycleMutation.isPending}
                    onClick={() => {
                      setCycleDailyCap(0);
                      updateAutoCycleMutation.mutate({ daily_post_cap: 0 });
                    }}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold shadow-xs cursor-pointer animate-pulse"
                    title="Override daily cap and resume posting immediately"
                  >
                    <Zap className="w-3.5 h-3.5 fill-current" />
                    Override Cap & Post Now
                  </button>
                )}

              <select
                aria-label="Facebook policy drip delay"
                value={cyclePacingMins}
                onChange={(e) => {
                  const val = Number(e.target.value);
                  setCyclePacingMins(val);
                  if (schedulerLive?.auto_cycle?.enabled) {
                    updateAutoCycleMutation.mutate({ pacing_minutes: val });
                  }
                }}
                className="studio-select px-2.5 py-1.5 text-xs font-medium cursor-pointer"
              >
                <option value={5}>5 min FB Delay</option>
                <option value={10}>10 min FB Delay</option>
                <option value={15}>15 min FB Policy Delay</option>
                <option value={20}>20 min FB Policy Delay</option>
                <option value={30}>30 min FB Policy Delay</option>
                <option value={35}>35 min FB Policy Delay</option>
                <option value={45}>45 min FB Policy Delay</option>
                <option value={60}>60 min FB Policy Delay</option>
              </select>

              <button
                type="button"
                onClick={() => {
                  const nextVal = !cycleAutoRegen;
                  setCycleAutoRegen(nextVal);
                  if (schedulerLive?.auto_cycle?.enabled) {
                    updateAutoCycleMutation.mutate({ auto_regenerate: nextVal });
                  }
                }}
                className={`px-2.5 py-1.5 rounded-xl border text-[11px] font-semibold cursor-pointer ${
                  cycleAutoRegen
                    ? "bg-white border-[#7CC0F5] text-[#0B6BCB]"
                    : "bg-white border-slate-200 text-slate-500"
                }`}
              >
                Auto-Regenerate After 10: {cycleAutoRegen ? "ON" : "OFF"}
              </button>

              <button
                type="button"
                onClick={() => {
                  const nextVal = !cycleIstOnly;
                  setCycleIstOnly(nextVal);
                  updateAutoCycleMutation.mutate({
                    respect_ist_window: nextVal,
                    window_start_ist: windowStartIst,
                    window_end_ist: windowEndIst,
                  });
                }}
                className={`px-2.5 py-1.5 rounded-xl border text-[11px] font-semibold cursor-pointer ${
                  cycleIstOnly
                    ? "bg-white border-[#7CC0F5] text-[#0B6BCB]"
                    : "bg-white border-slate-200 text-slate-500"
                }`}
              >
                IST 10PM–10AM: {cycleIstOnly ? "ON" : "24/7"}
              </button>

              <button
                type="button"
                title="Automatically shut down the server at 10:00 AM IST once the active window ends and all in-flight jobs finish"
                onClick={() => {
                  const nextVal = !cycleAutoShutdown;
                  setCycleAutoShutdown(nextVal);
                  updateAutoCycleMutation.mutate({
                    auto_shutdown_at_window_end: nextVal,
                  });
                }}
                className={`px-2.5 py-1.5 rounded-xl border text-[11px] font-semibold cursor-pointer ${
                  cycleAutoShutdown && cycleIstOnly
                    ? "bg-white border-amber-300 text-amber-800"
                    : "bg-white border-slate-200 text-slate-500"
                }`}
              >
                Auto-Terminate 10AM: {cycleAutoShutdown ? "ON" : "OFF"}
              </button>

              {schedulerLive?.auto_cycle?.enabled ? (
                <button
                  type="button"
                  disabled={stopAutoCycleMutation.isPending}
                  onClick={() => stopAutoCycleMutation.mutate()}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold shadow-xs cursor-pointer"
                >
                  <Square className="w-3.5 h-3.5 fill-current" />
                  Stop Auto-Cycle
                </button>
              ) : (
                <button
                  type="button"
                  disabled={startAutoCycleMutation.isPending}
                  onClick={() => startAutoCycleMutation.mutate()}
                  className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-xs disabled:opacity-60 cursor-pointer"
                >
                  <Play className="w-3.5 h-3.5 fill-current" />
                  Start 10-Post Auto-Cycle
                </button>
              )}
            </div>
          </div>

          {schedulerLive?.auto_cycle?.enabled && (
            <div className="w-full h-2 rounded-full bg-emerald-100 overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-emerald-500 to-[#0B6BCB] transition-all duration-500"
                style={{
                  width: `${Math.min(
                    100,
                    Math.round(
                      ((schedulerLive.auto_cycle.posted_in_cycle || 0) /
                        Math.max(1, schedulerLive.auto_cycle.batch_size || 10)) *
                        100
                    )
                  )}%`,
                }}
              />
            </div>
          )}
        </div>

        {/* Next Scheduled Post + KPI Strip */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
          {/* Left: Step-by-Step Background Execution Panel */}
          <div className="lg:col-span-7 rounded-xl border border-[#DCECFB] bg-[#F8FBFF] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-bold text-[#0F2442] flex items-center gap-1.5">
                <Terminal className="w-4 h-4 text-[#0B6BCB]" />
                Step-by-Step Background Process
                {schedulerLive?.active_run?.deity_name && (
                  <span className="text-[#0B6BCB]">
                    — {schedulerLive.active_run.deity_name}
                  </span>
                )}
              </p>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                  schedulerLive?.active_run?.status === "running"
                    ? "bg-sky-100 text-sky-700 animate-pulse"
                    : schedulerLive?.active_run?.status === "completed"
                    ? "bg-emerald-100 text-emerald-700"
                    : schedulerLive?.active_run?.status === "failed"
                    ? "bg-rose-100 text-rose-700"
                    : schedulerLive?.active_run?.status === "deferred"
                    ? "bg-amber-100 text-amber-800"
                    : "bg-slate-100 text-slate-600"
                }`}
              >
                {schedulerLive?.active_run?.status === "running"
                  ? "IN PROGRESS"
                  : schedulerLive?.active_run?.status
                  ? schedulerLive.active_run.status
                  : schedulerLive?.next_due_post
                  ? `IDLE (WAITING FOR ${schedulerLive.next_due_post.countdown_text})`
                  : "IDLE"}
              </span>
            </div>

            {schedulerLive?.next_due_post && (
              <div className="rounded-lg border border-[#D4E7FA] bg-white p-2.5 flex items-center gap-3">
                {schedulerLive.next_due_post.image_url && (
                  <img
                    src={schedulerLive.next_due_post.image_url}
                    alt={schedulerLive.next_due_post.deity_name}
                    className="w-11 h-11 rounded-lg object-cover border border-[#DCECFB] shrink-0"
                  />
                )}
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-bold text-[#0F2442] truncate">
                    Next Scheduled: {schedulerLive.next_due_post.deity_name} (#{schedulerLive.next_due_post.post_id})
                  </p>
                  <p className="text-[11px] text-[#5C728D] truncate">
                    {schedulerLive.next_due_post.page_name} • {schedulerLive.next_due_post.scheduled_at_ist}
                  </p>
                </div>
                <span
                  className={`px-2.5 py-1 rounded-full text-[11px] font-bold shrink-0 ${
                    schedulerLive.next_due_post.is_due_now
                      ? "bg-emerald-100 text-emerald-700"
                      : "bg-[#E8F4FD] text-[#0B6BCB]"
                  }`}
                >
                  {schedulerLive.next_due_post.countdown_text}
                </span>
              </div>
            )}

            <ol className="space-y-1.5">
              {(schedulerLive?.active_run?.steps || []).map((st) => (
                <li
                  key={st.key}
                  className={`rounded-lg px-2.5 py-1.5 text-xs border flex items-start gap-2 ${
                    st.status === "active"
                      ? "bg-[#EAF5FF] border-[#7CC0F5] text-[#0F2442]"
                      : st.status === "done"
                      ? "bg-emerald-50/70 border-emerald-200 text-emerald-900"
                      : st.status === "failed"
                      ? "bg-rose-50 border-rose-200 text-rose-900"
                      : "bg-white border-[#E6F1FC] text-[#5C728D]"
                  }`}
                >
                  <span className="mt-0.5 shrink-0">
                    {st.status === "active" ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin text-[#0B6BCB]" />
                    ) : st.status === "done" ? (
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                    ) : st.status === "failed" ? (
                      <XCircle className="w-3.5 h-3.5 text-rose-600" />
                    ) : (
                      <Clock className="w-3.5 h-3.5 text-slate-400" />
                    )}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold">{st.label}</span>
                      {st.updated_at && (
                        <span className="text-[10px] opacity-70 shrink-0">{st.updated_at}</span>
                      )}
                    </div>
                    {st.detail && (
                      <p className="text-[11px] opacity-85 mt-0.5 break-words">{st.detail}</p>
                    )}
                  </div>
                </li>
              ))}
            </ol>

            {schedulerLive?.logs && schedulerLive.logs.length > 0 && (
              <div className="rounded-lg bg-[#0F2442] text-[#D9ECFF] p-2.5 max-h-24 overflow-y-auto font-mono text-[10px] space-y-0.5">
                {schedulerLive.logs.slice(-8).map((ln, idx) => (
                  <div key={idx} className="truncate">
                    {ln}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Right: Complete Facebook Post Proof Card */}
          <div className="lg:col-span-5 rounded-xl border border-[#DCECFB] bg-white p-4 flex flex-col justify-between space-y-3">
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs font-bold text-[#0F2442] flex items-center gap-1.5">
                <CheckCheck className="w-4 h-4 text-emerald-600" />
                Latest Completed Facebook Post
              </p>
              {schedulerLive?.completed_post && (
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                    schedulerLive.completed_post.verified_in_feed
                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                      : "bg-[#E8F4FD] text-[#0B6BCB]"
                  }`}
                >
                  {schedulerLive.completed_post.verified_in_feed
                    ? "Verified Live on Feed"
                    : "Submitted"}
                </span>
              )}
            </div>

            {schedulerLive?.completed_post ? (
              <div className="space-y-2.5 flex-1">
                <div className="grid grid-cols-2 gap-2">
                  {schedulerLive.completed_post.image_url ? (
                    <a
                      href={schedulerLive.completed_post.image_url}
                      target="_blank"
                      rel="noreferrer"
                      className="block rounded-lg overflow-hidden border border-[#DCECFB] bg-[#F5FAFF]"
                      title="Open posted artwork"
                    >
                      <img
                        src={schedulerLive.completed_post.image_url}
                        alt={schedulerLive.completed_post.deity_name}
                        className="w-full h-32 object-cover"
                      />
                      <span className="block text-[10px] font-semibold text-center text-[#0B6BCB] py-1">
                        Posted Artwork
                      </span>
                    </a>
                  ) : (
                    <div className="col-span-2 rounded-lg border border-emerald-200 bg-gradient-to-r from-[#EFF8FF] via-white to-emerald-50/70 px-3 py-3 flex items-center gap-3">
                      <div className="w-10 h-10 rounded-xl bg-[#0B6BCB]/10 border border-[#B6DAF8] flex items-center justify-center shrink-0">
                        <span className="text-lg font-mantra font-bold text-[#0B6BCB]">ॐ</span>
                      </div>
                      <div className="min-w-0">
                        <p className="text-xs font-bold text-[#0F2442]">
                          Published Live on Facebook ✓
                        </p>
                        <p className="text-[11px] text-[#4C6785]">
                          Temporary image auto-cleaned from server storage • Deduplication fingerprint saved in Postgres.
                        </p>
                      </div>
                    </div>
                  )}
                  {schedulerLive.completed_post.proof_screenshot_url && (
                    <a
                      href={schedulerLive.completed_post.proof_screenshot_url}
                      target="_blank"
                      rel="noreferrer"
                      className="block rounded-lg overflow-hidden border border-emerald-200 bg-emerald-50/40"
                      title="Open live Facebook feed proof screenshot"
                    >
                      <img
                        src={schedulerLive.completed_post.proof_screenshot_url}
                        alt="Facebook live proof"
                        className="w-full h-32 object-cover"
                      />
                      <span className="block text-[10px] font-semibold text-center text-emerald-700 py-1">
                        Live FB Feed Proof
                      </span>
                    </a>
                  )}
                </div>

                <div>
                  <p className="text-xs font-bold text-[#0F2442]">
                    {schedulerLive.completed_post.deity_name} • {schedulerLive.completed_post.page_name}
                  </p>
                  <p className="text-[11px] text-[#5C728D]">
                    Posted: {schedulerLive.completed_post.posted_at_ist} • ID: {schedulerLive.completed_post.fb_post_id}
                  </p>
                </div>

                <p className="text-[11px] text-[#163052] font-mantra line-clamp-3 bg-[#F7FBFF] rounded-lg p-2 border border-[#E6F1FC]">
                  {schedulerLive.completed_post.caption}
                </p>

                {schedulerLive.completed_post.hashtags.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {schedulerLive.completed_post.hashtags.slice(0, 6).map((tag) => (
                      <span
                        key={tag}
                        className="px-1.5 py-0.5 rounded-full bg-[#E8F4FD] text-[#0B6BCB] text-[10px] font-medium"
                      >
                        {tag}
                      </span>
                    ))}
                  </div>
                )}

                {schedulerLive.completed_post.verification_note && (
                  <p className="text-[11px] text-emerald-700 font-medium">
                    {schedulerLive.completed_post.verification_note}
                  </p>
                )}

                {schedulerLive.completed_post.page_url && (
                  <a
                    href={schedulerLive.completed_post.page_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center justify-center gap-1.5 w-full px-3 py-2 rounded-xl border border-[#B6DAF8] bg-[#F5FAFF] hover:bg-[#E7F3FF] text-[#0B6BCB] text-xs font-semibold"
                  >
                    Open Live Post on {schedulerLive.completed_post.page_name}
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                )}
              </div>
            ) : (
              <div className="rounded-lg border border-dashed border-[#CBE0F5] bg-[#F8FBFF] p-6 text-center text-xs text-[#5C728D]">
                Click <strong>Start Schedule Run Now</strong> to publish your next scheduled post and see the complete Facebook post + live proof here.
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Stage 1: Free Sources Playwright Live Browser Download Process */}
      <section className="studio-card p-5 sm:p-6 space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
          <div className="space-y-1.5">
            <p className="text-[11px] font-bold uppercase tracking-wider text-[#5A87B8]">
              Stage 1 • Search &amp; Download (Google Images &amp; Bing Images 4K — Zero AI)
            </p>
            <h2 className="text-lg font-bold text-[#0F2442] flex items-center gap-2">
              <DownloadCloud className="w-5 h-5 text-[#0B6BCB]" />
              Playwright Real Image Search — Google Images &amp; Bing Images 4K (Zero AI)
            </h2>
            <p className="text-xs text-[#5C728D]">
              Automatically searches Google Images (&ldquo;Hindu Deities&rdquo;) &amp; enters &ldquo;Hindu Deities 4K&rdquo; into the Bing Images search box via Playwright. Strictly excludes AI-generated deity images, watermarks, and previously posted Facebook photos.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <select
              aria-label="Download target Facebook format"
              value={dlFormat}
              onChange={(e) => {
                setDlFormat(e.target.value);
                setBatchSize(e.target.value);
              }}
              className="studio-select px-3 py-2 text-xs font-medium"
            >
              <option value="1080x1350">FB Post (1080 × 1350)</option>
              <option value="1080x1080">FB Square (1080 × 1080)</option>
              <option value="1080x1920">FB Reel (1080 × 1920)</option>
            </select>

            <select
              aria-label="Download deity scope"
              value={dlOnlyMissing ? "missing" : "all"}
              onChange={(e) => setDlOnlyMissing(e.target.value === "missing")}
              className="studio-select px-3 py-2 text-xs font-medium"
            >
              <option value="missing">Fill Missing Deities</option>
              <option value="all">All 24 Deities (incl. Navagraha)</option>
            </select>

            <select
              aria-label="Images per deity"
              value={dlPerDeity}
              onChange={(e) => setDlPerDeity(Number(e.target.value))}
              className="studio-select px-3 py-2 text-xs font-medium"
            >
              <option value={2}>2 / deity</option>
              <option value={3}>3 / deity</option>
              <option value={5}>5 / deity</option>
            </select>

            {dlStatus?.status === "running" ? (
              <button
                type="button"
                onClick={() => cancelDownloadMutation.mutate()}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-rose-300 bg-rose-50 hover:bg-rose-100 text-rose-700 text-xs font-semibold cursor-pointer"
              >
                <Square className="w-3.5 h-3.5" />
                Stop Download
              </button>
            ) : (
              <button
                type="button"
                disabled={startDownloadMutation.isPending}
                onClick={() => startDownloadMutation.mutate()}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#0B6BCB] hover:bg-[#0859AC] text-white text-xs font-semibold shadow-xs disabled:opacity-60 cursor-pointer"
              >
                <DownloadCloud className="w-4 h-4" />
                Start Playwright Download
              </button>
            )}
          </div>
        </div>

        {/* Playwright Automated Search Box Keyword Controls (Google Images & Bing Images) */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <label className="flex items-center gap-2 rounded-xl border border-[#DCECFB] bg-[#F8FBFF] px-3 py-2 text-xs">
            <span className="font-semibold text-[#0B5AA8] shrink-0">Google Images Keyword:</span>
            <input
              type="text"
              value={dlGoogleQuery}
              onChange={(e) => setDlGoogleQuery(e.target.value)}
              placeholder="Hindu Deities"
              className="w-full bg-transparent text-[#0F2442] font-medium focus:outline-none"
            />
          </label>
          <label className="flex items-center gap-2 rounded-xl border border-[#DCECFB] bg-[#F8FBFF] px-3 py-2 text-xs">
            <span className="font-semibold text-[#0B5AA8] shrink-0">Bing Images Search Box:</span>
            <input
              type="text"
              value={dlBingQuery}
              onChange={(e) => setDlBingQuery(e.target.value)}
              placeholder="Hindu Deities 4K"
              className="w-full bg-transparent text-[#0F2442] font-medium focus:outline-none"
            />
          </label>
        </div>

        {/* Free Source Selector Pills + Playwright Live Browser Toggle */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 pt-1">
          <div className="flex flex-wrap items-center gap-2">
            {FREE_SOURCE_OPTIONS.map((src) => {
              const active = dlSources.includes(src.id);
              return (
                <div
                  key={src.id}
                  className={`inline-flex items-center gap-1.5 pl-2.5 pr-2 py-1.5 rounded-xl border text-xs font-medium transition ${
                    active
                      ? "bg-[#EAF5FF] border-[#7CC0F5] text-[#0B5AA8]"
                      : "bg-white border-[#DCECFB] text-[#5C728D] hover:bg-[#F7FBFF]"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => toggleDlSource(src.id)}
                    className="inline-flex items-center gap-1.5 cursor-pointer"
                  >
                    <span
                      className={`w-2 h-2 rounded-full ${
                        active ? "bg-[#0B6BCB]" : "bg-slate-300"
                      }`}
                    />
                    <span>{src.label}</span>
                  </button>
                  <a
                    href={src.url}
                    target="_blank"
                    rel="noreferrer"
                    title={`Open ${src.label}`}
                    className="p-0.5 rounded hover:bg-white/70 text-[#5A87B8]"
                  >
                    <ExternalLink className="w-3 h-3" />
                  </a>
                </div>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setDlUseLiveBrowser((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-semibold cursor-pointer ${
                dlUseLiveBrowser
                  ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                  : "bg-slate-50 border-slate-200 text-slate-600"
              }`}
            >
              <Globe className="w-3.5 h-3.5" />
              Playwright Browser: {dlUseLiveBrowser ? "ON" : "HTTP Only"}
            </button>
            {dlUseLiveBrowser && (
              <button
                type="button"
                onClick={() => setDlShowBrowser((v) => !v)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-medium cursor-pointer ${
                  dlShowBrowser
                    ? "bg-[#EAF5FF] border-[#B6DAF8] text-[#0B6BCB]"
                    : "bg-white border-[#DCECFB] text-[#5C728D]"
                }`}
              >
                <Eye className="w-3.5 h-3.5" />
                {dlShowBrowser ? "Live Visible Window" : "Background Mode"}
              </button>
            )}
          </div>
        </div>

        {/* Live Progress Bar & Counters */}
        {dlStatus && dlStatus.status !== "idle" && (
          <div className="rounded-xl border border-[#D4E7FA] bg-[#F7FBFF] p-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 font-semibold text-[#0F2442]">
                {dlStatus.status === "running" && (
                  <Loader2 className="w-3.5 h-3.5 animate-spin text-[#0B6BCB]" />
                )}
                <span className="capitalize">
                  {dlStatus.status === "running"
                    ? `Downloading ${dlStatus.current_deity || "..."} via ${dlStatus.current_source || "Playwright"} (${dlStatus.processed_deities}/${dlStatus.total_deities})`
                    : `Download ${dlStatus.status}`}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 font-semibold">
                  Saved: {dlStatus.saved}
                </span>
                <span className="px-2 py-0.5 rounded-full bg-[#E8F4FD] text-[#0B6BCB] font-semibold">
                  Dupes Skipped: {dlStatus.skipped_duplicate}
                </span>
                <span className="px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 font-semibold">
                  Blurry: {dlStatus.skipped_blurry}
                </span>
                <span className="px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 font-semibold">
                  Filtered (AI/Portrait/WM): {dlStatus.skipped_offtopic}
                </span>
                <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 font-semibold">
                  {dlStatus.progress_percent}%
                </span>
              </div>
            </div>

            <div className="w-full h-2 rounded-full bg-[#DCECFB] overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-[#0EA5E9] to-[#0B6BCB] transition-all duration-300"
                style={{ width: `${dlStatus.progress_percent}%` }}
              />
            </div>

            {dlStatus.blocked_sources && dlStatus.blocked_sources.length > 0 && (
              <p className="text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-2.5 py-1.5">
                Notice: Human-verification gate appeared on {dlStatus.blocked_sources.join(", ")} — skipped cleanly without bypassing and continued with the remaining free sources.
              </p>
            )}

            {dlStatus.logs.length > 0 && (
              <p className="text-[11px] font-mono text-[#4D6480] truncate">
                {dlStatus.logs[dlStatus.logs.length - 1]}
              </p>
            )}

            {(dlStatus.status === "completed" || dlStatus.status === "cancelled") && (
              <div className="pt-2 border-t border-[#DCECFB] flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                <p className="text-xs font-medium text-[#163052]">
                  Download finished ({refSummary?.total ?? 0} refined &amp; deduplicated images in server temporary storage). Review your processed images below before generating your 10 Unique Lords!
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setGalleryExpanded(true);
                      gallerySectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                    }}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#B6DAF8] bg-white hover:bg-[#EAF5FF] text-[#0B6BCB] text-xs font-semibold cursor-pointer"
                  >
                    <Images className="w-3.5 h-3.5" />
                    Review Processed Images
                  </button>
                  <button
                    type="button"
                    disabled={generateBatchMutation.isPending}
                    onClick={() => {
                      setBatchSize(dlFormat);
                      generateBatchMutation.mutate();
                    }}
                    className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-gradient-to-r from-[#0284C7] via-[#0B6BCB] to-[#1D70D8] hover:from-[#0369A1] hover:to-[#1758B0] text-white text-xs font-semibold shadow-sm cursor-pointer"
                  >
                    Generate 10 Unique Lords
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Stage 2: Processed & Refined Images Review Gallery (Review BEFORE Generate 10 Unique Lords) */}
      <section ref={gallerySectionRef} className="studio-card p-5 sm:p-6 space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-[11px] font-bold uppercase tracking-wider text-[#5A87B8]">
                Stage 2 • Verification &amp; Approval ({refSummary?.total ?? 0} Authentic Unposted Ready)
              </p>
              {(refSummary?.excluded_posted_count ?? 0) > 0 && (
                <span className="px-2 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 text-[10px] font-bold">
                  {refSummary?.excluded_posted_count} Previously Posted Excluded
                </span>
              )}
            </div>
            <h2 className="text-lg font-bold text-[#0F2442] mt-0.5 flex items-center gap-2">
              <Images className="w-5 h-5 text-[#0B6BCB]" />
              Verify &amp; Approve Downloaded Deity Images Before Posting Queue
            </h2>
            <p className="text-xs text-[#5C728D] mt-0.5">
              Strict deduplication active: every image already posted on Facebook ({refSummary?.posted_history_count ?? batchStatus?.stats?.posted_history_total ?? 0} tracked in permanent history) is automatically hidden from this candidate list and blocked from reuse.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-xl border border-[#DCECFB] bg-[#F7FBFF] p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setGalleryTab("all")}
                className={`px-3 py-1.5 rounded-lg font-semibold cursor-pointer ${
                  galleryTab === "all" ? "bg-[#0B6BCB] text-white" : "text-[#4D6480]"
                }`}
              >
                All ({refSummary?.total ?? 0})
              </button>
              <button
                type="button"
                onClick={() => setGalleryTab("recent")}
                className={`px-3 py-1.5 rounded-lg font-semibold cursor-pointer ${
                  galleryTab === "recent" ? "bg-[#0B6BCB] text-white" : "text-[#4D6480]"
                }`}
              >
                New Download ({dlStatus?.saved_items?.length ?? 0})
              </button>
            </div>

            <select
              aria-label="Filter processed images by deity"
              value={galleryDeity}
              onChange={(e) => setGalleryDeity(e.target.value)}
              className="studio-select px-3 py-1.5 text-xs font-medium"
            >
              <option value="all">All Deities ({galleryDeities.length})</option>
              {galleryDeities.map(([did, cnt]) => (
                <option key={did} value={did}>
                  {did.replace(/_/g, " ")} ({cnt})
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={() => {
                queryClient.invalidateQueries({ queryKey: ["ref-summary"] });
                setGalleryVersion(Date.now());
              }}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-[#DCECFB] bg-white hover:bg-[#F7FBFF] text-xs font-semibold text-[#0B6BCB] cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Refresh
            </button>

            <button
              type="button"
              onClick={() => setGalleryExpanded((v) => !v)}
              className="px-3 py-1.5 rounded-xl border border-[#DCECFB] bg-white hover:bg-[#F7FBFF] text-xs font-semibold text-[#0B6BCB] cursor-pointer"
            >
              {galleryExpanded ? "Collapse" : "Expand Gallery"}
            </button>
          </div>
        </div>

        {galleryExpanded && (
          <>
            {displayedGalleryItems.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#CBE2F8] bg-[#F9FCFF] p-6 text-center text-xs text-[#5C728D]">
                No downloaded deity images awaiting verification yet. Click <strong>Start Playwright Download</strong> in Stage 1 above to collect authentic images from Google Images (&ldquo;{dlGoogleQuery}&rdquo;) &amp; Bing Images (&ldquo;{dlBingQuery}&rdquo;).
              </div>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-3 max-h-[520px] overflow-y-auto pr-1">
                {displayedGalleryItems.slice(0, 60).map((item) => (
                  <div
                    key={`${item.source}:${item.rel_path}`}
                    className="rounded-xl border border-[#DCECFB] bg-white overflow-hidden flex flex-col shadow-2xs"
                  >
                    <div className="relative aspect-[4/5] bg-[#EAF4FD] overflow-hidden">
                      <img
                        src={`${item.preview_url}&v=${galleryVersion}`}
                        alt={item.filename}
                        loading="lazy"
                        className="w-full h-full object-cover"
                      />
                      <span className="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded-full text-[9px] font-bold bg-white/90 text-[#0B6BCB] shadow-xs">
                        {item.source_badge}
                      </span>
                      <span className="absolute top-1.5 right-1.5 px-1.5 py-0.5 rounded-full text-[9px] font-bold bg-emerald-600/90 text-white">
                        Q {item.quality_score}
                      </span>
                    </div>
                    <div className="p-2 flex-1 flex flex-col justify-between gap-1.5">
                      <div>
                        <p className="text-[11px] font-bold text-[#0F2442] capitalize truncate">
                          {item.deity_id.replace(/_/g, " ")}
                        </p>
                        <p className="text-[10px] text-[#5C728D] truncate" title={item.rel_path}>
                          {item.width}×{item.height} • {item.filename}
                        </p>
                      </div>
                      <div className="flex items-center gap-1 pt-1 border-t border-[#EDF5FD]">
                        <button
                          type="button"
                          disabled={approveRefMutation.isPending}
                          onClick={() =>
                            approveRefMutation.mutate({
                              rel_path: item.rel_path,
                              source: item.source,
                              deity_id: item.deity_id,
                            })
                          }
                          title="Approve image and move directly to Stage 3 Posting Queue"
                          className="flex-1 inline-flex items-center justify-center gap-1 px-1.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[10px] font-semibold disabled:opacity-50 cursor-pointer"
                        >
                          <CheckCircle2 className="w-3 h-3" />
                          Approve
                        </button>
                        {item.can_delete && (
                          <button
                            type="button"
                            disabled={refineRefMutation.isPending}
                            onClick={() => refineRefMutation.mutate(item.rel_path)}
                            title={`Refine & auto-fit to ${dlFormat}`}
                            className="inline-flex items-center justify-center gap-1 px-1.5 py-1 rounded-lg bg-[#EAF5FF] hover:bg-[#D8ECFD] text-[#0B6BCB] text-[10px] font-semibold cursor-pointer"
                          >
                            <Wand2 className="w-3 h-3" />
                          </button>
                        )}
                        {item.can_delete && (
                          <button
                            type="button"
                            disabled={deleteRefMutation.isPending}
                            onClick={() => deleteRefMutation.mutate(item.rel_path)}
                            title="Reject & delete image"
                            className="inline-flex items-center justify-center px-1.5 py-1 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-600 text-[10px] font-semibold cursor-pointer"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* Handoff Bar from Stage 2 Processed Images -> Stage 3 Generate 10 Unique Lords */}
            <div className="pt-3 border-t border-[#E6F1FC] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <p className="text-xs text-[#4D6480]">
                Once your processed devotional images look authentic and clean, click <strong>Generate 10 Unique Lords</strong> to build captions, viral hashtags, and compliance checks for your final review &amp; <strong>Approve All</strong>.
              </p>
              <button
                type="button"
                disabled={generateBatchMutation.isPending}
                onClick={() => {
                  setBatchSize(dlFormat);
                  setSourceMode("best_quality");
                  generateBatchMutation.mutate();
                  batchSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                }}
                className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-[#0284C7] via-[#0B6BCB] to-[#1D70D8] hover:from-[#0369A1] hover:to-[#1758B0] text-white text-xs font-bold shadow-sm disabled:opacity-60 cursor-pointer shrink-0"
              >
                {generateBatchMutation.isPending ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Sparkles className="w-4 h-4" />
                )}
                All Images Look Good → Generate {batchCount} Unique Lords
              </button>
            </div>
          </>
        )}
      </section>

      {/* Stage 3: 10-Lord Unique Batch & IST Auto-Scheduler */}
      <section ref={batchSectionRef} className="studio-card p-5 sm:p-6 space-y-5">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-wider text-[#5A87B8]">
              Stage 3 • Queue &amp; Publishing (Approved Images Only — IST Auto-Scheduler)
            </p>
            <h1 className="text-xl font-bold text-[#0F2442] mt-0.5">
              10-Lord Unique Batch &amp; IST Auto-Scheduler
            </h1>
            <p className="text-xs text-[#5C728D] mt-1">
              Generates 10 unique deities with 4-layer perceptual deduplication, validates Facebook compliance, lets you review all 10, and schedules continuously across 3 daily IST windows.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <select
              aria-label="Target Facebook Page"
              value={activePageId}
              onChange={(e) => setSelectedPageId(Number(e.target.value))}
              className="studio-select px-3 py-2 text-xs font-medium"
            >
              {pages.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.page_name}
                </option>
              ))}
            </select>

            <select
              aria-label="Batch count"
              value={batchCount}
              onChange={(e) => setBatchCount(Number(e.target.value))}
              className="studio-select px-3 py-2 text-xs font-medium"
            >
              <option value={10}>10 Unique Lords</option>
              <option value={6}>6 Unique Lords</option>
              <option value={3}>3 Unique Lords</option>
            </select>

            <select
              aria-label="Batch language"
              value={batchLanguage}
              onChange={(e) => setBatchLanguage(e.target.value)}
              className="studio-select px-3 py-2 text-xs font-medium"
            >
              {["Telugu", "English", "Hindi", "Tamil", "Kannada", "Malayalam", "Tenglish", "Hinglish"].map(
                (lang) => (
                  <option key={lang} value={lang}>
                    {lang}
                  </option>
                )
              )}
            </select>

            <select
              aria-label="Image source strategy"
              value={sourceMode}
              onChange={(e) =>
                setSourceMode(e.target.value as "best_quality" | "refined_reference")
              }
              className="studio-select px-3 py-2 text-xs font-medium"
            >
              <option value="best_quality">Real Image Search Only (Google &amp; Bing — Zero AI)</option>
              <option value="refined_reference">Refined Authentic Search Art (Zero AI)</option>
            </select>

            <select
              aria-label="Batch size"
              value={batchSize}
              onChange={(e) => setBatchSize(e.target.value)}
              className="studio-select px-3 py-2 text-xs font-medium"
            >
              <option value="1080x1350">FB Post (1080 × 1350)</option>
              <option value="1080x1080">FB Square (1080 × 1080)</option>
              <option value="1080x1920">FB Reel (1080 × 1920)</option>
            </select>

            <button
              type="button"
              disabled={generateBatchMutation.isPending}
              onClick={() => generateBatchMutation.mutate()}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-[#0284C7] via-[#0B6BCB] to-[#1D70D8] hover:from-[#0369A1] hover:to-[#1758B0] text-white text-xs font-semibold shadow-sm disabled:opacity-60 cursor-pointer"
            >
              {generateBatchMutation.isPending ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  Generating {batchCount} Unique Posts...
                </>
              ) : (
                <>
                  <Sparkles className="w-3.5 h-3.5" />
                  Generate {batchCount} Unique Lords
                </>
              )}
            </button>
          </div>
        </div>

        {/* 3 IST Time Slots + Continuous Daily Auto-Mode Strip */}
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 pt-2">
          {IST_SLOTS_DISPLAY.map((s) => (
            <div
              key={s.key}
              className="rounded-xl border border-[#DCECFB] bg-[#F7FBFF] p-3.5 flex flex-col justify-between"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-bold uppercase text-[#0B6BCB] flex items-center gap-1">
                  <Clock className="w-3.5 h-3.5" />
                  {s.title}
                </span>
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[#E8F4FD] text-[#0B6BCB]">
                  {s.badge}
                </span>
              </div>
              <p className="text-sm font-bold text-[#0F2442] mt-1.5">{s.window}</p>
            </div>
          ))}

          {/* Continuous Daily Auto-Replenish Toggle */}
          <div className="rounded-xl border border-[#C6E1FA] bg-gradient-to-br from-[#EDF6FF] to-white p-3.5 flex flex-col justify-between">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-bold uppercase text-[#0B6BCB]">
                Continuous Daily Mode
              </span>
              <button
                type="button"
                onClick={() =>
                  toggleAutoModeMutation.mutate(!batchStatus?.auto_mode?.enabled)
                }
                className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold transition-colors cursor-pointer ${
                  batchStatus?.auto_mode?.enabled
                    ? "bg-emerald-600 text-white"
                    : "bg-slate-200 text-slate-700 hover:bg-slate-300"
                }`}
              >
                {batchStatus?.auto_mode?.enabled ? "ON • Daily" : "OFF"}
              </button>
            </div>
            <p className="text-[11px] text-[#4D6480] mt-1.5 flex items-center gap-1.5">
              <Fingerprint className="w-3.5 h-3.5 text-[#0B6BCB] shrink-0" />
              <span>
                <strong>{refSummary?.total ?? 0}</strong> temp refs indexed (auto-cleaned after publish) •{" "}
                <strong>{batchStatus?.stats?.ledger_tracked_posts ?? 0}</strong> tracked
              </span>
            </p>
          </div>
        </div>
      </section>

      {/* Review & Validation Queue (All 10 Generated Images) */}
      <section className="studio-card p-5 sm:p-6 space-y-4">
        <input
          ref={replaceInputRef}
          type="file"
          accept="image/*"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file && replacingGenId !== null) {
              replaceImageMutation.mutate({ genId: replacingGenId, file });
            }
            e.target.value = "";
            setReplacingGenId(null);
          }}
        />

        {/* Held / Excluded Deities Guardrail Notice */}
        {(heldData?.held_deities?.length ?? 0) > 0 && (
          <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 text-amber-900">
              <ShieldAlert className="w-4 h-4 text-amber-600 shrink-0" />
              <span>
                <strong>Held from Auto-Scheduler (awaiting cultural approval):</strong>{" "}
                {heldData?.held_deities.map((d) => d.name).join(", ")}
              </span>
            </div>
            <div className="flex items-center gap-1.5">
              {heldData?.held_deities.map((d) => (
                <button
                  key={d.id}
                  type="button"
                  onClick={() => approveDeityMutation.mutate({ deityId: d.id, approved: true })}
                  className="px-2.5 py-1 rounded-lg bg-white border border-amber-300 text-[11px] font-semibold text-amber-800 hover:bg-amber-100 cursor-pointer"
                >
                  Approve {d.name.split(" ")[0]}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-[#0F2442] flex items-center gap-2">
              <ShieldCheck className="w-5 h-5 text-[#0B6BCB]" />
              Review &amp; Validate Batch Before Posting ({reviewItems.length} Pending)
            </h2>
            <p className="text-xs text-[#5C728D] mt-0.5">
              Inspect every Lord image, perceptual uniqueness score, and Facebook policy compliance badge before scheduling or instant posting.
            </p>
          </div>

          {reviewItems.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={rearrangeBatchMutation.isPending}
                onClick={() => rearrangeBatchMutation.mutate()}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#B6DAF8] bg-[#F5FAFF] hover:bg-[#E7F3FF] text-[#0B6BCB] text-xs font-semibold disabled:opacity-50 cursor-pointer"
              >
                {rearrangeBatchMutation.isPending ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <RefreshCw className="w-3.5 h-3.5" />
                )}
                Clean &amp; Rearrange ({batchCount} New Hindu Gods)
              </button>
              <button
                type="button"
                disabled={approveAllMutation.isPending}
                onClick={() => approveAllMutation.mutate()}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#0B6BCB] hover:bg-[#0859AC] text-white text-xs font-semibold shadow-sm disabled:opacity-50 cursor-pointer"
              >
                {approveAllMutation.isPending ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <CheckCheck className="w-4 h-4" />
                )}
                Approve All {reviewItems.length} &amp; Auto-Schedule in IST Slots
              </button>
            </div>
          )}
        </div>

        {reviewLoading ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {Array.from({ length: 3 }).map((_, i) => (
              <div key={i} className="h-64 rounded-2xl bg-[#F4F9FE] animate-pulse" />
            ))}
          </div>
        ) : reviewItems.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[#C7DFF7] bg-[#F7FBFF] p-8 text-center space-y-1">
            <p className="text-sm font-semibold text-[#163052]">
              No pending batch images awaiting review
            </p>
            <p className="text-xs text-[#5C728D]">
              Click &ldquo;Generate 10 Unique Lords&rdquo; above to create a full deduplicated devotional batch for review and IST scheduling.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {reviewItems.map((item) => (
              <article
                key={item.id}
                className="rounded-2xl border border-[#DCECFB] bg-white overflow-hidden flex flex-col shadow-xs"
              >
                <div className="relative aspect-[4/3] bg-[#EAF5FF] overflow-hidden">
                  <img
                    src={item.image_url}
                    alt={item.deity_name}
                    className="w-full h-full object-cover"
                  />
                  <div className="absolute top-2 left-2 flex flex-wrap items-center gap-1">
                    <span className="px-2 py-0.5 rounded-full bg-white/95 text-[10px] font-bold text-[#0B6BCB] shadow-xs">
                      Unique {item.uniqueness_score}%
                    </span>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-bold shadow-xs ${
                        item.compliance_score >= 90
                          ? "bg-emerald-500 text-white"
                          : "bg-amber-500 text-white"
                      }`}
                    >
                      FB Policy {item.compliance_score}%
                    </span>
                    {typeof item.sharpness_score === "number" && (
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold shadow-xs ${
                          item.sharpness_score >= 25
                            ? "bg-sky-600 text-white"
                            : "bg-rose-500 text-white"
                        }`}
                      >
                        Sharp {Math.round(item.sharpness_score)}
                      </span>
                    )}
                  </div>
                  {item.quality_suggestion && recreatingGenId !== item.id && (
                    <div className="absolute bottom-2 left-2 right-2">
                      <span className="inline-block max-w-full truncate px-2.5 py-0.5 rounded-lg bg-[#0F2442]/80 backdrop-blur text-[10px] font-semibold text-white">
                        {item.quality_suggestion}
                      </span>
                    </div>
                  )}
                  {recreatingGenId === item.id && (
                    <div className="absolute inset-0 bg-[#0F2442]/75 backdrop-blur-[2px] flex flex-col items-center justify-center p-4 text-center text-white gap-2">
                      <Loader2 className="w-7 h-7 animate-spin text-sky-300" />
                      <p className="text-xs font-bold">Recreating {item.deity_name}...</p>
                      <p className="text-[10px] text-sky-100 leading-snug">
                        Fetching fresh zero-text art, running deduplication &amp; updating timeless caption
                      </p>
                    </div>
                  )}
                </div>

                <div className="p-3.5 flex-1 flex flex-col gap-2">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-[#0F2442] truncate">
                      {item.deity_name}
                    </h3>
                    <span className="text-[10px] font-semibold text-[#5C728D] shrink-0">
                      {item.style}
                    </span>
                  </div>

                  {item.slot_label && (
                    <p className="text-[11px] font-semibold text-[#0B6BCB] flex items-center gap-1">
                      <Clock className="w-3 h-3" />
                      {item.slot_label}
                    </p>
                  )}

                  <p className="text-xs text-[#486280] line-clamp-3 font-mantra leading-relaxed">
                    {item.caption}
                  </p>

                  <div className="flex flex-wrap gap-1 mt-auto">
                    {item.hashtags.slice(0, 4).map((t) => (
                      <span
                        key={t}
                        className="px-2 py-0.5 rounded-full bg-[#EBF5FF] text-[#0B6BCB] text-[10px] font-semibold"
                      >
                        {t}
                      </span>
                    ))}
                  </div>

                  <div className="pt-2.5 border-t border-[#ECF3FA] space-y-2">
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={replaceImageMutation.isPending}
                        onClick={() => {
                          setReplacingGenId(item.id);
                          replaceInputRef.current?.click();
                        }}
                        title="Replace with an authentic devotional reference photo (dedupe checked)"
                        className="flex-1 inline-flex items-center justify-center gap-1 px-2 py-1 rounded-lg border border-[#D4E6F8] bg-[#F8FBFF] hover:bg-[#EAF5FF] text-[#0B6BCB] text-[11px] font-semibold cursor-pointer"
                      >
                        <ImageUp className="w-3 h-3" />
                        Replace Art
                      </button>
                      <button
                        type="button"
                        disabled={refineImageMutation.isPending}
                        onClick={() => refineImageMutation.mutate(item.id)}
                        title="Refine existing image with traditional gold temple frame & clarity"
                        className="flex-1 inline-flex items-center justify-center gap-1 px-2 py-1 rounded-lg border border-[#D4E6F8] bg-[#F8FBFF] hover:bg-[#EAF5FF] text-[#0B6BCB] text-[11px] font-semibold cursor-pointer"
                      >
                        <Wand2 className="w-3 h-3" />
                        Refine
                      </button>
                    </div>

                    <div className="flex items-center justify-between gap-1.5">
                      <button
                        type="button"
                        disabled={approveOneMutation.isPending}
                        onClick={() => approveOneMutation.mutate(item.id)}
                        className="flex-1 inline-flex items-center justify-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#0B6BCB] hover:bg-[#0859AC] text-white text-[11px] font-semibold cursor-pointer"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        Schedule
                      </button>

                      <button
                        type="button"
                        disabled={instantPostMutation.isPending}
                        onClick={() => instantPostMutation.mutate(item.id)}
                        title="Post immediately to Facebook Page"
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[#A5CBF0] bg-[#F3F9FF] hover:bg-[#E2F1FE] text-[#0B6BCB] text-[11px] font-semibold cursor-pointer"
                      >
                        <Send className="w-3 h-3" />
                        Now
                      </button>

                      <button
                        type="button"
                        disabled={regenOneMutation.isPending}
                        onClick={() => regenOneMutation.mutate(item.id)}
                        title="Recreate with fresh zero-text devotional image & timeless caption"
                        className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg border border-[#D4E6F8] bg-white text-[#486280] hover:text-[#0B6BCB] hover:bg-[#F1F8FE] text-[11px] font-semibold disabled:opacity-60 cursor-pointer"
                      >
                        <RefreshCw className={`w-3 h-3 ${recreatingGenId === item.id ? "animate-spin text-[#0B6BCB]" : ""}`} />
                        {recreatingGenId === item.id ? "Recreating..." : "Recreate"}
                      </button>

                      <button
                        type="button"
                        onClick={() => rejectOneMutation.mutate(item.id)}
                        title="Reject & remove"
                        className="p-1.5 rounded-lg text-[#5C728D] hover:text-rose-600 hover:bg-rose-50 cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* Bottom Calendar + Scheduled Queue */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <section className="lg:col-span-7 studio-card p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-base font-bold text-[#0F2442] flex items-center gap-2">
              <CalendarDays className="w-4 h-4 text-[#0B6BCB]" />
              {calendar.monthLabel} (IST Schedule)
            </h2>
            <span className="text-xs text-[#5C728D]">
              {batchStatus?.stats?.scheduled_total ?? 0} scheduled •{" "}
              {batchStatus?.stats?.posted_total ?? 0} posted
            </span>
          </div>

          <div className="grid grid-cols-7 gap-1.5 text-center text-[11px] font-bold text-[#5C728D] mb-2">
            {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((d) => (
              <div key={d}>{d}</div>
            ))}
          </div>

          <div className="grid grid-cols-7 gap-1.5">
            {Array.from({ length: calendar.startOffset }).map((_, i) => (
              <div key={`empty-${i}`} className="h-16 rounded-xl bg-[#F8FBFE]" />
            ))}
            {Array.from({ length: calendar.daysInMonth }).map((_, idx) => {
              const day = idx + 1;
              const key = `${calendar.year}-${calendar.month}-${day}`;
              const dayPosts = calendar.byDate[key] || [];
              const isToday = new Date().getDate() === day;
              return (
                <div
                  key={day}
                  className={`h-16 rounded-xl p-1.5 border flex flex-col justify-between ${
                    isToday ? "bg-[#EAF5FF] border-[#0B6BCB]" : "bg-white border-[#E5F0FA]"
                  }`}
                >
                  <span
                    className={`text-xs font-semibold ${
                      isToday ? "text-[#0B6BCB]" : "text-[#3B526E]"
                    }`}
                  >
                    {day}
                  </span>
                  {dayPosts.length > 0 && (
                    <div className="truncate rounded-md bg-[#0B6BCB] text-white text-[10px] font-semibold px-1.5 py-0.5">
                      {dayPosts[0].deity_name.split(" ")[0]}
                      {dayPosts.length > 1 ? ` +${dayPosts.length - 1}` : ""}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>

        <section className="lg:col-span-5 studio-card p-5 space-y-4">
          {(() => {
            const activeQueuePosts = posts.filter(
              (p) => p.status === "scheduled" || p.status === "pending" || p.status === "failed"
            );
            const completedCount = posts.filter((p) => p.status === "posted").length;
            return (
              <>
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <h2 className="text-base font-bold text-[#0F2442]">
                    Scheduled &amp; Publishing Queue
                  </h2>
                  <span className="text-[11px] font-semibold text-[#5A87B8]">
                    {activeQueuePosts.length} queued
                    {completedCount > 0 ? ` • ${completedCount} published (moved to History)` : ""}
                  </span>
                </div>

                {postsLoading ? (
                  <div className="h-40 animate-pulse bg-[#F5FAFF] rounded-xl" />
                ) : activeQueuePosts.length === 0 ? (
                  <div className="py-10 text-center text-sm text-[#5C728D] bg-[#F7FBFF] rounded-xl border border-dashed border-[#CBE0F5]">
                    {completedCount > 0
                      ? `All ${completedCount} post(s) have already been published to Facebook! View them in History — Auto-Cycle will generate the next batch automatically.`
                      : "No scheduled posts yet. Generate a 10-Lord batch above and click Approve All."}
                  </div>
                ) : (
                  <div className="space-y-3 max-h-[420px] overflow-y-auto pr-1 sky-scroll">
                    {activeQueuePosts.map((p) => (
                      <div
                        key={p.id}
                        className="p-3 rounded-xl border border-[#E2EEF9] bg-[#F9FCFF] flex items-center gap-3"
                      >
                        {p.image_url ? (
                          <img
                            src={p.image_url}
                            alt={p.deity_name}
                            className="w-12 h-12 rounded-lg object-cover border border-[#D8E9FA] shrink-0"
                          />
                        ) : (
                          <div className="w-12 h-12 rounded-lg bg-[#EAF5FF] flex items-center justify-center text-[#0B6BCB] font-mantra shrink-0">
                            ॐ
                          </div>
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-xs font-bold text-[#0F2442] truncate">{p.deity_name}</p>
                            <span
                              className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${
                                p.status === "scheduled"
                                  ? "bg-[#E8F4FD] text-[#0B6BCB]"
                                  : p.status === "failed"
                                  ? "bg-rose-50 text-rose-700"
                                  : "bg-slate-100 text-slate-600"
                              }`}
                            >
                              {p.status}
                            </span>
                          </div>
                          <p className="text-[11px] text-[#5C728D] truncate mt-0.5">
                            {p.page_name} •{" "}
                            {p.scheduled_at
                              ? new Date(p.scheduled_at).toLocaleString("en-IN", {
                                  timeZone: "Asia/Kolkata",
                                  dateStyle: "medium",
                                  timeStyle: "short",
                                }) + " IST"
                              : "Pending"}
                          </p>
                          {p.error && (
                            <p className="text-[11px] text-rose-600 truncate mt-0.5">{p.error}</p>
                          )}
                        </div>
                        {(p.status === "scheduled" || p.status === "failed") && (
                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              disabled={
                                runScheduleNowMutation.isPending ||
                                schedulerLive?.active_run?.status === "running"
                              }
                              onClick={() => runScheduleNowMutation.mutate({ mode: "run_next", post_id: p.id })}
                              title={
                                p.status === "failed"
                                  ? "Retry publishing this failed post now"
                                  : "Start Schedule Run Now for this post"
                              }
                              className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[10px] font-bold disabled:opacity-50 cursor-pointer ${
                                p.status === "failed"
                                  ? "bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200"
                                  : "bg-[#E8F4FD] hover:bg-[#D5EBFD] text-[#0B6BCB]"
                              }`}
                            >
                              <Play className="w-3 h-3 fill-current" />
                              {p.status === "failed" ? "Retry Now" : "Run Now"}
                            </button>
                            {p.status === "scheduled" && (
                              <button
                                type="button"
                                onClick={() => cancelScheduledMutation.mutate(p.id)}
                                title="Cancel scheduled post"
                                className="p-1.5 rounded-lg text-[#5C728D] hover:text-rose-600 hover:bg-rose-50 cursor-pointer"
                              >
                                <XCircle className="w-4 h-4" />
                              </button>
                            )}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </>
            );
          })()}
        </section>
      </div>
    </div>
  );
}
