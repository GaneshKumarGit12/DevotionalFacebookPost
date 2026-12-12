import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";

import { api } from "./api/client";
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

  return (
    <div className="min-h-screen bg-[#F3F8FD] flex flex-col">
      <Header pages={pages} />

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
