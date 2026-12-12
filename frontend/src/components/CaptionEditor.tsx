import { Copy, RefreshCw } from "lucide-react";

interface CaptionEditorProps {
  caption: string;
  onChange: (value: string) => void;
  onRewrite: () => void;
  onCopy: () => void;
  isRewriting: boolean;
}

export function CaptionEditor({
  caption,
  onChange,
  onRewrite,
  onCopy,
  isRewriting,
}: CaptionEditorProps) {
  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between mb-1.5">
        <label htmlFor="caption-editor" className="text-xs font-medium text-[#5C728D]">
          Caption
        </label>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onRewrite}
            disabled={isRewriting}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#0B6BCB] hover:text-[#0859AC] disabled:opacity-50 cursor-pointer"
            title="Generate a fresh devotional caption"
          >
            <RefreshCw className={`w-3 h-3 ${isRewriting ? "animate-spin" : ""}`} />
            Rewrite
          </button>
          <span className="text-[#D4E4F4]">|</span>
          <button
            type="button"
            onClick={onCopy}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#4D6480] hover:text-[#0B6BCB] cursor-pointer"
            title="Copy caption & hashtags"
          >
            <Copy className="w-3 h-3" />
            Copy
          </button>
        </div>
      </div>

      <textarea
        id="caption-editor"
        value={caption}
        onChange={(e) => onChange(e.target.value)}
        rows={9}
        placeholder="Good Morning! Your devotional caption and mantra appear here..."
        className="w-full flex-1 min-h-[210px] rounded-2xl bg-[#F7FBFF] border border-[#D8E8F8] focus:border-[#0B6BCB] focus:ring-3 focus:ring-sky-400/20 focus:outline-none p-4 text-[13.5px] leading-relaxed text-[#163052] font-mantra resize-none transition-all sky-scroll"
      />
    </div>
  );
}
