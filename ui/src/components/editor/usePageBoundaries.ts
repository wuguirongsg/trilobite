import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

// 多页 A4 模式下，按 1123px 测量正文高度并生成页边界 y 坐标。
// 从 Editor.tsx 抽离：拥有 pageBoundaries 状态与防抖定时器，
// 暴露 scheduleMeasure 供编辑内容变化后触发重测。

export function usePageBoundaries(
  pageMode: "single" | "multi" | undefined,
  editorWrapperRef: RefObject<HTMLDivElement>,
): { pageBoundaries: number[]; scheduleMeasure: () => void } {
  const [pageBoundaries, setPageBoundaries] = useState<number[]>([]);
  const pageBoundaryTimerRef = useRef<ReturnType<typeof setTimeout>>();

  const measurePageBoundaries = useCallback(() => {
    if (pageMode !== "multi" || !editorWrapperRef.current) return;
    const editorEl = editorWrapperRef.current.querySelector(".bn-editor");
    if (!editorEl) return;
    const totalHeight = (editorEl as HTMLElement).scrollHeight;
    const A4_HEIGHT = 1123;
    const boundaries: number[] = [];
    for (let y = A4_HEIGHT; y < totalHeight; y += A4_HEIGHT) {
      boundaries.push(y);
    }
    setPageBoundaries(boundaries);
  }, [pageMode, editorWrapperRef]);

  const scheduleMeasure = useCallback(() => {
    if (pageMode !== "multi") return;
    clearTimeout(pageBoundaryTimerRef.current);
    pageBoundaryTimerRef.current = setTimeout(measurePageBoundaries, 300);
  }, [pageMode, measurePageBoundaries]);

  useEffect(() => {
    if (pageMode !== "multi") { setPageBoundaries([]); return; }
    measurePageBoundaries();
    const wrapper = editorWrapperRef.current;
    if (!wrapper) return;
    const ro = new ResizeObserver(() => {
      clearTimeout(pageBoundaryTimerRef.current);
      pageBoundaryTimerRef.current = setTimeout(measurePageBoundaries, 300);
    });
    ro.observe(wrapper);
    return () => { ro.disconnect(); clearTimeout(pageBoundaryTimerRef.current); };
  }, [pageMode, measurePageBoundaries, editorWrapperRef]);

  return { pageBoundaries, scheduleMeasure };
}
