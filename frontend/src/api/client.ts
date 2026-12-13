import type {
  BatchReviewItem,
  BatchStatusResponse,
  Deity,
  DownloadJobStatus,
  FbPage,
  Generation,
  Occasion,
  ProviderHealth,
  ScheduledPost,
  StudioOptionsMeta,
} from "../types";

import {
  DEFAULT_CLOUD_SERVER_URL,
  getConfiguredServerUrl,
  isHostedOnGitHubPages,
  isStaticStudioMode,
  setConfiguredServerUrl,
  staticDemoApi,
} from "./staticDemo";

export {
  DEFAULT_CLOUD_SERVER_URL,
  getConfiguredServerUrl,
  isHostedOnGitHubPages,
  isStaticStudioMode,
  setConfiguredServerUrl,
};

export function resolveApiUrl(path: string): string {
  if (!path || /^https?:\/\//i.test(path) || path.startsWith("data:") || path.startsWith("blob:")) {
    return path;
  }
  const base = getConfiguredServerUrl();
  if (!base) return path;
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}

const URL_FIELDS = new Set(["image_url", "proof_screenshot_url", "preview_url"]);

function rewriteRelativeMediaUrls<T>(payload: T): T {
  const base = getConfiguredServerUrl();
  if (!base || payload === null || payload === undefined || typeof payload !== "object") {
    return payload;
  }
  if (Array.isArray(payload)) {
    return payload.map((item) => rewriteRelativeMediaUrls(item)) as unknown as T;
  }
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(payload as Record<string, unknown>)) {
    if (
      URL_FIELDS.has(k) &&
      typeof v === "string" &&
      (v.startsWith("/media/") || v.startsWith("/api/"))
    ) {
      out[k] = `${base}${v}`;
    } else if (v && typeof v === "object") {
      out[k] = rewriteRelativeMediaUrls(v);
    } else {
      out[k] = v;
    }
  }
  return out as T;
}

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const fullUrl = resolveApiUrl(url);
  const method = (init?.method || "GET").toUpperCase();
  const maxAttempts = method === "GET" ? 3 : 2;
  let lastErr: unknown = null;

  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    try {
      const res = await fetch(fullUrl, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          ...(init?.headers || {}),
        },
      });
      if (!res.ok) {
        let msg = `Request failed (${res.status})`;
        try {
          const body = await res.json();
          if (body?.detail) msg = String(body.detail);
        } catch {
          // ignore
        }
        throw new Error(msg);
      }
      const data = (await res.json()) as T;
      return rewriteRelativeMediaUrls(data);
    } catch (err) {
      lastErr = err;
      const isNetworkErr =
        err instanceof TypeError ||
        (err instanceof Error && /failed to fetch|network|connection/i.test(err.message));
      if (isNetworkErr && attempt < maxAttempts) {
        await new Promise((r) => setTimeout(r, attempt * 1500));
        continue;
      }
      if (isNetworkErr) {
        const target = getConfiguredServerUrl() || "local Studio server (127.0.0.1:8000)";
        throw new Error(
          `Could not reach ${target} (Render Free instances may take ~30s to wake up). Please wait a moment and try again.`
        );
      }
      throw err;
    }
  }
  throw lastErr instanceof Error ? lastErr : new Error("Network request failed");
}

const liveApi = {
  getDeities: (params?: { group?: string; q?: string }) => {
    const sp = new URLSearchParams();
    if (params?.group && params.group !== "All") sp.set("group", params.group);
    if (params?.q) sp.set("q", params.q);
    const qs = sp.toString();
    return apiFetch<Deity[]>(`/api/deities${qs ? `?${qs}` : ""}`);
  },

  getOccasions: () => apiFetch<Occasion[]>("/api/occasions"),

  getOptionsMeta: () => apiFetch<StudioOptionsMeta>("/api/meta/options"),

  generateFull: (body: {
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
  }) =>
    apiFetch<Generation>("/api/generate", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  regenerateImage: (body: {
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
  }) =>
    apiFetch<{ image_url: string; provider: string; seed: number; prompt: string }>(
      "/api/generate/image",
      {
        method: "POST",
        body: JSON.stringify(body),
      }
    ),

  rewriteCaption: (body: {
    deity_id: string;
    occasion_id: string | null;
    language: string;
    mode: "template" | "llm";
    include_ai_disclosure?: boolean;
    hashtag_count?: number;
  }) =>
    apiFetch<{ caption: string; hashtags: string[] }>("/api/generate/caption", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  refreshHashtags: (deity_id: string, occasion_id?: string | null, count = 6) => {
    const sp = new URLSearchParams({ deity_id, count: String(count) });
    if (occasion_id) sp.set("occasion_id", occasion_id);
    return apiFetch<{ hashtags: string[] }>(`/api/generate/hashtags?${sp.toString()}`, {
      method: "POST",
    });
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
  }) => {
    const fd = new FormData();
    fd.append("file", params.file);
    fd.append("deity_id", params.deity_id);
    if (params.occasion_id) fd.append("occasion_id", params.occasion_id);
    fd.append("language", params.language);
    fd.append("size", params.size);
    fd.append("add_frame", String(params.add_frame));
    fd.append("add_mantra_overlay", String(params.add_mantra_overlay));
    fd.append("add_watermark", String(params.add_watermark));
    fd.append("watermark_text", params.watermark_text);
    const res = await fetch(resolveApiUrl("/api/generate/upload"), { method: "POST", body: fd });
    if (!res.ok) {
      let msg = `Upload failed (${res.status})`;
      try {
        const b = await res.json();
        if (b?.detail) msg = String(b.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return rewriteRelativeMediaUrls((await res.json()) as Generation);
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
  }) => {
    const fd = new FormData();
    fd.append("reference_image", params.file);
    fd.append("deity_id", params.deity_id);
    if (params.occasion_id) fd.append("occasion_id", params.occasion_id);
    fd.append("style", params.style);
    fd.append("size", params.size);
    fd.append("language", params.language);
    fd.append("caption_mode", params.caption_mode);
    fd.append("reference_mode", params.reference_mode);
    if (params.extra_prompt) fd.append("extra_prompt", params.extra_prompt);
    fd.append("add_frame", String(params.add_frame));
    fd.append("add_mantra_overlay", String(params.add_mantra_overlay));
    fd.append("add_watermark", String(params.add_watermark));
    fd.append("watermark_text", params.watermark_text);
    fd.append("include_ai_disclosure", String(params.include_ai_disclosure));
    fd.append("save_to_library", String(params.save_to_library));
    fd.append("hashtag_count", String(params.hashtag_count ?? 6));

    const res = await fetch(resolveApiUrl("/api/generate/with-reference"), { method: "POST", body: fd });
    if (!res.ok) {
      let msg = `Reference generation failed (${res.status})`;
      try {
        const b = await res.json();
        if (b?.detail) msg = String(b.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return rewriteRelativeMediaUrls((await res.json()) as Generation);
  },

  getGenerations: (params?: { deity_id?: string; status?: string }) => {
    const sp = new URLSearchParams();
    if (params?.deity_id && params.deity_id !== "all") sp.set("deity_id", params.deity_id);
    if (params?.status && params.status !== "all") sp.set("status", params.status);
    const qs = sp.toString();
    return apiFetch<Generation[]>(`/api/generations${qs ? `?${qs}` : ""}`);
  },

  updateGeneration: (id: number, body: { caption?: string; hashtags?: string[] }) =>
    apiFetch<Generation>(`/api/generations/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  deleteGeneration: (id: number) =>
    apiFetch<{ deleted: boolean }>(`/api/generations/${id}`, { method: "DELETE" }),

  getFbPages: () => apiFetch<FbPage[]>("/api/facebook/pages"),

  createFbPage: (body: {
    page_name: string;
    page_id?: string;
    page_url?: string;
    method: "browser" | "graph_api";
    session_dir?: string;
    access_token?: string;
    is_default?: boolean;
  }) =>
    apiFetch<FbPage>("/api/facebook/pages", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  deleteFbPage: (id: number) =>
    apiFetch<{ deleted: boolean }>(`/api/facebook/pages/${id}`, { method: "DELETE" }),

  openEdgeSession: (session_dir?: string, page_url?: string) => {
    const sp = new URLSearchParams();
    if (session_dir) sp.set("session_dir", session_dir);
    if (page_url) sp.set("page_url", page_url);
    const qs = sp.toString();
    return apiFetch<{ launched: boolean; message: string; session_dir: string }>(
      `/api/facebook/open-session${qs ? `?${qs}` : ""}`,
      { method: "POST" }
    );
  },

  postNow: (body: {
    generation_id: number;
    page_id: number;
    caption?: string;
    hashtags?: string[];
  }) =>
    apiFetch<ScheduledPost>("/api/facebook/post", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  schedulePost: (body: {
    generation_id: number;
    page_id: number;
    scheduled_at: string;
    caption?: string;
    hashtags?: string[];
  }) =>
    apiFetch<ScheduledPost>("/api/facebook/schedule", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getSchedule: () => apiFetch<ScheduledPost[]>("/api/facebook/schedule"),

  cancelScheduled: (postId: number) =>
    apiFetch<{ cancelled: boolean }>(`/api/facebook/schedule/${postId}`, { method: "DELETE" }),

  autoPlanWeek: (body: {
    page_id: number;
    days?: number;
    post_hour?: number;
    post_minute?: number;
    language?: string;
    style?: string;
    size?: string;
  }) =>
    apiFetch<ScheduledPost[]>("/api/facebook/auto-plan", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getProvidersHealth: () => apiFetch<{ providers: ProviderHealth[] }>("/api/providers/health"),

  getSettings: () => apiFetch<{ values: Record<string, string> }>("/api/settings"),

  updateSettings: (values: Record<string, string>) =>
    apiFetch<{ values: Record<string, string> }>("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ values }),
    }),

  generateUniqueBatch: (body: {
    count?: number;
    language?: string;
    size?: string;
    source_mode?: "best_quality" | "refined_reference";
    add_frame?: boolean;
    add_mantra_overlay?: boolean;
    include_ai_disclosure?: boolean;
  }) =>
    apiFetch<{
      batch_id: string;
      count: number;
      items: BatchReviewItem[];
      suggested_slots: { scheduled_at_utc: string; scheduled_at_ist: string; slot_label: string }[];
      skipped_duplicates?: number;
      prefetch_triggered?: boolean;
      notice?: string;
    }>("/api/batch/generate", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  rearrangeBatch: (body: {
    count?: number;
    language?: string;
    size?: string;
    source_mode?: "best_quality" | "refined_reference";
    add_frame?: boolean;
    add_mantra_overlay?: boolean;
    include_ai_disclosure?: boolean;
  }) =>
    apiFetch<{
      batch_id: string;
      cleared_count: number;
      count: number;
      items: BatchReviewItem[];
      suggested_slots: { scheduled_at_utc: string; scheduled_at_ist: string; slot_label: string }[];
      skipped_duplicates?: number;
      prefetch_triggered?: boolean;
      notice?: string;
    }>("/api/batch/rearrange", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getBatchReview: () =>
    apiFetch<{ pending_count: number; excluded_duplicates?: number; items: BatchReviewItem[] }>("/api/batch/review"),

  approveBatchItem: (genId: number, pageId: number) =>
    apiFetch<ScheduledPost>(`/api/batch/${genId}/approve?page_id=${pageId}`, {
      method: "POST",
    }),

  rejectBatchItem: (genId: number) =>
    apiFetch<{ rejected: boolean; id: number }>(`/api/batch/${genId}/reject`, {
      method: "POST",
    }),

  regenerateBatchItem: (genId: number) =>
    apiFetch<BatchReviewItem>(`/api/batch/${genId}/regenerate`, {
      method: "POST",
    }),

  approveAllBatch: (pageId: number, generationIds: number[] = []) =>
    apiFetch<{ scheduled_count: number; posts: ScheduledPost[] }>("/api/batch/approve-all", {
      method: "POST",
      body: JSON.stringify({ page_id: pageId, generation_ids: generationIds }),
    }),

  getBatchStatus: () => apiFetch<BatchStatusResponse>("/api/batch/status"),

  updateAutoMode: (body: {
    enabled: boolean;
    auto_approve: boolean;
    page_id: number;
    language: string;
    size: string;
    target_buffer_posts?: number;
  }) =>
    apiFetch<{ auto_mode: BatchStatusResponse["auto_mode"] }>("/api/batch/auto-mode", {
      method: "PUT",
      body: JSON.stringify(body),
    }),

  replaceBatchItemImage: async (
    genId: number,
    file: File,
    opts?: { style?: string; add_frame?: boolean; save_to_library?: boolean }
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    if (opts?.style) fd.append("style", opts.style);
    fd.append("add_frame", String(opts?.add_frame ?? false));
    fd.append("save_to_library", String(opts?.save_to_library ?? true));
    const res = await fetch(resolveApiUrl(`/api/batch/${genId}/replace-image`), { method: "POST", body: fd });
    if (!res.ok) {
      let msg = `Image replacement failed (${res.status})`;
      try {
        const b = await res.json();
        if (b?.detail) msg = String(b.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return rewriteRelativeMediaUrls((await res.json()) as BatchReviewItem);
  },

  refineBatchItemImage: (genId: number, addFrame = true) =>
    apiFetch<BatchReviewItem>(`/api/batch/${genId}/refine-image?add_frame=${addFrame}`, {
      method: "POST",
    }),

  getHeldDeities: () =>
    apiFetch<{
      held_deities: { id: string; name: string; category: string; allow_auto_schedule: boolean }[];
    }>("/api/batch/deity-approvals"),

  getReferenceSummary: (deityId?: string) =>
    apiFetch<import("../types").ReferenceSummaryResponse>(
      `/api/batch/references${deityId && deityId !== "all" ? `?deity_id=${encodeURIComponent(deityId)}` : ""}`
    ),

  refineReferenceImage: (relPath: string, targetFormat: string) =>
    apiFetch<{ refined: boolean; rel_path: string; width: number; height: number; sharpness_score: number }>(
      "/api/batch/references/refine",
      {
        method: "POST",
        body: JSON.stringify({ rel_path: relPath, target_format: targetFormat }),
      }
    ),

  deleteReferenceImage: (relPath: string) =>
    apiFetch<{ deleted: boolean; rel_path: string }>(
      `/api/batch/references/item?path=${encodeURIComponent(relPath)}`,
      { method: "DELETE" }
    ),

  approveReferenceToQueue: (body: {
    rel_path: string;
    source?: string;
    deity_id: string;
    page_id: number;
    language?: string;
    size?: string;
  }) =>
    apiFetch<ScheduledPost>("/api/batch/references/approve-item", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  startReferenceDownload: (body: {
    sources: string[];
    use_live_browser: boolean;
    show_browser: boolean;
    target_format: string;
    images_per_deity: number;
    only_missing: boolean;
    deity_ids?: string[];
    google_query?: string;
    bing_query?: string;
  }) =>
    apiFetch<DownloadJobStatus>("/api/batch/references/download", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getReferenceDownloadStatus: () =>
    apiFetch<DownloadJobStatus>("/api/batch/references/download/status"),

  cancelReferenceDownload: () =>
    apiFetch<DownloadJobStatus>("/api/batch/references/download/cancel", {
      method: "POST",
    }),

  setDeityApproval: (deityId: string, approved: boolean) =>
    apiFetch<{ deity_id: string; name: string; allow_auto_schedule: boolean }>(
      `/api/batch/deity-approval/${deityId}?approved=${approved}`,
      { method: "PUT" }
    ),

  getSchedulerLive: () =>
    apiFetch<import("../types").SchedulerLiveState>("/api/batch/scheduler/live"),

  runScheduleNow: (body?: { mode?: "run_next" | "check_due"; post_id?: number }) =>
    apiFetch<import("../types").SchedulerLiveState>("/api/batch/scheduler/run-now", {
      method: "POST",
      body: JSON.stringify({
        mode: body?.mode ?? "run_next",
        post_id: body?.post_id ?? null,
      }),
    }),

  startAutoCycle: (body: {
    pacing_minutes: number;
    daily_post_cap: number;
    batch_size: number;
    language: string;
    size: string;
    page_id: number;
    auto_regenerate: boolean;
    respect_ist_window: boolean;
    auto_shutdown_at_window_end?: boolean;
    window_start_ist?: string;
    window_end_ist?: string;
  }) =>
    apiFetch<import("../types").SchedulerLiveState>("/api/batch/scheduler/auto-cycle/start", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  stopAutoCycle: () =>
    apiFetch<import("../types").SchedulerLiveState>("/api/batch/scheduler/auto-cycle/stop", {
      method: "POST",
    }),

  updateAutoCycle: (body: {
    pacing_minutes?: number;
    daily_post_cap?: number;
    auto_regenerate?: boolean;
    respect_ist_window?: boolean;
    auto_shutdown_at_window_end?: boolean;
    window_start_ist?: string;
    window_end_ist?: string;
  }) =>
    apiFetch<import("../types").SchedulerLiveState>("/api/batch/scheduler/auto-cycle/update", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  prefetchLatestGodImages: (body?: {
    target_format?: string;
    images_per_deity?: number;
    show_browser?: boolean;
    google_query?: string;
    bing_query?: string;
  }) =>
    apiFetch<DownloadJobStatus>("/api/batch/references/prefetch-latest", {
      method: "POST",
      body: JSON.stringify({
        target_format: body?.target_format ?? "1080x1350",
        images_per_deity: body?.images_per_deity ?? 2,
        show_browser: body?.show_browser ?? false,
        google_query: body?.google_query ?? "Hindu Deities",
        bing_query: body?.bing_query ?? "Hindu Deities 4K",
      }),
    }),
};

export const api: typeof liveApi = isStaticStudioMode()
  ? (staticDemoApi as unknown as typeof liveApi)
  : liveApi;
