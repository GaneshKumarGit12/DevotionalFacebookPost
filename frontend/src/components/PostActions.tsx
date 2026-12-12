import { CalendarClock, Loader2, Send } from "lucide-react";
import type { FbPage } from "../types";

interface PostActionsProps {
  pages: FbPage[];
  selectedPageId: number | null;
  onSelectPage: (id: number) => void;
  onOpenSchedule: () => void;
  onPostNow: () => void;
  isPosting: boolean;
  canPublish: boolean;
}

export function PostActions({
  pages,
  selectedPageId,
  onSelectPage,
  onOpenSchedule,
  onPostNow,
  isPosting,
  canPublish,
}: PostActionsProps) {
  return (
    <div className="pt-5 border-t border-[#E6F0FA] flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
      {/* Facebook Page Selector */}
      <div className="flex-1">
        <select
          aria-label="Select Facebook Page"
          value={selectedPageId ?? ""}
          onChange={(e) => onSelectPage(Number(e.target.value))}
          className="studio-select w-full px-3.5 py-2.5 text-sm font-medium text-[#163052]"
        >
          {pages.length === 0 ? (
            <option value="">My Devotional Page (Add in Settings)</option>
          ) : (
            pages.map((p) => (
              <option key={p.id} value={p.id}>
                {p.page_name} ({p.method === "browser" ? "Edge Auto" : "Graph API"})
              </option>
            ))
          )}
        </select>
      </div>

      {/* Action Buttons matching attached design */}
      <div className="flex items-center gap-2.5">
        <button
          type="button"
          disabled={!canPublish || isPosting}
          onClick={onOpenSchedule}
          className="flex-1 sm:flex-none inline-flex items-center justify-center gap-1.5 px-5 py-2.5 rounded-xl border border-[#8EBCE9] bg-white hover:bg-[#EFF7FF] text-[#0B6BCB] font-semibold text-sm disabled:opacity-50 disabled:cursor-not-allowed transition-colors cursor-pointer"
        >
          <CalendarClock className="w-4 h-4" />
          Schedule
        </button>

        <button
          type="button"
          disabled={!canPublish || isPosting}
          onClick={onPostNow}
          className="flex-1 sm:flex-none inline-flex items-center justify-center gap-2 px-6 py-2.5 rounded-xl bg-[#0B6BCB] hover:bg-[#0859AC] active:scale-[0.99] text-white font-semibold text-sm shadow-[0_6px_16px_-4px_rgba(11,107,203,0.45)] disabled:opacity-50 disabled:cursor-not-allowed transition-all cursor-pointer"
        >
          {isPosting ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              Posting...
            </>
          ) : (
            <>
              <Send className="w-4 h-4" />
              Post Now
            </>
          )}
        </button>
      </div>
    </div>
  );
}
