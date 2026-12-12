import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Edit3, Package, Trash2 } from "lucide-react";

import { api, isStaticStudioMode, resolveApiUrl } from "../api/client";
import { useStudio } from "../store/useStudio";

const STATUS_BADGE: Record<string, string> = {
  draft: "bg-[#EBF5FF] text-[#0B6BCB] border-[#CFE6FC]",
  scheduled: "bg-amber-50 text-amber-700 border-amber-200",
  posted: "bg-emerald-50 text-emerald-700 border-emerald-200",
  failed: "bg-rose-50 text-rose-700 border-rose-200",
};

export function HistoryPage() {
  const queryClient = useQueryClient();
  const loadGenerationIntoStudio = useStudio((s) => s.loadGenerationIntoStudio);
  const pushToast = useStudio((s) => s.pushToast);

  const [statusFilter, setStatusFilter] = useState("all");
  const [deityFilter, setDeityFilter] = useState("all");

  const { data: deities = [] } = useQuery({
    queryKey: ["deities-all"],
    queryFn: () => api.getDeities(),
  });

  const { data: items = [], isLoading } = useQuery({
    queryKey: ["generations", deityFilter, statusFilter],
    queryFn: () => api.getGenerations({ deity_id: deityFilter, status: statusFilter }),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => api.deleteGeneration(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["generations"] });
      pushToast("info", "Deleted post from history");
    },
  });

  const copyCaption = async (caption: string, hashtags: string[]) => {
    try {
      await navigator.clipboard.writeText(`${caption}\n\n${hashtags.join(" ")}`.trim());
      pushToast("success", "Copied caption & hashtags");
    } catch {
      pushToast("error", "Could not access clipboard");
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 sm:py-8 space-y-6">
      <div className="studio-card p-5 sm:p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-wider text-[#5A87B8]">Archive</p>
          <h1 className="text-xl font-bold text-[#0F2442] mt-0.5">Post History</h1>
          <p className="text-xs text-[#5C728D] mt-1">
            All generated devotional artworks, captions, scheduled drafts, and posted records in SQLite.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            value={deityFilter}
            onChange={(e) => setDeityFilter(e.target.value)}
            className="studio-select px-3 py-2 text-xs font-medium"
          >
            <option value="all">All Deities</option>
            {deities.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="studio-select px-3 py-2 text-xs font-medium"
          >
            <option value="all">All Statuses</option>
            <option value="draft">Draft</option>
            <option value="scheduled">Scheduled</option>
            <option value="posted">Posted</option>
            <option value="failed">Failed</option>
          </select>
        </div>
      </div>

      {isLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="studio-card h-72 animate-pulse bg-white" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="studio-card p-12 text-center space-y-2">
          <p className="text-base font-semibold text-[#0F2442]">No devotional posts yet</p>
          <p className="text-sm text-[#5C728D]">
            Head to the Create tab and click &ldquo;Generate Image &amp; Caption&rdquo; to build your first post.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          {items.map((gen) => (
            <article key={gen.id} className="studio-card overflow-hidden flex flex-col">
              <div className="relative aspect-square bg-[#EAF5FF] overflow-hidden">
                {gen.image_url ? (
                  <img
                    src={gen.image_url}
                    alt={gen.deity_name}
                    className="w-full h-full object-cover"
                  />
                ) : (
                  <div className="w-full h-full flex items-center justify-center text-3xl text-[#0B6BCB] font-mantra">
                    ॐ
                  </div>
                )}
                <span
                  className={`absolute top-3 right-3 px-2.5 py-1 rounded-full text-[11px] font-semibold border capitalize ${
                    STATUS_BADGE[gen.status] || STATUS_BADGE.draft
                  }`}
                >
                  {gen.status}
                </span>
              </div>

              <div className="p-4 flex-1 flex flex-col gap-3">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-[#0F2442] truncate">{gen.deity_name}</h3>
                  <span className="text-[11px] text-[#5C728D] shrink-0">
                    {new Date(gen.created_at).toLocaleDateString()}
                  </span>
                </div>

                <p className="text-xs text-[#486280] line-clamp-3 font-mantra leading-relaxed">
                  {gen.caption}
                </p>

                <div className="flex flex-wrap gap-1.5 mt-auto">
                  {gen.hashtags.slice(0, 4).map((t) => (
                    <span
                      key={t}
                      className="px-2 py-0.5 rounded-full bg-[#EDF6FF] text-[#0B6BCB] text-[11px] font-medium"
                    >
                      {t}
                    </span>
                  ))}
                </div>

                <div className="pt-3 border-t border-[#ECF3FA] flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => loadGenerationIntoStudio(gen)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#EAF5FF] hover:bg-[#D8ECFD] text-[#0B6BCB] text-xs font-semibold cursor-pointer"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                    Open
                  </button>

                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => copyCaption(gen.caption, gen.hashtags)}
                      title="Copy caption"
                      className="p-1.5 rounded-lg text-[#5C728D] hover:text-[#0B6BCB] hover:bg-[#F1F8FE] cursor-pointer"
                    >
                      <Copy className="w-4 h-4" />
                    </button>
                    {!isStaticStudioMode() && (
                      <a
                        href={resolveApiUrl(`/api/generations/${gen.id}/export`)}
                        download
                        title="Download ZIP"
                        className="p-1.5 rounded-lg text-[#5C728D] hover:text-[#0B6BCB] hover:bg-[#F1F8FE]"
                      >
                        <Package className="w-4 h-4" />
                      </a>
                    )}
                    <button
                      type="button"
                      onClick={() => deleteMutation.mutate(gen.id)}
                      title="Delete"
                      className="p-1.5 rounded-lg text-[#5C728D] hover:text-rose-600 hover:bg-rose-50 cursor-pointer"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
