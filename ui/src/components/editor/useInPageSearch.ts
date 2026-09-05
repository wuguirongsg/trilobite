import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { applyHighlights, clearHighlights, scrollRangeIntoView, setCurrentHighlight } from "../../lib/domHighlight";
import { useEditorHighlightStore } from "../../stores/editorHighlightStore";

// 页内搜索（Cmd+F）+ Cmd+K 外部高亮词。从 Editor.tsx 抽离：
// 拥有搜索开关/词/匹配计数/当前匹配状态与高亮区间，监听快捷键与菜单事件，
// 并响应 editorHighlightStore 的外部 term。容器 ref 与 noteId 由调用方传入。

export interface InPageSearch {
  inPageSearchOpen: boolean;
  inPageTerm: string;
  setInPageTerm: (term: string) => void;
  matchCount: number;
  currentMatchIdx: number;
  closeInPageSearch: () => void;
  goToMatch: (direction: 1 | -1) => void;
}

export function useInPageSearch(
  contentAreaRef: RefObject<HTMLDivElement>,
  noteId: string | undefined,
): InPageSearch {
  const [inPageSearchOpen, setInPageSearchOpen] = useState(false);
  const [inPageTerm, setInPageTerm] = useState("");
  const highlightRanges = useRef<Range[]>([]);
  const [matchCount, setMatchCount] = useState(0);
  const [currentMatchIdx, setCurrentMatchIdx] = useState(0);
  const { term: highlightTerm, clear: clearHighlightTerm } = useEditorHighlightStore();

  // Cmd+F 唤起页内搜索；Esc 清除 Cmd+K 高亮（InPageSearch 未打开时）
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "f") {
        e.preventDefault();
        setInPageSearchOpen(true);
        return;
      }
      if (e.key === "Escape" && !inPageSearchOpen && highlightTerm) {
        clearHighlights();
        clearHighlightTerm();
      }
    };
    const openFromMenu = () => setInPageSearchOpen(true);
    document.addEventListener("keydown", handler);
    window.addEventListener("inknote:find-in-page", openFromMenu);
    return () => {
      document.removeEventListener("keydown", handler);
      window.removeEventListener("inknote:find-in-page", openFromMenu);
    };
  }, [inPageSearchOpen, highlightTerm, clearHighlightTerm]);

  // 页内搜索词变化 → 更新高亮 + 计数
  useEffect(() => {
    if (!inPageSearchOpen) return;
    const container = contentAreaRef.current;
    if (!container) return;
    const run = () => {
      const ranges = applyHighlights(container, inPageTerm);
      highlightRanges.current = ranges;
      setMatchCount(ranges.length);
      const idx = 0;
      setCurrentMatchIdx(idx);
      if (ranges.length > 0) {
        setCurrentHighlight(ranges[idx]);
        scrollRangeIntoView(ranges[idx]);
      } else {
        setCurrentHighlight(null);
      }
    };
    // 等编辑器内容稳定后再高亮
    const t = setTimeout(run, 80);
    return () => clearTimeout(t);
  }, [inPageTerm, inPageSearchOpen]);

  // 外部 highlightTerm（来自 Cmd+K 搜索打开笔记）→ 页内高亮
  useEffect(() => {
    if (!highlightTerm) {
      clearHighlights();
      return;
    }
    const container = contentAreaRef.current;
    if (!container) return;
    const t = setTimeout(() => {
      const ranges = applyHighlights(container, highlightTerm);
      highlightRanges.current = ranges;
      setMatchCount(ranges.length);
      setCurrentMatchIdx(0);
      if (ranges.length > 0) {
        setCurrentHighlight(ranges[0]);
        scrollRangeIntoView(ranges[0]);
      }
    }, 300);
    return () => clearTimeout(t);
  }, [highlightTerm, noteId]);

  // 页内搜索关闭时清除
  const closeInPageSearch = useCallback(() => {
    setInPageSearchOpen(false);
    setInPageTerm("");
    clearHighlights();
    highlightRanges.current = [];
    setMatchCount(0);
  }, []);

  const goToMatch = useCallback((direction: 1 | -1) => {
    const ranges = highlightRanges.current;
    if (ranges.length === 0) return;
    setCurrentMatchIdx((prev) => {
      const next = (prev + direction + ranges.length) % ranges.length;
      setCurrentHighlight(ranges[next]);
      scrollRangeIntoView(ranges[next]);
      return next;
    });
  }, []);

  return { inPageSearchOpen, inPageTerm, setInPageTerm, matchCount, currentMatchIdx, closeInPageSearch, goToMatch };
}
