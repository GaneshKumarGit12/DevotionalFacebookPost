import { useState } from "react";
import { CalendarClock, X } from "lucide-react";

interface ScheduleModalProps {
  open: boolean;
  onClose: () => void;
  onConfirm: (isoDatetime: string) => void;
  isSubmitting: boolean;
}

function defaultNextSchedulerWindow(): string {
  const d = new Date();
  // Default to 10:00 PM today (or tomorrow if already past 10:00 PM)
  const target = new Date(d);
  target.setHours(22, 0, 0, 0);
  if (d >= target) {
    target.setDate(target.getDate() + 1);
  }
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${target.getFullYear()}-${pad(target.getMonth() + 1)}-${pad(target.getDate())}T${pad(target.getHours())}:${pad(target.getMinutes())}`;
}

export function ScheduleModal({ open, onClose, onConfirm, isSubmitting }: ScheduleModalProps) {
  const [dateTime, setDateTime] = useState(defaultNextSchedulerWindow);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#0F2442]/35 backdrop-blur-xs p-4">
      <div className="studio-card w-full max-w-md p-6 space-y-5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-[#EAF5FF] text-[#0B6BCB] flex items-center justify-center">
              <CalendarClock className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-[#0F2442]">Schedule Devotional Post</h3>
              <p className="text-xs text-[#5C728D]">APScheduler will publish automatically at this time</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-[#5C728D] hover:bg-[#F1F8FE] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div>
          <label htmlFor="sched-dt" className="block text-xs font-medium text-[#5C728D] mb-1.5">
            Date &amp; Time (Local)
          </label>
          <input
            id="sched-dt"
            type="datetime-local"
            value={dateTime}
            onChange={(e) => setDateTime(e.target.value)}
            className="studio-input w-full px-3.5 py-2.5 text-sm"
          />
        </div>

        <div className="flex items-center justify-end gap-2.5 pt-2">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-xl border border-[#D5E6F7] text-sm font-medium text-[#4D6480] hover:bg-[#F4F9FE] cursor-pointer"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={isSubmitting || !dateTime}
            onClick={() => onConfirm(new Date(dateTime).toISOString())}
            className="px-5 py-2 rounded-xl bg-[#0B6BCB] hover:bg-[#0859AC] text-white text-sm font-semibold disabled:opacity-50 cursor-pointer"
          >
            {isSubmitting ? "Scheduling..." : "Confirm Schedule"}
          </button>
        </div>
      </div>
    </div>
  );
}
