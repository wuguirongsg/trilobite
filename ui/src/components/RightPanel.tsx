import { AlignLeft, Clock, GitGraph, Map } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useShallow } from "zustand/react/shallow";
import { useEditorRefStore } from "../stores/editorRefStore";
import { useNoteStore } from "../stores/noteStore";
import { useUiStore } from "../stores/uiStore";
import HistoryTab from "./HistoryTab";
import KnowledgeGraphPanel from "./KnowledgeGraphPanel";

// ─── 常量 ────────────────────────────────────────────────────────────────────
// 内容区自然宽度（max-w-[760px]），用于计算缩放比
const CONTENT_NATURAL_WIDTH = 760;
const MINIMAP_HORIZONTAL_PADDING = 16;
const DEFAULT_MINIMAP_SCALE =
  (240 - MINIMAP_HORIZONTAL_PADDING) / CONTENT_NATURAL_WIDTH;

const STORAGE_KEY = "inknote-right-panel-width";
const DEFAULT_WIDTH = 260;
const MIN_WIDTH = 240;
const MAX_WIDTH_PX = 360;
const MAX_WIDTH_VIEWPORT_RATIO = 0.4;

function clampWidth(width: number): number {
  const maxWidth = Math.min(window.innerWidth * MAX_WIDTH_VIEWPORT_RATIO, MAX_WIDTH_PX);
  return Math.round(Math.max(MIN_WIDTH, Math.min(width, maxWidth)));
}

function readStoredWidth(): number {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (!saved) return DEFAULT_WIDTH;
    const parsed = Number(saved);
    if (!Number.isFinite(parsed)) return DEFAULT_WIDTH;
    return clampWidth(parsed);
  } catch {
    return DEFAULT_WIDTH;
  }
}

function useRightPanelWidth() {
  const [width, setWidth] = useState(readStoredWidth);

  useEffect(() => {
    const onResize = () => setWidth((current) => clampWidth(current));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const onResizeStart = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = width;

    const onMove = (moveEvent: PointerEvent) => {
      setWidth(clampWidth(startWidth + (startX - moveEvent.clientX)));
    };
    const onUp = (upEvent: PointerEvent) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      const finalWidth = clampWidth(startWidth + (startX - upEvent.clientX));
      setWidth(finalWidth);
      try {
        localStorage.setItem(STORAGE_KEY, String(finalWidth));
      } catch {
        // ignore
      }
    };

    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }, [width]);

  return { width, onResizeStart };
}

// ─── 类型 ────────────────────────────────────────────────────────────────────
type HeadingEntry = {
  id: string;
  level: number;
  text: string;
};

// ─── 工具函数 ─────────────────────────────────────────────────────────────────
// eslint-disable-next-line @typescript-eslint/no-explicit-any
function extractHeadings(blocks: any[]): HeadingEntry[] {
  const result: HeadingEntry[] = [];
  for (const block of blocks) {
    if (block.type === "heading") {
      const text = (block.content ?? [])
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        .filter((c: any) => c.type === "text")
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        .map((c: any) => c.text as string)
        .join("");
      result.push({ id: block.id, level: block.props?.level ?? 1, text });
    }
    if (block.children?.length) {
      result.push(...extractHeadings(block.children));
    }
  }
  return result;
}

// ─── 提纲面板 ─────────────────────────────────────────────────────────────────
function OutlinePanel() {
  const { editor, changeCount } = useEditorRefStore(useShallow((state) => ({
    editor: state.editor,
    changeCount: state.changeCount,
  })));
  const [headings, setHeadings] = useState<HeadingEntry[]>([]);
  const debounceRef = useRef<ReturnType<typeof setTimeout>>();

  // 500ms 防抖，避免每次按键都遍历全量 document
  useEffect(() => {
    if (!editor) return;
    clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      setHeadings(extractHeadings(editor.document));
    }, 500);
    return () => clearTimeout(debounceRef.current);
  }, [editor, changeCount]);

  const jumpTo = useCallback(
    (id: string) => {
      if (!editor) return;
      try {
        editor.setTextCursorPosition(id, "start");
        setTimeout(() => {
          const el = document.querySelector(`[data-id="${id}"]`);
          el?.scrollIntoView({ behavior: "smooth", block: "center" });
        }, 30);
      } catch {
        // block may have been deleted
      }
    },
    [editor],
  );

  if (!editor) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <p className="text-2xs text-on-surface-variant/40 text-center px-3">
          打开笔记后显示提纲
        </p>
      </div>
    );
  }

  if (headings.length === 0) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <p className="text-2xs text-on-surface-variant/40 text-center px-3">
          暂无标题
          <br />
          <span className="opacity-60">输入 # 创建标题</span>
        </p>
      </div>
    );
  }

  const indentMap: Record<number, string> = {
    1: "pl-2",
    2: "pl-5",
    3: "pl-8",
  };
  const sizeMap: Record<number, string> = {
    1: "text-2xs font-semibold text-on-surface",
    2: "text-2xs font-medium text-on-surface/80",
    3: "text-2xs text-on-surface-variant/70",
  };

  return (
    <div className="flex-1 overflow-y-auto py-2">
      {headings.map((h) => (
        <button
          key={h.id}
          onClick={() => jumpTo(h.id)}
          className={`w-full text-left py-1 pr-2 hover:bg-surface-container rounded transition-colors truncate leading-snug ${indentMap[h.level] ?? "pl-2"} ${sizeMap[h.level] ?? "text-2xs"}`}
          title={h.text}
        >
          {h.text || <span className="italic opacity-40">无标题</span>}
        </button>
      ))}
    </div>
  );
}

// ─── Minimap 面板 ─────────────────────────────────────────────────────────────
function MinimapPanel() {
  const { scrollContainer, contentArea, changeCount } = useEditorRefStore(useShallow((state) => ({
    scrollContainer: state.scrollContainer,
    contentArea: state.contentArea,
    changeCount: state.changeCount,
  })));

  // scrollerRef：内部可滚动容器（程序控制，隐藏滚动条）
  const scrollerRef = useRef<HTMLDivElement>(null);
  // wrapperRef：内容实际高度容器（设为 naturalH × SCALE，overflow:hidden）
  const wrapperRef = useRef<HTMLDivElement>(null);
  const cloneContainerRef = useRef<HTMLDivElement>(null);
  const rafRef = useRef<number>(0);

  const [viewport, setViewport] = useState({ top: 0, height: 0 });
  const [scale, setScale] = useState(DEFAULT_MINIMAP_SCALE);

  // 跟随右侧栏实际宽度计算缩放比，避免面板改宽后缩览仍使用旧常量。
  useEffect(() => {
    const scroller = scrollerRef.current;
    if (!scroller) return;

    const updateScale = () => {
      const availableWidth = Math.max(
        scroller.clientWidth - MINIMAP_HORIZONTAL_PADDING,
        1,
      );
      setScale(availableWidth / CONTENT_NATURAL_WIDTH);
    };

    updateScale();
    const observer = new ResizeObserver(updateScale);
    observer.observe(scroller);
    return () => observer.disconnect();
  }, []);

  // VS Code 式同步：更新指示框位置，并滚动 minimap 使指示框居中
  const syncViewport = useCallback(() => {
    if (!scrollContainer || !scrollerRef.current) return;
    const { scrollTop, clientHeight } = scrollContainer;

    const top = scrollTop * scale;
    const height = clientHeight * scale;
    setViewport({ top, height });

    // 让 minimap 内部滚动，使视口指示框居中显示在面板中
    const panelH = scrollerRef.current.clientHeight;
    const centerY = top + height / 2;
    scrollerRef.current.scrollTop = Math.max(0, centerY - panelH / 2);
  }, [scale, scrollContainer]);

  // 克隆编辑内容到 minimap
  const updateClone = useCallback(() => {
    if (!contentArea || !cloneContainerRef.current || !wrapperRef.current) return;

    const clone = contentArea.cloneNode(true) as HTMLElement;
    clone
      .querySelectorAll("[contenteditable]")
      .forEach((el) => (el as HTMLElement).setAttribute("contenteditable", "false"));
    clone
      .querySelectorAll("input, textarea, button, a")
      .forEach((el) => (el as HTMLElement).setAttribute("tabindex", "-1"));

    cloneContainerRef.current.innerHTML = "";
    cloneContainerRef.current.appendChild(clone);

    // 设置 wrapper 高度 = 内容自然高度 × scale，使克隆内容正好填充
    requestAnimationFrame(() => {
      if (!cloneContainerRef.current || !wrapperRef.current) return;
      const naturalH = cloneContainerRef.current.scrollHeight;
      wrapperRef.current.style.height = `${naturalH * scale}px`;
      syncViewport();
    });
  }, [contentArea, scale, syncViewport]);

  // 内容变化时重新克隆（防抖 400ms）
  const debounceRef = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => {
    clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(updateClone, 400);
    return () => clearTimeout(debounceRef.current);
  }, [changeCount, contentArea, updateClone]);

  // 监听主区域滚动 → 同步 minimap
  useEffect(() => {
    if (!scrollContainer) return;
    const onScroll = () => {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = requestAnimationFrame(syncViewport);
    };
    scrollContainer.addEventListener("scroll", onScroll, { passive: true });
    syncViewport();
    return () => {
      scrollContainer.removeEventListener("scroll", onScroll);
      cancelAnimationFrame(rafRef.current);
    };
  }, [scrollContainer, syncViewport]);

  // 点击 minimap → 跳转：需加上 scroller 的已滚距离
  const handleClick = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      if (!scrollContainer || !scrollerRef.current) return;
      const rect = scrollerRef.current.getBoundingClientRect();
      const clickY = e.clientY - rect.top + scrollerRef.current.scrollTop;
      scrollContainer.scrollTop = clickY / scale;
    },
    [scale, scrollContainer],
  );

  if (!contentArea) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <p className="text-2xs text-on-surface-variant/40 text-center px-3">
          打开笔记后显示缩览
        </p>
      </div>
    );
  }

  const indicatorVisible = viewport.height > 0;

  return (
    <div className="flex-1 overflow-hidden relative">
      {/* 内部滚动容器（程序控制，不显示滚动条） */}
      <div
        ref={scrollerRef}
        className="h-full overflow-y-scroll overflow-x-hidden cursor-pointer select-none px-2"
        style={{ scrollbarWidth: "none" }}
        onClick={handleClick}
      >
        {/* 内容区：高度 = naturalH × scale，overflow:hidden 裁剪 transform 后的空白 */}
        <div
          ref={wrapperRef}
          className="relative overflow-hidden"
          style={{ minHeight: 40 }}
        >
          {/* 缩放克隆体 */}
          <div
            ref={cloneContainerRef}
            style={{
              transform: `scale(${scale})`,
              transformOrigin: "top left",
              width: `${CONTENT_NATURAL_WIDTH}px`,
              pointerEvents: "none",
              userSelect: "none",
            }}
          />
          {/* 视口指示框（绝对定位） */}
          {indicatorVisible && (
            <div
              className="absolute inset-x-0 border-y border-primary/50 bg-primary/12 pointer-events-none"
              style={{ top: viewport.top, height: Math.max(viewport.height, 4) }}
            />
          )}
        </div>
      </div>
    </div>
  );
}

// ─── 主组件 ──────────────────────────────────────────────────────────────────
export default function RightPanel() {
  const { rightPanelMode, setRightPanelMode } = useUiStore(useShallow((state) => ({
    rightPanelMode: state.rightPanelMode,
    setRightPanelMode: state.setRightPanelMode,
  })));
  const currentNote = useNoteStore((state) => state.currentNote);
  const { width, onResizeStart } = useRightPanelWidth();

  return (
    <aside
      style={{ width }}
      className="relative flex-shrink-0 flex flex-col border-l border-outline-variant/20 bg-surface-container-low/50 overflow-hidden"
    >
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="调整面板宽度"
        onPointerDown={onResizeStart}
        className="absolute left-0 top-0 bottom-0 z-20 w-2 -translate-x-1/2 cursor-col-resize group"
      >
        <div className="mx-auto h-full w-px bg-transparent transition-colors group-hover:bg-primary/35 group-active:bg-primary/55" />
      </div>

      {/* Tab 切换栏 */}
      <div className="flex h-9 border-b border-outline-variant/20 flex-shrink-0">
        <button
          onClick={() => setRightPanelMode("outline")}
          className={`flex-1 flex items-center justify-center gap-1.5 text-2xs font-medium transition-colors ${
            rightPanelMode === "outline"
              ? "text-primary border-b-2 border-primary bg-primary/5"
              : "text-on-surface-variant/50 hover:text-on-surface hover:bg-surface-container"
          }`}
          title="提纲"
        >
          <AlignLeft size={12} />
          提纲
        </button>
        <button
          onClick={() => setRightPanelMode("minimap")}
          className={`flex-1 flex items-center justify-center gap-1.5 text-2xs font-medium transition-colors ${
            rightPanelMode === "minimap"
              ? "text-primary border-b-2 border-primary bg-primary/5"
              : "text-on-surface-variant/50 hover:text-on-surface hover:bg-surface-container"
          }`}
          title="缩览"
        >
          <Map size={12} />
          缩览
        </button>
        <button
          onClick={() => setRightPanelMode("graph")}
          className={`flex-1 flex items-center justify-center gap-1.5 text-2xs font-medium transition-colors ${
            rightPanelMode === "graph"
              ? "text-primary border-b-2 border-primary bg-primary/5"
              : "text-on-surface-variant/50 hover:text-on-surface hover:bg-surface-container"
          }`}
          title="图谱"
        >
          <GitGraph size={12} />
          图谱
        </button>
        <button
          onClick={() => setRightPanelMode("history")}
          className={`flex-1 flex items-center justify-center gap-1.5 text-2xs font-medium transition-colors ${
            rightPanelMode === "history"
              ? "text-primary border-b-2 border-primary bg-primary/5"
              : "text-on-surface-variant/50 hover:text-on-surface hover:bg-surface-container"
          }`}
          title="历史"
        >
          <Clock size={12} />
          历史
        </button>
      </div>

      {/* 内容区 */}
      {rightPanelMode === "outline" ? (
        <OutlinePanel />
      ) : rightPanelMode === "minimap" ? (
        <MinimapPanel />
      ) : rightPanelMode === "graph" ? (
        <KnowledgeGraphPanel noteId={currentNote?.id ?? null} />
      ) : (
        <HistoryTab noteId={currentNote?.id ?? null} />
      )}
    </aside>
  );
}
