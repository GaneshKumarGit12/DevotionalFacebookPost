import { useEffect, useRef, useState } from "react";
import { ClipboardPaste, ImagePlus, Sparkles, X, Zap } from "lucide-react";

export interface ReferenceImageState {
  file: File | null;
  previewUrl: string;
  mode: "refine" | "ai_guided";
  saveToLibrary: boolean;
}

interface ReferenceImageFrameProps {
  value: ReferenceImageState;
  deityShortName: string;
  onChange: (next: ReferenceImageState) => void;
  onNotify: (kind: "success" | "error" | "info", msg: string) => void;
}

export function ReferenceImageFrame({
  value,
  deityShortName,
  onChange,
  onNotify,
}: ReferenceImageFrameProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);

  const acceptImageFile = (file: File, sourceLabel: string) => {
    if (!file.type.startsWith("image/")) {
      onNotify("error", "Please paste or drop an image file (JPG, PNG, WebP).");
      return;
    }
    if (value.previewUrl) {
      URL.revokeObjectURL(value.previewUrl);
    }
    const previewUrl = URL.createObjectURL(file);
    onChange({ ...value, file, previewUrl });
    onNotify("success", `Reference image loaded via ${sourceLabel} — ready to refine fast!`);
  };

  // Global Ctrl+V clipboard image paste listener on the studio screen
  useEffect(() => {
    const handlePaste = (e: ClipboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isTextInput =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable);

      const items = e.clipboardData?.items;
      if (!items) return;
      for (const item of Array.from(items)) {
        if (item.type.startsWith("image/")) {
          e.preventDefault();
          const blob = item.getAsFile();
          if (blob) {
            const namedFile = new File(
              [blob],
              blob.name || `pasted_reference_${Date.now()}.png`,
              { type: blob.type || "image/png" }
            );
            acceptImageFile(namedFile, "Ctrl+V paste");
          }
          return;
        }
      }
      // Don't intercept normal text paste inside inputs
      if (isTextInput) return;
    };

    window.addEventListener("paste", handlePaste);
    return () => window.removeEventListener("paste", handlePaste);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  const handleClipboardButton = async () => {
    if (!navigator.clipboard || typeof navigator.clipboard.read !== "function") {
      onNotify("info", "Press Ctrl+V anywhere to paste your copied image into the frame.");
      return;
    }
    try {
      const clipItems = await navigator.clipboard.read();
      for (const item of clipItems) {
        const imgType = item.types.find((t) => t.startsWith("image/"));
        if (imgType) {
          const blob = await item.getType(imgType);
          const ext = imgType.split("/")[1] || "png";
          const file = new File([blob], `clipboard_ref_${Date.now()}.${ext}`, { type: imgType });
          acceptImageFile(file, "clipboard");
          return;
        }
      }
      onNotify("info", "No image found in clipboard. Copy an image first, then press Ctrl+V.");
    } catch {
      onNotify("info", "Click this frame and press Ctrl+V to paste your copied image.");
    }
  };

  const handleClear = () => {
    if (value.previewUrl) {
      URL.revokeObjectURL(value.previewUrl);
    }
    onChange({ ...value, file: null, previewUrl: "" });
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-[#5C728D] flex items-center gap-1.5">
          <ImagePlus className="w-3.5 h-3.5 text-[#0B6BCB]" />
          Reference Image Frame
          <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-[#E8F4FD] text-[#0B6BCB]">
            Ctrl+V Paste
          </span>
        </span>

        {value.file ? (
          <button
            type="button"
            onClick={handleClear}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-rose-600 hover:text-rose-700 cursor-pointer"
          >
            <X className="w-3 h-3" />
            Remove
          </button>
        ) : (
          <button
            type="button"
            onClick={handleClipboardButton}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#0B6BCB] hover:text-[#0859AC] cursor-pointer"
          >
            <ClipboardPaste className="w-3 h-3" />
            Paste
          </button>
        )}
      </div>

      <input
        ref={fileInputRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) acceptImageFile(f, "file picker");
          e.target.value = "";
        }}
      />

      {value.file && value.previewUrl ? (
        <div className="rounded-xl border-2 border-[#0B6BCB]/40 bg-[#F4FAFF] p-2.5 flex items-center gap-3">
          <img
            src={value.previewUrl}
            alt="Pasted devotional reference"
            className="w-16 h-16 rounded-lg object-cover border border-[#CBE2F8] shadow-xs shrink-0"
          />
          <div className="flex-1 min-w-0 space-y-1.5">
            <div className="inline-flex rounded-lg border border-[#D4E6F7] bg-white p-0.5">
              <button
                type="button"
                onClick={() => onChange({ ...value, mode: "refine" })}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-semibold cursor-pointer ${
                  value.mode === "refine"
                    ? "bg-[#0B6BCB] text-white"
                    : "text-[#4D6480] hover:text-[#0B6BCB]"
                }`}
              >
                <Zap className="w-3 h-3" />
                Fast Refine
              </button>
              <button
                type="button"
                onClick={() => onChange({ ...value, mode: "ai_guided" })}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-semibold cursor-pointer ${
                  value.mode === "ai_guided"
                    ? "bg-[#0B6BCB] text-white"
                    : "text-[#4D6480] hover:text-[#0B6BCB]"
                }`}
              >
                <Sparkles className="w-3 h-3" />
                AI Guided
              </button>
            </div>

            <label className="flex items-center gap-1.5 text-[11px] text-[#3B526E] cursor-pointer">
              <input
                type="checkbox"
                checked={value.saveToLibrary}
                onChange={(e) => onChange({ ...value, saveToLibrary: e.target.checked })}
                className="rounded border-sky-300 text-[#0B6BCB]"
              />
              <span className="truncate">Save as {deityShortName} library art</span>
            </label>
          </div>
        </div>
      ) : (
        <div
          role="button"
          tabIndex={0}
          onClick={() => fileInputRef.current?.click()}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              fileInputRef.current?.click();
            }
          }}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            const f = e.dataTransfer.files?.[0];
            if (f) acceptImageFile(f, "drag & drop");
          }}
          className={`rounded-xl border-2 border-dashed px-3.5 py-2.5 text-center transition-all cursor-pointer flex items-center justify-center gap-2.5 ${
            dragging
              ? "border-[#0B6BCB] bg-[#E8F4FD]"
              : "border-[#BDDDF8] bg-[#F7FBFF] hover:border-[#0B6BCB]/70 hover:bg-[#EEF7FF]"
          }`}
        >
          <div className="w-8 h-8 rounded-lg bg-[#E5F2FD] text-[#0B6BCB] flex items-center justify-center shrink-0">
            <ClipboardPaste className="w-4 h-4" />
          </div>
          <div className="text-left">
            <p className="text-xs font-semibold text-[#163052]">
              Paste copied image (<kbd className="px-1 py-0.5 rounded bg-white border border-[#CFE4F8] text-[10px]">Ctrl+V</kbd>) or drop here
            </p>
            <p className="text-[11px] text-[#5C728D]">
              Uses your reference to refine &amp; speed up generation
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
