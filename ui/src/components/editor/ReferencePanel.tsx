import { open as openFileDialog } from "@tauri-apps/plugin-dialog";
import {
  BookOpen,
  FileArchive,
  FileImage,
  FileText,
  FileUp,
  Image as ImageIcon,
  Loader2,
  MessageSquare,
  PenLine,
  Plus,
  Quote,
  Search,
  Type,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { MarkdownContent } from "../agent/MarkdownContent";
import { DocxViewer } from "./reference/DocxViewer";
import { PdfViewer } from "./reference/PdfViewer";
import { useReferencePanelWidth } from "./reference/useReferencePanelWidth";
import { WebViewer } from "./reference/WebViewer";
import {
  formatReferenceError,
  prepareLocalHtmlReference,
  referenceFileKind,
  stageReferenceFile,
  fetchStagedText,
} from "../../lib/referenceFiles";
import { api } from "../../lib/tauri";
import { resolveSidecarPort } from "../../lib/sidecar";
import {
  listZimBooks,
  readZimArticle,
  searchZimBook,
  zimContentUrl,
  zimReferenceHref,
  type ZimBook,
  type ZimSearchHit,
} from "../../lib/zim";
import { useUiStore } from "../../stores/uiStore";
import type { Note, NoteMetadata } from "../../types";

type ReferenceSource =
  | { kind: "note"; title: string; ref: string; content: string }
  | { kind: "handwriting"; title: string; ref: string; dataUrl: string | null }
  | { kind: "zim"; title: string; ref: string; bookId: string; bookTitle: string; path: string; contentUrl: string }
  | { kind: "image"; title: string; ref: string; dataUrl: string }
  | { kind: "pdf"; title: string; ref: string; stagedPath: string }
  | { kind: "word"; title: string; ref: string; stagedPath: string }
  | { kind: "html"; title: string; ref: string; url: string }
  | { kind: "text"; title: string; ref: string; content: string };

type ReferenceTab = ReferenceSource & { id: string };

type SelectionToolbarPos = { top: number; left: number };

const SELECTION_TOOLBAR_HALF_WIDTH = 148;

interface Props {
  notes: NoteMetadata[];
  currentNoteId?: string;
  initialKbReference?: { bookId: string; path: string } | null;
  onClose: () => void;
  onInitialKbReferenceConsumed?: () => void;
  onInsert: (text: string, source: { title: string; ref: string }, mode: "plain" | "citation") => void;
}

function fileName(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? path;
}

function newTabId(kind: ReferenceSource["kind"], ref: string): string {
  return `${kind}:${ref}:${Date.now().toString(36)}:${Math.random().toString(36).slice(2, 8)}`;
}

function svgToDataUrl(svgContent: string): string {
  try {
    return `data:image/svg+xml;base64,${btoa(unescape(encodeURIComponent(svgContent)))}`;
  } catch {
    return "";
  }
}

function SourceIcon({ kind, size = 14 }: { kind: ReferenceSource["kind"]; size?: number }) {
  switch (kind) {
    case "note":
      return <BookOpen size={size} />;
    case "handwriting":
      return <PenLine size={size} />;
    case "zim":
      return <FileText size={size} />;
    case "image":
      return <FileImage size={size} />;
    case "pdf":
      return <FileArchive size={size} />;
    case "word":
    case "html":
    case "text":
      return <FileText size={size} />;
  }
}

export function ReferencePanel({
  notes,
  currentNoteId,
  initialKbReference,
  onClose,
  onInitialKbReferenceConsumed,
  onInsert,
}: Props) {
  const panelRef = useRef<HTMLDivElement>(null);
  const { openAgentPanel } = useUiStore();
  const { width, onResizeStart } = useReferencePanelWidth();
  const [query, setQuery] = useState("");
  const [sourceMode, setSourceMode] = useState<"notes" | "knowledge">("notes");
  const [zimBooks, setZimBooks] = useState<ZimBook[]>([]);
  const [selectedZimBookId, setSelectedZimBookId] = useState<string | null>(null);
  const [zimResults, setZimResults] = useState<ZimSearchHit[]>([]);
  const [zimSearching, setZimSearching] = useState(false);
  const [zimLoading, setZimLoading] = useState(false);
  const [tabs, setTabs] = useState<ReferenceTab[]>([]);
  const [activeTabId, setActiveTabId] = useState<string | null>(null);
  const [selectedText, setSelectedText] = useState("");
  const [selectionToolbarPos, setSelectionToolbarPos] = useState<SelectionToolbarPos | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const activeTab = useMemo(
    () => tabs.find((tab) => tab.id === activeTabId) ?? null,
    [activeTabId, tabs],
  );

  const openTab = (nextSource: ReferenceSource) => {
    const existing = tabs.find(
      (tab) => tab.kind === nextSource.kind && tab.ref === nextSource.ref,
    );
    if (existing) {
      setActiveTabId(existing.id);
      return;
    }
    const nextTab = { ...nextSource, id: newTabId(nextSource.kind, nextSource.ref) };
    setTabs((current) => [...current, nextTab]);
    setActiveTabId(nextTab.id);
  };

  const closeTab = (tabId: string) => {
    setTabs((current) => {
      const index = current.findIndex((tab) => tab.id === tabId);
      const nextTabs = current.filter((tab) => tab.id !== tabId);
      if (activeTabId === tabId) {
        const nextActive = nextTabs[index] ?? nextTabs[index - 1] ?? null;
        setActiveTabId(nextActive?.id ?? null);
        setSelectedText("");
      }
      return nextTabs;
    });
  };

  const noteOptions = useMemo(() => {
    const q = query.trim().toLowerCase();
    return notes
      .filter((note) => note.id !== currentNoteId)
      .filter((note) => {
        if (!q) return true;
        return (
          note.title.toLowerCase().includes(q) ||
          note.id.toLowerCase().includes(q) ||
          note.tags.some((tag) => tag.toLowerCase().includes(q))
        );
      })
      .slice(0, 30);
  }, [currentNoteId, notes, query]);

  const updateSelection = useCallback(() => {
    const selection = window.getSelection();
    const root = panelRef.current;
    if (!selection || selection.isCollapsed || !root) {
      setSelectedText("");
      setSelectionToolbarPos(null);
      return;
    }
    const anchor = selection.anchorNode;
    const focus = selection.focusNode;
    if (!anchor || !focus || !root.contains(anchor) || !root.contains(focus)) {
      setSelectedText("");
      setSelectionToolbarPos(null);
      return;
    }
    const text = selection.toString().trim();
    if (!text) {
      setSelectedText("");
      setSelectionToolbarPos(null);
      return;
    }
    setSelectedText(text);

    if (selection.rangeCount === 0) {
      setSelectionToolbarPos(null);
      return;
    }
    const rect = selection.getRangeAt(0).getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) {
      setSelectionToolbarPos(null);
      return;
    }

    const containerRect = root.getBoundingClientRect();
    const top = rect.bottom - containerRect.top + root.scrollTop + 8;
    const padding = 12;
    const left = Math.max(
      SELECTION_TOOLBAR_HALF_WIDTH + padding,
      Math.min(
        rect.left - containerRect.left + root.scrollLeft + rect.width / 2,
        root.clientWidth - SELECTION_TOOLBAR_HALF_WIDTH - padding,
      ),
    );
    setSelectionToolbarPos({ top, left });
  }, []);

  useEffect(() => {
    document.addEventListener("selectionchange", updateSelection);
    return () => document.removeEventListener("selectionchange", updateSelection);
  }, [updateSelection]);

  useEffect(() => {
    const root = panelRef.current;
    if (!root) return;
    const handleScroll = () => updateSelection();
    root.addEventListener("scroll", handleScroll, { passive: true });
    return () => root.removeEventListener("scroll", handleScroll);
  }, [updateSelection]);

  useEffect(() => {
    let cancelled = false;
    void listZimBooks()
      .then((books) => {
        if (cancelled) return;
        setZimBooks(books);
        setSelectedZimBookId((current) => {
          if (current && books.some((book) => book.book_id === current)) return current;
          return books[0]?.book_id ?? null;
        });
      })
      .catch(() => {
        if (!cancelled) setZimBooks([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const openZimArticle = async (bookId: string, path: string, fallbackTitle?: string) => {
    setZimLoading(true);
    setLoading(true);
    setError("");
    setSelectedText("");
    try {
      const port = await resolveSidecarPort();
      const book = zimBooks.find((item) => item.book_id === bookId);
      let title = fallbackTitle || path;
      let resolvedPath = path;
      if (!fallbackTitle) {
        const article = await readZimArticle(bookId, path);
        title = article.title || path;
        resolvedPath = article.path || path;
      }
      openTab({
        kind: "zim",
        title,
        ref: zimReferenceHref(bookId, resolvedPath),
        bookId,
        bookTitle: book?.title ?? "",
        path: resolvedPath,
        contentUrl: zimContentUrl(port, bookId, resolvedPath),
      });
    } catch (err) {
      setError(`本地知识库文章加载失败：${String(err)}`);
    } finally {
      setZimLoading(false);
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!initialKbReference) return;
    setSourceMode("knowledge");
    setSelectedZimBookId(initialKbReference.bookId);
    void openZimArticle(initialKbReference.bookId, initialKbReference.path);
    onInitialKbReferenceConsumed?.();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialKbReference?.bookId, initialKbReference?.path]);

  const loadNote = async (meta: NoteMetadata) => {
    setLoading(true);
    setError("");
    setSelectedText("");
    try {
      const note: Note = await api.getNote(meta.id);
      if (note.is_locked) {
        setError("此笔记已加密，解锁后才能作为参考打开。");
        return;
      }
      const title = note.front_matter.title || meta.title || "未命名笔记";
      if (note.front_matter.note_type === "handwriting" || meta.note_type === "handwriting") {
        const svgContent = await api.getHwSvgContent(note.id);
        openTab({
          kind: "handwriting",
          title,
          ref: note.id,
          dataUrl: svgContent ? svgToDataUrl(svgContent) : null,
        });
        return;
      }
      openTab({
        kind: "note",
        title,
        ref: note.id,
        content: note.body,
      });
    } catch (err) {
      console.error("load reference note failed:", err);
      setError("参考笔记加载失败");
    } finally {
      setLoading(false);
    }
  };

  const searchKnowledge = async () => {
    const trimmed = query.trim();
    if (!trimmed || !selectedZimBookId) return;
    const selected = zimBooks.find((book) => book.book_id === selectedZimBookId);
    if (selected && !selected.has_fulltext_index) {
      setError("该知识库不含全文索引，无法搜索，但仍可打开首页浏览。");
      return;
    }
    setZimSearching(true);
    setError("");
    try {
      setZimResults(await searchZimBook(selectedZimBookId, trimmed, 20));
    } catch (err) {
      setError(`本地知识库搜索失败：${String(err)}`);
      setZimResults([]);
    } finally {
      setZimSearching(false);
    }
  };

  const pickFile = async () => {
    const selected = await openFileDialog({
      multiple: false,
      filters: [
        {
          name: "Reference files",
          extensions: ["pdf", "docx", "html", "htm", "txt", "md", "markdown", "csv", "json", "log", "png", "jpg", "jpeg", "gif", "webp", "svg"],
        },
      ],
    });
    if (!selected || Array.isArray(selected)) return;

    setLoading(true);
    setError("");
    setSelectedText("");
    try {
      const kind = referenceFileKind(selected);
      const title = fileName(selected);

      if (kind === "image") {
        const dataUrl = await api.readImageDataUrl(selected);
        openTab({ kind: "image", title, ref: selected, dataUrl });
        return;
      }

      if (kind === "unsupported") {
        setError("暂不支持此文件类型");
        return;
      }

      if (kind === "html") {
        const pageUrl = await prepareLocalHtmlReference(selected);
        openTab({
          kind: "html",
          title: fileName(selected),
          ref: selected,
          url: pageUrl,
        });
        return;
      }

      const stagedPath = await stageReferenceFile(selected);
      if (kind === "pdf") {
        openTab({ kind: "pdf", title, ref: selected, stagedPath });
        return;
      }
      if (kind === "word") {
        openTab({ kind: "word", title, ref: selected, stagedPath });
        return;
      }
      openTab({
        kind: "text",
        title,
        ref: selected,
        content: await fetchStagedText(stagedPath),
      });
    } catch (err) {
      console.error("load reference file failed:", err);
      setError(formatReferenceError(err));
    } finally {
      setLoading(false);
    }
  };

  const insert = (mode: "plain" | "citation") => {
    if (!activeTab || !selectedText) return;
    onInsert(selectedText, { title: activeTab.title, ref: activeTab.ref }, mode);
    setSelectedText("");
    window.getSelection()?.removeAllRanges();
  };

  const askAgent = () => {
    if (!activeTab || !selectedText) return;
    const text = selectedText.trim();
    if (!text) return;
    const prompt = [
      `请基于下面这段参考资料回答，并说明它对当前笔记有什么帮助：`,
      "",
      `来源：${activeTab.title}`,
      activeTab.ref,
      "",
      text,
    ].join("\n");
    openAgentPanel();
    window.dispatchEvent(new CustomEvent("inknote:agent-draft", { detail: { text: prompt } }));
    setTimeout(() => {
      window.dispatchEvent(new CustomEvent("inknote:agent-draft", { detail: { text: prompt } }));
    }, 0);
  };

  const isEmbeddedViewer =
    activeTab?.kind === "pdf" || activeTab?.kind === "html" || activeTab?.kind === "zim";
  const selectionHint =
    isEmbeddedViewer
      ? activeTab.kind === "pdf"
        ? "PDF 使用系统阅读器预览，请在阅读器内复制内容后粘贴到笔记"
        : activeTab.kind === "zim"
          ? "百科页面预览，请在页面内复制内容后粘贴到笔记"
          : "HTML 页面预览，请在页面内复制内容后粘贴到笔记"
      : selectedText
        ? `已选中 ${selectedText.length.toLocaleString()} 字`
        : "在预览区选中一段文本后可插入";
  const selectedZimBook = zimBooks.find((book) => book.book_id === selectedZimBookId) ?? null;

  return (
    <aside
      style={{ width }}
      className="relative shrink-0 min-w-[320px] border-l border-outline-variant/20 bg-surface-container-low/80 flex flex-col h-full overflow-hidden shadow-[-12px_0_32px_rgba(26,28,27,0.04)]"
    >
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="调整参考面板宽度"
        onPointerDown={onResizeStart}
        className="absolute left-0 top-0 bottom-0 z-20 w-2 -translate-x-1/2 cursor-col-resize group"
      >
        <div className="mx-auto h-full w-px bg-transparent transition-colors group-hover:bg-primary/35 group-active:bg-primary/55" />
      </div>
      <div className="h-10 shrink-0 border-b border-outline-variant/15 bg-surface/80 px-2.5 pt-1.5 backdrop-blur-sm">
        <div className="flex h-full items-end gap-1 overflow-hidden">
          <button
            type="button"
            onClick={() => {
              setActiveTabId(null);
              setSelectedText("");
            }}
            className={`flex h-8 max-w-[128px] shrink-0 items-center gap-1.5 rounded-t-lg border px-2.5 text-left text-[11px] transition-colors ${
              activeTabId === null
                ? "border-outline-variant/15 border-b-surface bg-surface text-on-surface"
                : "border-transparent bg-surface-container-low text-on-surface-variant/60 hover:bg-surface-container"
            }`}
            title="新建参考标签"
          >
            <Plus size={12} />
            <span className="truncate">新标签</span>
          </button>
          <div className="flex min-w-0 flex-1 items-end gap-1 overflow-x-auto">
            {tabs.map((tab) => (
              <div
                key={tab.id}
                className={`group flex h-8 max-w-[156px] shrink-0 items-center gap-1.5 rounded-t-lg border px-2.5 text-left text-[11px] transition-colors ${
                  activeTabId === tab.id
                    ? "border-outline-variant/15 border-b-surface bg-surface text-on-surface"
                    : "border-transparent bg-surface-container-low text-on-surface-variant/65 hover:bg-surface-container"
                }`}
              >
                <button
                  type="button"
                  onClick={() => {
                    setActiveTabId(tab.id);
                    setSelectedText("");
                  }}
                  className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                  title={tab.title}
                >
                  <SourceIcon kind={tab.kind} size={12} />
                  <span className="min-w-0 flex-1 truncate">{tab.title}</span>
                </button>
                <button
                  type="button"
                  onClick={() => closeTab(tab.id)}
                  className="flex h-4 w-4 shrink-0 items-center justify-center rounded text-on-surface-variant/35 opacity-70 hover:bg-outline-variant/20 hover:text-on-surface group-hover:opacity-100"
                  aria-label={`关闭 ${tab.title}`}
                >
                  <X size={10} />
                </button>
              </div>
            ))}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="mb-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface transition-colors"
            title="关闭参考面板"
          >
            <X size={15} />
          </button>
        </div>
      </div>

      {error && (
        <div className="mx-3 mt-3 rounded-md border border-error/20 bg-error/10 px-3 py-2 text-[12px] text-error">
          {error}
        </div>
      )}

      <div
        ref={panelRef}
        className={`relative flex-1 min-h-0 select-text ${
          isEmbeddedViewer ? "overflow-hidden bg-background" : "overflow-y-auto bg-surface"
        }`}
      >
        {loading && (
          <div className="h-full flex flex-col items-center justify-center gap-2 text-on-surface-variant/55">
            <Loader2 size={18} className="animate-spin" />
            <span className="text-[12px]">正在加载参考内容</span>
          </div>
        )}
        {!loading && activeTab?.kind === "pdf" && (
          <PdfViewer filePath={activeTab.stagedPath} panelWidth={width} />
        )}
        {!loading && activeTab?.kind === "html" && (
          <WebViewer url={activeTab.url} />
        )}
        {!loading && activeTab?.kind === "word" && (
          <div className="px-4 py-4">
            <div className="rounded-lg border border-outline-variant/10 bg-background px-3 py-3">
              <DocxViewer filePath={activeTab.stagedPath} />
            </div>
          </div>
        )}
        {!loading && activeTab?.kind === "text" && (
          <div className="px-4 py-4">
            <div className="rounded-lg border border-outline-variant/10 bg-background px-4 py-4">
              <pre className="whitespace-pre-wrap text-[12px] leading-6 text-on-surface font-sans">
                {activeTab.content || "没有可预览文本"}
              </pre>
            </div>
          </div>
        )}
        {!loading && activeTab?.kind === "zim" && (
          <WebViewer url={activeTab.contentUrl} />
        )}
        {!loading && activeTab?.kind === "image" && (
          <div className="flex min-h-full items-start justify-center px-4 py-4">
            <img src={activeTab.dataUrl} alt={activeTab.title} className="max-w-full rounded-lg border border-outline-variant/15 bg-background shadow-sm" />
          </div>
        )}
        {!loading && activeTab?.kind === "handwriting" && (
          <div className="flex min-h-full items-start justify-center px-4 py-4">
            {activeTab.dataUrl ? (
              <img
                src={activeTab.dataUrl}
                alt={activeTab.title}
                className="max-w-full rounded-lg border border-outline-variant/15 bg-background shadow-sm"
              />
            ) : (
              <div className="flex min-h-[240px] w-full items-center justify-center rounded-lg border border-dashed border-outline-variant/20 bg-background text-[12px] text-on-surface-variant/45">
                尚无手写内容
              </div>
            )}
          </div>
        )}
        {!loading && activeTab?.kind === "note" && (
          <div className="px-4 py-4">
            <div className="rounded-lg border border-outline-variant/10 bg-background px-4 py-4">
              <MarkdownContent content={activeTab.content} />
            </div>
          </div>
        )}
        {!loading && !activeTab && (
          <div className="flex min-h-full flex-col bg-surface">
            <div className="border-b border-outline-variant/10 bg-surface-container-lowest/35 px-5 py-4">
              <button
                type="button"
                onClick={pickFile}
                className="mb-4 flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-primary text-[13px] font-medium text-on-primary hover:bg-primary/90 transition-colors"
              >
                <FileUp size={15} />
                打开材料
              </button>
              <div className="mb-3 grid grid-cols-2 gap-1 rounded-lg border border-outline-variant/15 bg-surface p-1">
                <button
                  type="button"
                  onClick={() => {
                    setSourceMode("notes");
                    setQuery("");
                  }}
                  className={`h-8 rounded-md text-[12px] font-medium transition-colors ${
                    sourceMode === "notes"
                      ? "bg-on-surface text-background"
                      : "text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
                  }`}
                >
                  笔记
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSourceMode("knowledge");
                    setQuery("");
                  }}
                  className={`h-8 rounded-md text-[12px] font-medium transition-colors ${
                    sourceMode === "knowledge"
                      ? "bg-on-surface text-background"
                      : "text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
                  }`}
                >
                  本地知识库
                </button>
              </div>
              {sourceMode === "knowledge" && (
                <select
                  value={selectedZimBookId ?? ""}
                  onChange={(event) => {
                    setSelectedZimBookId(event.target.value || null);
                    setZimResults([]);
                  }}
                  className="mb-3 h-9 w-full rounded-lg border border-outline-variant/20 bg-surface px-3 text-[12px] text-on-surface outline-none focus:border-primary/45"
                >
                  {zimBooks.length === 0 ? (
                    <option value="">尚未添加本地知识库</option>
                  ) : (
                    zimBooks.map((book) => (
                      <option key={book.book_id} value={book.book_id}>
                        {book.title}
                      </option>
                    ))
                  )}
                </select>
              )}
              <div className="relative">
                <Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-on-surface-variant/45" />
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && sourceMode === "knowledge") void searchKnowledge();
                  }}
                  placeholder={sourceMode === "knowledge" ? "搜索本地知识库" : "搜索另一篇笔记"}
                  className="h-11 w-full rounded-xl border border-outline-variant/20 bg-surface pl-10 pr-3 text-[13px] text-on-surface placeholder:text-on-surface-variant/35 outline-none focus:border-primary/45 focus:ring-1 focus:ring-primary/15 transition-all"
                />
                {sourceMode === "knowledge" && (
                  <button
                    type="button"
                    onClick={() => void searchKnowledge()}
                    disabled={!query.trim() || !selectedZimBookId || zimSearching}
                    className="absolute right-1.5 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-lg text-primary hover:bg-primary/10 disabled:opacity-40"
                    title="搜索本地知识库"
                  >
                    {zimSearching || zimLoading ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}
                  </button>
                )}
              </div>
            </div>
            {sourceMode === "notes" ? (
            <div className="shrink-0 border-b border-outline-variant/10 bg-surface">
              <div className="flex items-center justify-between px-4 py-2.5">
                <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-on-surface-variant/40">最近笔记</span>
                <span className="text-[10px] text-on-surface-variant/35">{noteOptions.length}</span>
              </div>
              <div className="max-h-[280px] overflow-y-auto pb-1">
                {noteOptions.length === 0 ? (
                  <p className="px-4 py-6 text-[12px] text-on-surface-variant/45">没有匹配的笔记</p>
                ) : (
                  noteOptions.map((note) => (
                    <button
                      key={note.id}
                      type="button"
                      onClick={() => loadNote(note)}
                      className="group flex h-10 w-full items-center gap-2 px-4 text-left hover:bg-surface-container-lowest transition-colors"
                    >
                      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-surface-container text-on-surface-variant/50 group-hover:bg-primary/10 group-hover:text-primary transition-colors">
                        <BookOpen size={13} />
                      </span>
                      <span className="min-w-0 flex-1 truncate text-[12px] font-medium text-on-surface">
                        {note.title || "未命名笔记"}
                      </span>
                    </button>
                  ))
                )}
              </div>
            </div>
            ) : (
            <div className="shrink-0 border-b border-outline-variant/10 bg-surface">
              <div className="flex items-center justify-between px-4 py-2.5">
                <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-on-surface-variant/40">知识库结果</span>
                <span className="text-[10px] text-on-surface-variant/35">{zimResults.length}</span>
              </div>
              <div className="max-h-[320px] overflow-y-auto pb-1">
                {selectedZimBook?.main_entry_path && (
                  <button
                    type="button"
                    onClick={() => void openZimArticle(selectedZimBook.book_id, selectedZimBook.main_entry_path, selectedZimBook.title)}
                    className="group flex min-h-10 w-full items-center gap-2 px-4 py-2 text-left hover:bg-surface-container-lowest transition-colors"
                  >
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                      <BookOpen size={13} />
                    </span>
                    <span className="min-w-0 flex-1 truncate text-[12px] font-medium text-on-surface">
                      打开知识库首页
                    </span>
                  </button>
                )}
                {zimResults.length === 0 ? (
                  <p className="px-4 py-6 text-[12px] leading-5 text-on-surface-variant/45">
                    输入关键词搜索本地百科；搜索结果会在右侧只读打开，可选中文本插入笔记。
                  </p>
                ) : (
                  zimResults.map((hit) => (
                    <button
                      key={`${hit.book_id}:${hit.path}`}
                      type="button"
                      onClick={() => void openZimArticle(hit.book_id, hit.path, hit.title)}
                      className="group flex min-h-10 w-full items-center gap-2 px-4 py-2 text-left hover:bg-surface-container-lowest transition-colors"
                    >
                      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-surface-container text-on-surface-variant/50 group-hover:bg-primary/10 group-hover:text-primary transition-colors">
                        <FileText size={13} />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[12px] font-medium text-on-surface">
                          {hit.title}
                        </span>
                        <span className="block truncate text-[10px] text-on-surface-variant/40">
                          {hit.book_title}
                        </span>
                      </span>
                    </button>
                  ))
                )}
              </div>
            </div>
            )}
            <div className="flex flex-1 min-h-[220px] flex-col items-center justify-center px-8 text-center">
              <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
                <ImageIcon size={18} />
              </div>
              <p className="text-[13px] font-medium text-on-surface">选择一个参考来源</p>
              <p className="mt-1 max-w-[260px] text-[12px] leading-5 text-on-surface-variant/50">
                每打开一篇笔记或一个本地材料，都会在顶部创建一个独立标签。
              </p>
            </div>
          </div>
        )}

        {activeTab && selectedText && !isEmbeddedViewer && selectionToolbarPos && (
          <div
            className="pointer-events-none absolute z-30"
            style={{
              top: selectionToolbarPos.top,
              left: selectionToolbarPos.left,
              transform: "translateX(-50%)",
            }}
          >
            <div className="pointer-events-auto flex items-center gap-1 rounded-lg border border-outline-variant/20 bg-surface px-1.5 py-1.5 shadow-[0_12px_30px_rgba(26,28,27,0.16)]">
              <button
                type="button"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => insert("plain")}
                className="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-[12px] font-medium text-on-surface hover:bg-surface-container transition-colors"
              >
                <Type size={13} />
                插入
              </button>
              <button
                type="button"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => insert("citation")}
                className="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-[12px] font-medium text-primary hover:bg-primary/10 transition-colors"
              >
                <Quote size={13} />
                带引用插入
              </button>
              <button
                type="button"
                onMouseDown={(event) => event.preventDefault()}
                onClick={askAgent}
                className="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-[12px] font-medium text-on-surface-variant hover:bg-surface-container hover:text-on-surface transition-colors"
              >
                <MessageSquare size={13} />
                问 Agent
              </button>
            </div>
          </div>
        )}
      </div>

      {activeTab && (
      <div className="border-t border-outline-variant/15 bg-surface/90 p-3 shrink-0 space-y-2.5">
        <div className="flex items-center gap-2 rounded-lg bg-surface-container-lowest px-3 py-2">
          <Type size={13} className="shrink-0 text-on-surface-variant/45" />
          <p className="min-h-[16px] flex-1 truncate text-[10px] text-on-surface-variant/50">
            {selectionHint}
          </p>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={!selectedText || isEmbeddedViewer}
            onClick={() => insert("plain")}
            className="inline-flex h-9 items-center justify-center gap-1.5 rounded-lg border border-outline-variant/15 bg-surface-container text-[12px] font-medium text-on-surface hover:bg-surface-variant disabled:opacity-40 disabled:hover:bg-surface-container transition-colors"
          >
            <Type size={13} />
            插入纯文本
          </button>
          <button
            type="button"
            disabled={!selectedText || isEmbeddedViewer}
            onClick={() => insert("citation")}
            className="inline-flex h-9 items-center justify-center gap-1.5 rounded-lg bg-primary text-[12px] font-medium text-on-primary hover:bg-primary/90 disabled:opacity-40 disabled:hover:bg-primary transition-colors"
          >
            <Quote size={13} />
            带引用插入
          </button>
        </div>
        <button
          type="button"
          disabled={!selectedText || isEmbeddedViewer}
          onClick={askAgent}
          className="inline-flex h-9 w-full items-center justify-center gap-1.5 rounded-lg border border-outline-variant/15 bg-surface-container text-[12px] font-medium text-on-surface hover:bg-surface-variant disabled:opacity-40 disabled:hover:bg-surface-container transition-colors"
        >
          <MessageSquare size={13} />
          问 Agent
        </button>
      </div>
      )}
    </aside>
  );
}
