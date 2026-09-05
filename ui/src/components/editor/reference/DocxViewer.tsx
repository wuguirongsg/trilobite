import { renderAsync } from "docx-preview";
import { Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { fetchStagedArrayBuffer } from "../../../lib/referenceFiles";
import "./docxViewer.css";

interface Props {
  filePath: string;
}

export function DocxViewer({ filePath }: Props) {
  const bodyRef = useRef<HTMLDivElement>(null);
  const styleRef = useRef<HTMLDivElement>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!bodyRef.current || !styleRef.current) return;

    let cancelled = false;

    async function render() {
      const bodyEl = bodyRef.current;
      const styleEl = styleRef.current;
      if (!bodyEl || !styleEl) return;

      setLoading(true);
      setError("");
      bodyEl.innerHTML = "";
      styleEl.innerHTML = "";

      try {
        const buffer = await fetchStagedArrayBuffer(filePath);
        if (cancelled) return;
        await renderAsync(buffer, bodyEl, styleEl, {
          className: "docx-ref",
          inWrapper: false,
          ignoreWidth: true,
          ignoreHeight: true,
          breakPages: true,
          renderHeaders: true,
          renderFooters: true,
        });
      } catch (err) {
        if (!cancelled) {
          console.error("docx viewer render failed:", err);
          setError(err instanceof Error ? err.message : "Word 预览失败");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void render();
    return () => {
      cancelled = true;
    };
  }, [filePath]);

  return (
    <div className="relative min-h-[120px]">
      <div ref={styleRef} className="hidden" aria-hidden />
      {loading && (
        <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 bg-surface/70 text-on-surface-variant/55">
          <Loader2 size={18} className="animate-spin" />
          <span className="text-[12px]">正在渲染 Word 文档</span>
        </div>
      )}
      {error && (
        <p className="text-[12px] text-error">{error}</p>
      )}
      <div
        ref={bodyRef}
        className="docx-ref-host overflow-x-hidden text-[12px] leading-6 text-on-surface"
      />
    </div>
  );
}
