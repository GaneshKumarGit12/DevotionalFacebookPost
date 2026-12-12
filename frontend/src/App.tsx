import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Sparkles, X } from "lucide-react";

import { api, isStaticStudioMode } from "./api/client";
import { useStudio } from "./store/useStudio";
import { Header } from "./components/Header";
import { CreatePage } from "./pages/Create";
import { HistoryPage } from "./pages/History";
import { SchedulePage } from "./pages/Schedule";
import { SettingsPage } from "./pages/Settings";

export function App() {
  const activeTab = useStudio((s) => s.activeTab);
  const toasts = useStudio((s) => s.toasts);
  const dismissToast = useStudio((s) => s.dismissToast);

  const { data: pages = [] } = useQuery({
    queryKey: ["fb-pages"],
    queryFn: api.getFbPages,
  });

  const staticMode = isStaticStudioMode();

  return (
    <div className="min-h-screen bg-[#F3F8FD] flex flex-col">
      <Header pages={pages} />

      {staticMode && (
        <div className="bg-gradient-to-r from-[#EAF5FF] via-[#F2F9FF] to-[#EAF5FF] border-b border-[#CFE6FA]">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-2 flex flex-wrap items-center justify-between gap-2 text-xs text-[#1B4978]">
            <div className="flex items-center gap-2">
              <Sparkles className="w-3.5 h-3.5 text-[#0B6BCB] shrink-0" />
              <span>
                <strong>Web Studio Preview</strong> — Create devotional cards, 13-language captions &amp;
                hashtags right here. Run locally via <code className="px-1.5 py-0.5 rounded bg-white/80 font-mono text-[11px]">START_DEVOTIONAL_STUDIO.bat</code> for automated Facebook Page posting.
              </span>
            </div>
            <a
              href="https://github.com/GaneshKumarGit12/DevotionalFacebookPost"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 font-semibold text-[#0B6BCB] hover:underline shrink-0"
            >
              View GitHub Repo
              <ExternalLink className="w-3 h-3" />
            </a>
          </div>
        </div>
      )}

      <main className="flex-1">
        {activeTab === "create" && <CreatePage pages={pages} />}
        {activeTab === "history" && <HistoryPage />}
        {activeTab === "schedule" && <SchedulePage pages={pages} />}
        {activeTab === "settings" && <SettingsPage pages={pages} />}
      </main>

      {/* Toast Stack */}
      <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm w-full pointer-events-none px-4 sm:px-0">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-center justify-between gap-3 px-4 py-3 rounded-xl shadow-lg border text-xs font-semibold ${
              t.kind === "error"
                ? "bg-white border-rose-200 text-rose-700"
                : t.kind === "success"
                ? "bg-white border-sky-200 text-[#0A4A8A]"
                : "bg-white border-[#D6E8F9] text-[#284361]"
            }`}
          >
            <span>{t.message}</span>
            <button
              type="button"
              onClick={() => dismissToast(t.id)}
              className="text-slate-400 hover:text-slate-600 cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

export default App;
