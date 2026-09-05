import { useEffect, useRef, useState } from "react";
import type { AnnotationDocument } from "../../types";
import type { Size } from "./types";

/** 页面批注 overlay 的尺寸与等比缩放（绑定 editor content 宽度） */
export function usePageAnnotationScale(document: AnnotationDocument | null) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<Size>({ width: 1, height: 1 });

  useEffect(() => {
    const element = hostRef.current;
    if (!element) return;
    const measure = () => {
      setSize({
        width: Math.max(1, element.clientWidth),
        height: Math.max(1, element.scrollHeight),
      });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const baseWidth = document?.canvas.base_width || size.width;
  const scale = size.width / Math.max(1, baseWidth);
  const contentHeight = Math.max(
    document?.canvas.content_height || 0,
    size.height / Math.max(scale, 0.01),
  );

  return { hostRef, size, scale, baseWidth, contentHeight };
}
