import type { FbPage, TabKey } from "../types";
import { isStaticStudioMode } from "../api/client";
import { useStudio } from "../store/useStudio";

interface HeaderProps {
  pages: FbPage[];
}

const NAV_ITEMS: { key: TabKey; label: string }[] = [
  { key: "create", label: "Create" },
  { key: "history", label: "History" },
  { key: "schedule", label: "Schedule" },
  { key: "settings", label: "Settings" },
];

export function Header({ pages }: HeaderProps) {
  const activeTab = useStudio((s) => s.activeTab);
  const setActiveTab = useStudio((s) => s.setActiveTab);

  const connectedPage = pages.find((p) => p.session_ready) || pages[0];
  const isConnected = Boolean(connectedPage?.session_ready);
  const staticMode = isStaticStudioMode();

  return (
    <header className="sticky top-0 z-30 bg-white/95 backdrop-blur border-b border-[#E3EFFA]">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
        {/* Brand */}
        <button
          type="button"
          onClick={() => setActiveTab("create")}
          className="flex items-center gap-3 text-left group cursor-pointer"
        >
          <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-[#0EA5E9] via-[#0B6BCB] to-[#1D4ED8] flex items-center justify-center shadow-[0_4px_12px_rgba(11,107,203,0.28)] group-hover:scale-[1.03] transition-transform">
            <span className="text-white text-lg font-bold leading-none font-mantra">ॐ</span>
          </div>
          <span className="text-[17px] font-bold tracking-tight text-[#0F2442]">
            Devotional Post Studio
          </span>
        </button>

        {/* Center Navigation */}
        <nav className="flex items-center gap-1 sm:gap-6 h-full" aria-label="Main navigation">
          {NAV_ITEMS.map((item) => {
            const active = activeTab === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => setActiveTab(item.key)}
                className={`relative h-full px-2.5 sm:px-3 flex items-center text-sm font-medium transition-colors cursor-pointer ${
                  active
                    ? "text-[#0B6BCB] font-semibold"
                    : "text-[#4D6480] hover:text-[#0B6BCB]"
                }`}
              >
                {item.label}
                {active && (
                  <span className="absolute bottom-0 left-1 right-1 h-[3px] rounded-t-full bg-[#0B6BCB]" />
                )}
              </button>
            );
          })}
        </nav>

        {/* Right Facebook Status */}
        <button
          type="button"
          onClick={() => setActiveTab("settings")}
          title={
            connectedPage
              ? `${connectedPage.page_name} (${connectedPage.method === "browser" ? "Edge Session" : "Graph API"})`
              : "Configure Facebook Page in Settings"
          }
          className="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-full hover:bg-[#F1F8FE] transition-colors text-sm text-[#4D6480] cursor-pointer"
        >
          <span
            className={`w-2.5 h-2.5 rounded-full ${
              isConnected
                ? "bg-[#22C55E] shadow-[0_0_0_3px_rgba(34,197,94,0.18)]"
                : staticMode
                ? "bg-[#0EA5E9] shadow-[0_0_0_3px_rgba(14,165,233,0.18)]"
                : "bg-amber-400 shadow-[0_0_0_3px_rgba(251,191,36,0.20)]"
            }`}
          />
          <span className="font-medium text-[#3B526E]">
            {isConnected
              ? "Facebook Page connected"
              : staticMode
              ? "Web Preview Mode"
              : "Connect Facebook Page"}
          </span>
        </button>
      </div>
    </header>
  );
}
