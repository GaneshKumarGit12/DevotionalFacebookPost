import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Link2, Sparkles, Unlink, X } from "lucide-react";

import {
  api,
  DEFAULT_CLOUD_SERVER_URL,
  getConfiguredServerUrl,
  isHostedOnGitHubPages,
  isStaticStudioMode,
  setConfiguredServerUrl,
} from "./api/client";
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
  const hostedOnPages = isHostedOnGitHubPages();
  const connectedServer = getConfiguredServerUrl();
  const [serverDraft, setServerDraft] = useState(connectedServer || DEFAULT_CLOUD_SERVER_URL);
  const [showServerForm, setShowServerForm] = useState(false);

  const handleConnectServer = (url: string) => {
    setConfiguredServerUrl(url);
    window.location.reload();
  };

  return (
    <div className="min-h-screen bg-[#F3F8FD] flex flex-col">
      <Header pages={pages} />

      {hostedOnPages && (
        <div className="bg-gradient-to-r from-[#EAF5FF] via-[#F2F9FF] to-[#EAF5FF] border-b border-[#CFE6FA]">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-2 flex flex-wrap items-center justify-between gap-2 text-xs text-[#1B4978]">
            <div className="flex items-center gap-2">
              <Sparkles className="w-3.5 h-3.5 text-[#0B6BCB] shrink-0" />
              {staticMode ? (
                <span>
                  <strong>Web Studio Preview</strong> — Create devotional cards &amp; 13-language captions here, or connect your live automation server URL to run schedules directly.
                </span>
              ) : (
                <span>
                  <strong>Connected to Live Automation Server:</strong>{" "}
                  <code className="px-1.5 py-0.5 rounded bg-white/90 font-mono text-[11px] text-[#0B6BCB]">
                    {connectedServer}
                  </code>
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {showServerForm ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    handleConnectServer(serverDraft);
                  }}
                  className="flex items-center gap-1.5"
                >
                  <input
                    type="url"
                    required
                    value={serverDraft}
                    onChange={(e) => setServerDraft(e.target.value)}
                    placeholder="https://your-server.example.com"
                    className="px-2.5 py-1 rounded-lg border border-[#A9D1F5] bg-white text-xs text-[#0F2442] w-56"
                  />
                  <button
                    type="submit"
                    className="px-2.5 py-1 rounded-lg bg-[#0B6BCB] hover:bg-[#0859AC] text-white font-semibold cursor-pointer"
                  >
                    Connect
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowServerForm(false)}
                    className="px-2 py-1 rounded-lg border border-[#CFE6FA] bg-white text-[#4D6480] cursor-pointer"
                  >
                    Cancel
                  </button>
                </form>
              ) : staticMode ? (
                <button
                  type="button"
                  onClick={() => setShowServerForm(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#0B6BCB] hover:bg-[#0859AC] text-white font-semibold cursor-pointer"
                >
                  <Link2 className="w-3 h-3" />
                  Connect Live Server
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => handleConnectServer("")}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[#A9D1F5] bg-white hover:bg-[#F1F8FE] text-[#0B6BCB] font-semibold cursor-pointer"
                >
                  <Unlink className="w-3 h-3" />
                  Disconnect
                </button>
              )}

              <a
                href="https://github.com/GaneshKumarGit12/DevotionalFacebookPost"
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 font-semibold text-[#0B6BCB] hover:underline shrink-0"
              >
                GitHub Repo
                <ExternalLink className="w-3 h-3" />
              </a>
            </div>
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
