export type TabKey = "create" | "history" | "schedule" | "settings";

export interface Deity {
  id: string;
  name: string;
  short_name: string;
  category: string;
  filter_group: string;
  iconography: string;
  palette: string;
  mantra: string;
  weekday: string;
  hashtags: string[];
  sort_order: number;
}

export interface Occasion {
  id: string;
  name: string;
  tithi_or_date: string;
  hashtags: string[];
  greeting: string;
  default_deity_id: string;
}

export interface Generation {
  id: number;
  deity_id: string;
  deity_name: string;
  occasion_id: string | null;
  style: string;
  size: string;
  language: string;
  prompt: string;
  seed: number;
  provider: string;
  image_url: string;
  caption: string;
  hashtags: string[];
  status: string;
  created_at: string;
}

export interface FbPage {
  id: number;
  page_id: string;
  page_name: string;
  page_url: string;
  method: "browser" | "graph_api";
  session_dir: string;
  has_token: boolean;
  session_ready: boolean;
  is_default: boolean;
  created_at: string;
}

export interface ScheduledPost {
  id: number;
  generation_id: number;
  fb_page_id: number;
  page_name: string;
  deity_id: string;
  deity_name: string;
  image_url: string;
  caption: string;
  scheduled_at: string | null;
  posted_at: string | null;
  fb_post_id: string;
  proof_screenshot_url: string;
  verified_in_feed?: boolean;
  verification_note?: string;
  error: string;
  status: string;
}

export interface ProviderHealth {
  name: string;
  available: boolean;
  detail: string;
}

export interface StudioOptionsMeta {
  styles: string[];
  sizes: { value: string; label: string }[];
  languages: string[];
}

export interface BatchReviewItem {
  id: number;
  batch_id: string;
  deity_id: string;
  deity_name: string;
  style: string;
  size: string;
  language: string;
  provider: string;
  image_url: string;
  caption: string;
  hashtags: string[];
  status: string;
  approval_status: string;
  uniqueness_score: number;
  compliance_score: number;
  sharpness_score?: number;
  quality_suggestion?: string;
  compliance_notes: string;
  slot_label: string;
  created_at: string;
}

export interface FreeSourceInfo {
  id: string;
  label: string;
  hub_url: string;
  license: string;
}

export interface ReferenceGalleryItem {
  filename: string;
  rel_path: string;
  source: string;
  source_badge: string;
  preview_url: string;
  deity_id: string;
  width: number;
  height: number;
  quality_score: number;
  palette: string;
  can_delete: boolean;
}

export interface ReferenceSummaryResponse {
  reference_dir: string;
  total: number;
  excluded_posted_count?: number;
  posted_history_count?: number;
  by_deity: Record<string, number>;
  sources_catalog: FreeSourceInfo[];
  items: ReferenceGalleryItem[];
}

export interface DownloadJobStatus {
  status: "idle" | "running" | "completed" | "cancelled" | "failed";
  progress_percent: number;
  sources?: string[];
  use_live_browser?: boolean;
  show_browser?: boolean;
  target_format: string;
  only_missing: boolean;
  images_per_deity: number;
  current_deity: string;
  current_source?: string;
  processed_deities: number;
  total_deities: number;
  saved: number;
  skipped_duplicate: number;
  skipped_blurry: number;
  skipped_license: number;
  skipped_offtopic: number;
  errors: number;
  blocked_sources?: string[];
  saved_items: {
    deity_id: string;
    folder: string;
    filename: string;
    rel_path?: string;
    preview_url?: string;
    source_id?: string;
    source_label?: string;
    sharpness: number;
    license: string;
    format: string;
    title?: string;
  }[];
  logs: string[];
  started_at: string;
  finished_at: string;
}

export interface BatchStatusResponse {
  auto_mode: {
    enabled: boolean;
    auto_approve: boolean;
    page_id: number;
    language: string;
    size: string;
    target_buffer_posts: number;
  };
  ist_windows: { key: string; label: string }[];
  next_open_slots: {
    scheduled_at_utc: string;
    scheduled_at_ist: string;
    slot_label: string;
  }[];
  stats: {
    ledger_tracked_posts: number;
    posted_total: number;
    posted_history_total?: number;
    scheduled_total: number;
    pending_review: number;
  };
}

export interface SchedulerStepState {
  key: string;
  label: string;
  status: "pending" | "active" | "done" | "failed" | "skipped";
  detail: string;
  updated_at: string;
}

export interface CompletedScheduledPost {
  post_id: number;
  generation_id: number;
  deity_id: string;
  deity_name: string;
  page_name: string;
  page_url: string;
  caption: string;
  hashtags: string[];
  image_url: string;
  fb_post_id: string;
  proof_screenshot_url: string;
  verified_in_feed: boolean;
  verification_note: string;
  posted_at_ist: string;
  status: string;
}

export interface SchedulerLiveState {
  scheduler_running: boolean;
  poll_interval_seconds: number;
  poll_count: number;
  last_poll_ist: string;
  next_poll_ist: string;
  last_poll_note: string;
  current_ist_time: string;
  scheduled_count: number;
  posted_today_count: number;
  next_due_post: {
    post_id: number;
    generation_id: number;
    deity_name: string;
    page_name: string;
    scheduled_at_ist: string;
    countdown_text: string;
    is_due_now: boolean;
    image_url: string;
  } | null;
  active_run: {
    status: "idle" | "running" | "completed" | "deferred" | "failed";
    trigger: string;
    post_id: number | null;
    deity_name: string;
    page_name: string;
    image_url: string;
    started_at_ist: string;
    finished_at_ist: string;
    error: string;
    steps: SchedulerStepState[];
  };
  completed_post: CompletedScheduledPost | null;
  recent_runs: {
    post_id: number;
    deity_name: string;
    page_name: string;
    trigger: string;
    status: string;
    verified_in_feed?: boolean;
    fb_post_id?: string;
    proof_screenshot_url?: string;
    image_url?: string;
    error?: string;
    finished_at_ist: string;
  }[];
  logs: string[];
  active_window?: {
    enabled: boolean;
    start_ist: string;
    end_ist: string;
    normal_start_ist?: string;
    normal_end_ist?: string;
    override_date_ist?: string;
    override_active?: boolean;
    label: string;
    is_active_now: boolean;
    next_start_ist: string;
  };
  auto_cycle?: {
    enabled: boolean;
    status: "idle" | "posting" | "waiting_delay" | "regenerating" | "paused_night" | "paused_daily_cap" | "stopped";
    cycle_number: number;
    batch_size: number;
    posted_in_cycle: number;
    total_posted_auto: number;
    pacing_minutes: number;
    daily_post_cap: number;
    respect_ist_window: boolean;
    auto_shutdown_at_window_end?: boolean;
    window_start_ist?: string;
    window_end_ist?: string;
    normal_window_start_ist?: string;
    normal_window_end_ist?: string;
    override_date_ist?: string;
    override_start_ist?: string;
    override_end_ist?: string;
    override_active?: boolean;
    window_label?: string;
    window_active_now?: boolean;
    auto_regenerate: boolean;
    language: string;
    size: string;
    page_id: number;
    next_post_at_ist: string;
    delay_remaining_seconds: number;
    delay_countdown_text: string;
    note: string;
    started_at_ist: string;
  };
  prefetch?: {
    status: string;
    saved: number;
    skipped_duplicate: number;
    current_deity: string;
    current_source: string;
    progress_percent: number;
  };
}
