import { Dices, Package } from "lucide-react";
import { isStaticStudioMode, resolveApiUrl } from "../api/client";

interface ImagePreviewProps {
  imageUrl: string;
  deityName: string;
  provider: string;
  seed: number | null;
  generationId: number | null;
  isLoading: boolean;
  onNewSeed: () => void;
}

export function ImagePreview({
  imageUrl,
  deityName,
  provider,
  seed,
  generationId,
  isLoading,
  onNewSeed,
}: ImagePreviewProps) {
  return (
    <div className="relative group rounded-2xl overflow-hidden aspect-square w-full border border-[#D8E9FA] bg-gradient-to-b from-[#78C7F8] via-[#B4E0FC] to-[#F3F9FF] flex items-center justify-center">
      {isLoading ? (
        <div className="flex flex-col items-center justify-center gap-3 p-6 text-center">
          <div className="relative w-20 h-20 flex items-center justify-center">
            <span className="absolute inset-0 rounded-full bg-white/55 animate-ping" />
            <div className="relative w-16 h-16 rounded-full bg-white shadow-md flex items-center justify-center border-2 border-[#0B6BCB]/30">
              <span className="text-3xl font-mantra text-[#0B6BCB] animate-pulse">ॐ</span>
            </div>
          </div>
          <div>
            <p className="text-sm font-semibold text-[#0F2442]">Crafting Devotional Art</p>
            <p className="text-xs text-[#3C5F84] mt-0.5">Invoking sacred imagery &amp; radiance...</p>
          </div>
        </div>
      ) : imageUrl ? (
        <>
          <img
            src={imageUrl}
            alt={`Devotional artwork of ${deityName}`}
            className="w-full h-full object-cover"
          />
          {/* Subtle top-left provider badge + hover quick tools */}
          <div className="absolute top-2.5 left-2.5 px-2.5 py-1 rounded-full bg-white/90 backdrop-blur text-[11px] font-semibold text-[#0B6BCB] shadow-sm">
            {provider || "studio"}
          </div>
          <div className="absolute inset-x-2.5 bottom-2.5 flex items-center justify-between gap-2 opacity-0 group-hover:opacity-100 transition-opacity">
            <button
              type="button"
              onClick={onNewSeed}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-white/95 hover:bg-white text-xs font-semibold text-[#0F2442] shadow-md cursor-pointer"
              title={seed ? `Current seed: ${seed}` : "Try a new seed"}
            >
              <Dices className="w-3.5 h-3.5 text-[#0B6BCB]" />
              New Seed
            </button>
            {generationId && !isStaticStudioMode() && (
              <a
                href={resolveApiUrl(`/api/generations/${generationId}/export`)}
                download
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-white/95 hover:bg-white text-xs font-semibold text-[#0F2442] shadow-md"
              >
                <Package className="w-3.5 h-3.5 text-[#0B6BCB]" />
                ZIP
              </a>
            )}
          </div>
        </>
      ) : (
        /* Serene white + sky-blue placeholder mirroring the attached design */
        <div className="flex flex-col items-center justify-center select-none">
          <div className="w-24 h-24 rounded-full bg-white/90 shadow-[0_12px_28px_rgba(11,107,203,0.16)] flex items-center justify-center">
            <div className="w-12 h-12 rounded-full bg-[#EAF5FF] flex items-center justify-center">
              <div className="w-5 h-5 rounded-full bg-[#0B6BCB]" />
            </div>
          </div>
          <div className="w-28 h-6 rounded-full bg-white/85 -mt-1.5 shadow-sm" />
          <span className="mt-4 text-xs font-medium text-[#3B6A9C]/90">
            Click Generate to create artwork
          </span>
        </div>
      )}
    </div>
  );
}
