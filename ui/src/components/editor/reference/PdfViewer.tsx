import { convertFileSrc } from "@tauri-apps/api/core";
import { useEffect, useMemo, useRef, useState } from "react";

interface Props {
  filePath: string;
  panelWidth: number;
}

export function PdfViewer({ filePath, panelWidth }: Props) {
  const src = useMemo(() => convertFileSrc(filePath), [filePath]);
  const containerRef = useRef<HTMLDivElement>(null);
  const [renderKey, setRenderKey] = useState(0);
  const lastWidthRef = useRef(0);
  const timerRef = useRef<ReturnType<typeof setTimeout>>();

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const scheduleReload = (width: number) => {
      if (width <= 0 || Math.abs(width - lastWidthRef.current) < 4) return;
      lastWidthRef.current = width;
      clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => {
        setRenderKey((key) => key + 1);
      }, 120);
    };

    const observer = new ResizeObserver((entries) => {
      const width = Math.floor(entries[0]?.contentRect.width ?? 0);
      scheduleReload(width);
    });
    observer.observe(container);
    scheduleReload(Math.floor(container.clientWidth));

    return () => {
      clearTimeout(timerRef.current);
      observer.disconnect();
    };
  }, [filePath, panelWidth]);

  return (
    <div ref={containerRef} className="h-full w-full min-h-0">
      <iframe
        key={`${filePath}:${renderKey}`}
        src={src}
        title="PDF 预览"
        className="block h-full w-full min-h-[520px] border-0 bg-background"
      />
    </div>
  );
}
