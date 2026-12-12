import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ExternalLink, Plus, ShieldCheck, Trash2 } from "lucide-react";

import { api } from "../api/client";
import { useStudio } from "../store/useStudio";
import type { FbPage } from "../types";

interface SettingsPageProps {
  pages: FbPage[];
}

export function SettingsPage({ pages }: SettingsPageProps) {
  const queryClient = useQueryClient();
  const pushToast = useStudio((s) => s.pushToast);

  const isCloudHost =
    typeof window !== "undefined" &&
    !["localhost", "127.0.0.1"].includes(window.location.hostname.toLowerCase());
  const [pageName, setPageName] = useState("");
  const [pageUrl, setPageUrl] = useState("");
  const [method, setMethod] = useState<"browser" | "graph_api">(
    isCloudHost ? "graph_api" : "browser"
  );
  const [sessionDir, setSessionDir] = useState("");
  const [graphPageId, setGraphPageId] = useState("");
  const [accessToken, setAccessToken] = useState("");
  const [isDefault, setIsDefault] = useState(true);

  const { data: health, isLoading: healthLoading } = useQuery({
    queryKey: ["providers-health"],
    queryFn: api.getProvidersHealth,
  });

  const addPageMutation = useMutation({
    mutationFn: () =>
      api.createFbPage({
        page_name: pageName,
        page_url: pageUrl,
        page_id: graphPageId,
        method,
        session_dir: method === "browser" ? sessionDir : "",
        access_token: method === "graph_api" ? accessToken : "",
        is_default: isDefault,
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["fb-pages"] });
      setPageName("");
      setPageUrl("");
      setGraphPageId("");
      setAccessToken("");
      pushToast("success", `Connected Facebook Page: ${created.page_name}`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const deletePageMutation = useMutation({
    mutationFn: (id: number) => api.deleteFbPage(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["fb-pages"] });
      pushToast("info", "Removed Facebook Page");
    },
  });

  const openEdgeMutation = useMutation({
    mutationFn: (page?: FbPage) =>
      api.openEdgeSession(page?.session_dir || sessionDir, page?.page_url || undefined),
    onSuccess: (res) => pushToast("info", res.message),
    onError: (err: Error) => pushToast("error", err.message),
  });

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 sm:py-8 space-y-6">
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Connected Facebook Pages */}
        <section className="lg:col-span-7 studio-card p-5 sm:p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-wider text-[#5A87B8]">
                Facebook Integration
              </p>
              <h1 className="text-xl font-bold text-[#0F2442] mt-0.5">Connected Facebook Pages</h1>
              <p className="text-xs text-[#5C728D] mt-1">
                Uses a persistent local Microsoft Edge session profile (configured via `.env`) or Meta Graph API tokens.
              </p>
            </div>
            <button
              type="button"
              onClick={() => openEdgeMutation.mutate(pages[0])}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#8EBCE9] bg-[#F2F9FF] hover:bg-[#E2F1FE] text-xs font-semibold text-[#0B6BCB] cursor-pointer"
            >
              <ExternalLink className="w-3.5 h-3.5" />
              Open Facebook in Edge
            </button>
          </div>

          <div className="space-y-3">
            {pages.map((p) => (
              <div
                key={p.id}
                className="p-4 rounded-xl border border-[#DFEEF9] bg-[#F9FCFF] flex flex-col sm:flex-row sm:items-center justify-between gap-3"
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-sm font-bold text-[#0F2442]">{p.page_name}</span>
                    <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-[#E8F4FD] text-[#0B6BCB]">
                      {p.method === "browser" ? "Edge Automation" : "Graph API"}
                    </span>
                    {p.session_ready ? (
                      <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700">
                        <CheckCircle2 className="w-3.5 h-3.5" /> Ready
                      </span>
                    ) : (
                      <span className="text-[11px] font-semibold text-amber-600">
                        Login needed
                      </span>
                    )}
                  </div>
                  {p.page_url && (
                    <p className="text-xs text-[#5C728D] truncate">{p.page_url}</p>
                  )}
                  {p.method === "browser" && p.session_dir && (
                    <p className="text-[11px] text-[#7A92AD] truncate">Profile: {p.session_dir}</p>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => deletePageMutation.mutate(p.id)}
                  className="self-end sm:self-center p-2 rounded-lg text-[#5C728D] hover:text-rose-600 hover:bg-rose-50 cursor-pointer"
                  title="Remove page"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>

          {/* Add New Page Form */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!pageName.trim()) return;
              addPageMutation.mutate();
            }}
            className="pt-5 border-t border-[#E6F0FA] space-y-4"
          >
            <h2 className="text-sm font-bold text-[#0F2442]">Add Facebook Page</h2>

            <div className="inline-flex rounded-xl border border-[#D4E6F7] bg-[#F5FAFF] p-1">
              <button
                type="button"
                onClick={() => setMethod("browser")}
                className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold cursor-pointer ${
                  method === "browser" ? "bg-[#0B6BCB] text-white" : "text-[#4D6480]"
                }`}
              >
                Edge Browser Automation (Persistent Profile)
              </button>
              <button
                type="button"
                onClick={() => setMethod("graph_api")}
                className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold cursor-pointer ${
                  method === "graph_api" ? "bg-[#0B6BCB] text-white" : "text-[#4D6480]"
                }`}
              >
                Meta Graph API Token
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div>
                <label className="block text-xs font-medium text-[#5C728D] mb-1">Page Name</label>
                <input
                  type="text"
                  required
                  value={pageName}
                  onChange={(e) => setPageName(e.target.value)}
                  placeholder="e.g., Sri Venkateswara Bhakti"
                  className="studio-input w-full px-3 py-2 text-sm"
                />
              </div>

              {method === "browser" ? (
                <div>
                  <label className="block text-xs font-medium text-[#5C728D] mb-1">
                    Facebook Page URL
                  </label>
                  <input
                    type="url"
                    required
                    value={pageUrl}
                    onChange={(e) => setPageUrl(e.target.value)}
                    placeholder="https://www.facebook.com/profile.php?id=..."
                    className="studio-input w-full px-3 py-2 text-sm"
                  />
                </div>
              ) : (
                <div>
                  <label className="block text-xs font-medium text-[#5C728D] mb-1">
                    Facebook Page ID
                  </label>
                  <input
                    type="text"
                    required
                    value={graphPageId}
                    onChange={(e) => setGraphPageId(e.target.value)}
                    placeholder="Numeric Page ID"
                    className="studio-input w-full px-3 py-2 text-sm"
                  />
                </div>
              )}
            </div>

            {method === "browser" ? (
              <div>
                <label className="block text-xs font-medium text-[#5C728D] mb-1">
                  Edge Persistent Session Directory
                </label>
                <input
                  type="text"
                  value={sessionDir}
                  onChange={(e) => setSessionDir(e.target.value)}
                  placeholder="Leave blank to use FB_BROWSER_SESSION_DIR from .env"
                  className="studio-input w-full px-3 py-2 text-xs font-mono"
                />
              </div>
            ) : (
              <div>
                <label className="block text-xs font-medium text-[#5C728D] mb-1">
                  Long-Lived Page Access Token (Fernet Encrypted at Rest)
                </label>
                <input
                  type="password"
                  required
                  value={accessToken}
                  onChange={(e) => setAccessToken(e.target.value)}
                  placeholder="EAAG..."
                  className="studio-input w-full px-3 py-2 text-sm"
                />
              </div>
            )}

            <div className="flex items-center justify-between pt-1">
              <label className="inline-flex items-center gap-2 text-xs text-[#486280] cursor-pointer">
                <input
                  type="checkbox"
                  checked={isDefault}
                  onChange={(e) => setIsDefault(e.target.checked)}
                  className="rounded border-sky-300 text-[#0B6BCB]"
                />
                Set as default Page
              </label>

              <button
                type="submit"
                disabled={addPageMutation.isPending}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#0B6BCB] hover:bg-[#0859AC] text-white text-xs font-semibold cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                Save Page
              </button>
            </div>
          </form>
        </section>

        {/* Image Providers & Respectful Rules */}
        <section className="lg:col-span-5 space-y-6">
          <div className="studio-card p-5 sm:p-6 space-y-4">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-wider text-[#5A87B8]">
                Provider Fallback Chain
              </p>
              <h2 className="text-lg font-bold text-[#0F2442] mt-0.5">Free Image Generators</h2>
            </div>

            <div className="space-y-2.5">
              {healthLoading ? (
                Array.from({ length: 4 }).map((_, i) => (
                  <div
                    key={i}
                    className="h-14 rounded-xl border border-[#E3EFFA] bg-[#F5FAFF] animate-pulse"
                  />
                ))
              ) : (
                (health?.providers || []).map((p, idx) => (
                  <div
                    key={p.name}
                    className="p-3 rounded-xl border border-[#E3EFFA] bg-[#F9FCFF] flex items-center justify-between gap-3"
                  >
                    <div>
                      <p className="text-xs font-bold text-[#0F2442] capitalize">
                        {idx + 1}. {p.name.replace(/_/g, " ")}
                      </p>
                      <p className="text-[11px] text-[#5C728D]">{p.detail}</p>
                    </div>
                    <span
                      className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${
                        p.available
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-slate-100 text-slate-500"
                      }`}
                    >
                      {p.available ? "Ready" : "Optional"}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="studio-card p-5 sm:p-6 space-y-2.5 bg-gradient-to-br from-white to-[#F2F8FE]">
            <div className="flex items-center gap-2 text-[#0B6BCB]">
              <ShieldCheck className="w-5 h-5" />
              <h3 className="text-sm font-bold text-[#0F2442]">Respectful Devotional Guardrails</h3>
            </div>
            <ul className="text-xs text-[#4D6480] space-y-1.5 list-disc pl-4 leading-relaxed">
              <li>Hard-coded safety filter blocks mocking, political, or disrespectful prompts.</li>
              <li>Negative prompts enforce traditional iconography and dignified composition.</li>
              <li>Facebook Page tokens are encrypted with Fernet at rest and never exposed to the UI.</li>
            </ul>
          </div>
        </section>
      </div>
    </div>
  );
}
