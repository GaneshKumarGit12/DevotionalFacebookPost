import { useState } from "react";
import { Search } from "lucide-react";
import type { Deity, Occasion } from "../types";
import { useStudio } from "../store/useStudio";

interface DeityGridProps {
  deities: Deity[];
  occasions: Occasion[];
  loading: boolean;
}

const PRIMARY_GROUPS = ["All", "Vishnu", "Shiva", "Devi", "Navagraha"];
const EXTRA_GROUPS = ["Hanuman", "Ganesha", "Saints", "Vedic"];

export function DeityGrid({ deities, occasions, loading }: DeityGridProps) {
  const selectedDeityId = useStudio((s) => s.selectedDeityId);
  const searchQuery = useStudio((s) => s.searchQuery);
  const activeGroup = useStudio((s) => s.activeGroup);
  const selectDeity = useStudio((s) => s.selectDeity);
  const setSearchQuery = useStudio((s) => s.setSearchQuery);
  const setActiveGroup = useStudio((s) => s.setActiveGroup);

  const [showMoreGroups, setShowMoreGroups] = useState(false);

  const visibleGroups = showMoreGroups
    ? [...PRIMARY_GROUPS, ...EXTRA_GROUPS]
    : PRIMARY_GROUPS;

  return (
    <div className="space-y-4">
      {/* Search Input */}
      <div>
        <label htmlFor="deity-search" className="block text-xs font-medium text-[#5C728D] mb-1.5">
          Search
        </label>
        <div className="relative">
          <input
            id="deity-search"
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search Krishna, Hanuman, Lakshmi..."
            className="studio-input w-full px-3.5 py-2.5 pr-9 text-sm placeholder:text-[#8BA0B8]"
          />
          <Search className="w-4 h-4 text-[#8BA0B8] absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none" />
        </div>
      </div>

      {/* Category Filter Pills */}
      <div className="flex flex-wrap items-center gap-2">
        {visibleGroups.map((group) => {
          const active = activeGroup === group;
          return (
            <button
              key={group}
              type="button"
              onClick={() => setActiveGroup(group)}
              className={`px-3.5 py-1.5 rounded-full text-xs font-semibold transition-all cursor-pointer ${
                active
                  ? "bg-[#0B6BCB] text-white shadow-[0_3px_10px_rgba(11,107,203,0.25)]"
                  : "bg-white text-[#486280] border border-[#D8E7F5] hover:border-sky-300 hover:text-[#0B6BCB] hover:bg-[#F5FAFF]"
              }`}
            >
              {group}
            </button>
          );
        })}
        <button
          type="button"
          onClick={() => setShowMoreGroups((v) => !v)}
          className="px-2.5 py-1.5 rounded-full text-xs font-medium text-[#0B6BCB] hover:bg-[#EBF5FF] transition-colors cursor-pointer"
        >
          {showMoreGroups ? "Less" : "+ More"}
        </button>
      </div>

      {/* Deity 4-Column Grid */}
      {loading ? (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {Array.from({ length: 8 }).map((_, idx) => (
            <div
              key={idx}
              className="h-[96px] rounded-xl border border-[#E5F0FA] bg-[#F7FBFF] animate-pulse"
            />
          ))}
        </div>
      ) : deities.length === 0 ? (
        <div className="py-10 text-center rounded-xl border border-dashed border-[#CBE0F5] bg-[#F7FBFF] text-sm text-[#5C728D]">
          No deities match &ldquo;{searchQuery}&rdquo;. Try another name or select All.
        </div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 max-h-[196px] overflow-y-auto pr-1 sky-scroll">
          {deities.map((deity) => {
            const isSelected = deity.id === selectedDeityId;
            const initial = (deity.short_name || deity.name).trim().charAt(0).toUpperCase();
            return (
              <button
                key={deity.id}
                type="button"
                onClick={() => selectDeity(deity, occasions)}
                title={`${deity.name} • ${deity.category}`}
                className={`group flex flex-col items-center justify-center gap-1.5 py-2.5 px-2 rounded-xl transition-all cursor-pointer ${
                  isSelected
                    ? "bg-[#EAF5FF] border-2 border-[#0B6BCB] shadow-[0_4px_14px_rgba(11,107,203,0.14)]"
                    : "bg-white border border-[#E2EDF8] hover:border-sky-300 hover:bg-[#F7FBFF]"
                }`}
              >
                <div
                  className={`w-10 h-10 rounded-full flex items-center justify-center text-sm font-bold transition-colors ${
                    isSelected
                      ? "bg-[#0B6BCB] text-white shadow-sm"
                      : "bg-[#E6F3FE] text-[#0B6BCB] group-hover:bg-[#D5ECFD]"
                  }`}
                >
                  {initial}
                </div>
                <span
                  className={`text-xs text-center leading-tight line-clamp-1 ${
                    isSelected ? "font-bold text-[#0A3466]" : "font-medium text-[#2A4462]"
                  }`}
                >
                  {deity.short_name}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
