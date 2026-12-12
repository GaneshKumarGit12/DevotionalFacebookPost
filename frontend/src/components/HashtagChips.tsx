import { useState } from "react";
import { Plus, RefreshCw, X } from "lucide-react";

interface HashtagChipsProps {
  hashtags: string[];
  onAdd: (tag: string) => void;
  onRemove: (tag: string) => void;
  onRefresh: () => void;
  isRefreshing: boolean;
}

export function HashtagChips({
  hashtags,
  onAdd,
  onRemove,
  onRefresh,
  isRefreshing,
}: HashtagChipsProps) {
  const [adding, setAdding] = useState(false);
  const [draftTag, setDraftTag] = useState("");

  const handleCommit = () => {
    if (draftTag.trim()) {
      onAdd(draftTag);
    }
    setDraftTag("");
    setAdding(false);
  };

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-2">
        {hashtags.map((tag) => (
          <span
            key={tag}
            className="group inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[#E8F4FD] text-[#0B6BCB] text-xs font-semibold border border-[#D4EAFB] hover:bg-[#DCEFFC] transition-colors"
          >
            {tag}
            <button
              type="button"
              onClick={() => onRemove(tag)}
              aria-label={`Remove ${tag}`}
              className="text-[#5A97D5] hover:text-[#0859AC] cursor-pointer"
            >
              <X className="w-3 h-3" />
            </button>
          </span>
        ))}

        {adding ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleCommit();
            }}
            className="inline-flex items-center"
          >
            <input
              type="text"
              autoFocus
              value={draftTag}
              onChange={(e) => setDraftTag(e.target.value)}
              onBlur={handleCommit}
              placeholder="#NewTag"
              className="px-3 py-1 text-xs rounded-full border border-[#0B6BCB] bg-white text-[#0F2442] focus:outline-none w-28"
            />
          </form>
        ) : (
          <button
            type="button"
            onClick={() => setAdding(true)}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full border border-dashed border-[#9BC5EB] text-xs font-semibold text-[#0B6BCB] hover:bg-[#EEF7FF] transition-colors cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            Add
          </button>
        )}

        <button
          type="button"
          onClick={onRefresh}
          disabled={isRefreshing}
          title="Shuffle & refresh hashtags"
          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full text-xs font-medium text-[#5C728D] hover:text-[#0B6BCB] hover:bg-[#F1F8FE] transition-colors cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${isRefreshing ? "animate-spin" : ""}`} />
        </button>
      </div>
    </div>
  );
}
