const HIGHLIGHT_ALL = "ink-search-all";
const HIGHLIGHT_CURRENT = "ink-search-current";

/** 在 container 内高亮所有匹配 term 的文字节点，返回 Range 列表 */
export function applyHighlights(container: HTMLElement, term: string): Range[] {
  clearHighlights();
  if (!term.trim() || !("highlights" in CSS)) return [];

  const ranges: Range[] = [];
  const lowerTerm = term.toLowerCase();
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);

  let node = walker.nextNode() as Text | null;
  while (node) {
    const text = node.textContent ?? "";
    const lower = text.toLowerCase();
    let idx = lower.indexOf(lowerTerm);
    while (idx !== -1) {
      const range = new Range();
      range.setStart(node, idx);
      range.setEnd(node, idx + term.length);
      ranges.push(range);
      idx = lower.indexOf(lowerTerm, idx + 1);
    }
    node = walker.nextNode() as Text | null;
  }

  if (ranges.length > 0) {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (CSS as any).highlights.set(HIGHLIGHT_ALL, new (window as any).Highlight(...ranges));
  }
  return ranges;
}

/** 高亮当前选中的匹配（橙色） */
export function setCurrentHighlight(range: Range | null) {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const h = (CSS as any).highlights;
  h.delete(HIGHLIGHT_CURRENT);
  if (range) {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    h.set(HIGHLIGHT_CURRENT, new (window as any).Highlight(range));
  }
}

/** 清除所有高亮 */
export function clearHighlights() {
  if (!("highlights" in CSS)) return;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const h = (CSS as any).highlights;
  h.delete(HIGHLIGHT_ALL);
  h.delete(HIGHLIGHT_CURRENT);
}

/** 把 Range 滚动到视口中心 */
export function scrollRangeIntoView(range: Range) {
  const node = range.startContainer;
  const el = node.nodeType === Node.ELEMENT_NODE
    ? (node as HTMLElement)
    : node.parentElement;
  el?.scrollIntoView({ behavior: "smooth", block: "center" });
}
