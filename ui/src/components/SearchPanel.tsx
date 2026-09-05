import { useCallback, useEffect, useRef, useState } from "react";
import { CalendarDays, Search, Tag, X } from "lucide-react";
import { api } from "../lib/tauri";
import { useNoteStore } from "../stores/noteStore";
import { useUiStore } from "../stores/uiStore";
import { useEditorHighlightStore } from "../stores/editorHighlightStore";
import type { SearchHit } from "../types";

interface SearchPanelProps {
  open: boolean;
  onClose: () => void;
}

function highlight(text: string, query: string): React.ReactNode {
  if (!query.trim()) return text;
  const regex = new RegExp(`(${query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi");
  const parts = text.split(regex);
  return parts.map((part, i) =>
    regex.test(part) ? (
      <mark key={i} className="bg-warning/40 text-on-surface rounded-sm px-0.5">
        {part}
      </mark>
    ) : (
      part
    )
  );
}

function formatDate(ts: number) {
  const d = new Date(ts * 1000);
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export default function SearchPanel({ open, onClose }: SearchPanelProps) {
  const [text, setText] = useState("");
  const [tagInput, setTagInput] = useState("");
  const [activeTags, setActiveTags] = useState<string[]>([]);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [results, setResults] = useState<SearchHit[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedIdx, setSelectedIdx] = useState(0);

  const inputRef = useRef<HTMLInputElement>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const { openNote } = useNoteStore();
  const { setView } = useUiStore();
  const { setTerm: setHighlightTerm, clear: clearHighlightTerm } = useEditorHighlightStore();

  // 重置状态
  useEffect(() => {
    if (open) {
      setText("");
      setTagInput("");
      setActiveTags([]);
      setDateFrom("");
      setDateTo("");
      setShowFilters(false);
      setResults([]);
      setError(null);
      setSelectedIdx(0);
      setTimeout(() => inputRef.current?.focus(), 30);
    }
  }, [open]);

  const doSearch = useCallback(
    async (q: string, tags: string[], from: string, to: string) => {
      const hasQuery = q.trim().length > 0 || tags.length > 0 || from || to;
      if (!hasQuery) {
        setResults([]);
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const hits = await api.searchNotes({
          text: q.trim() || undefined,
          tags: tags.length > 0 ? tags : undefined,
          dateFrom: from ? Math.floor(new Date(from).getTime() / 1000) : undefined,
          dateTo: to ? Math.floor(new Date(to + "T23:59:59").getTime() / 1000) : undefined,
          limit: 50,
        });
        setResults(hits);
        setSelectedIdx(0);
      } catch (e) {
        setError(String(e));
      } finally {
        setLoading(false);
      }
    },
    []
  );

  // 防抖搜索
  useEffect(() => {
    if (!open) return;
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      doSearch(text, activeTags, dateFrom, dateTo);
    }, 200);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [text, activeTags, dateFrom, dateTo, open, doSearch]);

  async function openResult(hit: SearchHit) {
    onClose();
    setView("workspace");
    // 打开前先设好高亮词，Editor 加载完内容后会自动应用
    if (text.trim()) setHighlightTerm(text.trim());
    await openNote(hit.id);
  }

  function handleTagInputKey(e: React.KeyboardEvent<HTMLInputElement>) {
    if ((e.key === "Enter" || e.key === ",") && tagInput.trim()) {
      e.preventDefault();
      const tag = tagInput.trim().replace(/^,+|,+$/g, "");
      if (tag && !activeTags.includes(tag)) {
        setActiveTags((t) => [...t, tag]);
      }
      setTagInput("");
    }
    if (e.key === "Backspace" && !tagInput && activeTags.length > 0) {
      setActiveTags((t) => t.slice(0, -1));
    }
  }

  function removeTag(tag: string) {
    setActiveTags((t) => t.filter((x) => x !== tag));
  }

  function handleClose() {
    clearHighlightTerm();
    onClose();
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape") {
      handleClose();
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIdx((i) => Math.min(i + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIdx((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter" && results[selectedIdx]) {
      e.preventDefault();
      openResult(results[selectedIdx]);
    }
  }

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-[15vh] bg-black/30 backdrop-blur-[2px]"
      onMouseDown={(e) => e.target === e.currentTarget && handleClose()}
    >
      <div
        className="w-full max-w-2xl mx-4 bg-surface border border-outline rounded-2xl shadow-2xl flex flex-col overflow-hidden"
        onKeyDown={handleKeyDown}
      >
        {/* 主搜索行 */}
        <div className="flex items-center gap-3 px-4 py-3 border-b border-outline">
          <Search size={18} className="text-on-surface-variant shrink-0" />
          <input
            ref={inputRef}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="搜索笔记..."
            className="flex-1 bg-transparent text-on-surface placeholder:text-on-surface-variant outline-none text-sm"
          />
          <button
            onClick={() => setShowFilters((v) => !v)}
            className={`flex items-center gap-1 px-2 py-1 rounded text-xs transition-colors ${
              showFilters || activeTags.length > 0 || dateFrom || dateTo
                ? "bg-primary/15 text-primary"
                : "text-on-surface-variant hover:text-on-surface"
            }`}
          >
            <Tag size={13} />
            过滤
          </button>
          <button onClick={handleClose} className="text-on-surface-variant hover:text-on-surface transition-colors">
            <X size={16} />
          </button>
        </div>

        {/* 过滤行 */}
        {showFilters && (
          <div className="flex flex-wrap items-center gap-2 px-4 py-2 bg-surface-container border-b border-outline">
            {/* 标签 */}
            <div className="flex items-center gap-1 flex-wrap min-w-0">
              {activeTags.map((tag) => (
                <span
                  key={tag}
                  className="flex items-center gap-1 bg-primary/15 text-primary text-xs px-2 py-0.5 rounded-full"
                >
                  {tag}
                  <button onClick={() => removeTag(tag)} className="hover:text-error transition-colors">
                    <X size={10} />
                  </button>
                </span>
              ))}
              <input
                value={tagInput}
                onChange={(e) => setTagInput(e.target.value)}
                onKeyDown={handleTagInputKey}
                placeholder="添加标签，回车确认"
                className="bg-transparent text-xs text-on-surface placeholder:text-on-surface-variant outline-none min-w-[120px]"
              />
            </div>

            <div className="flex items-center gap-1 ml-auto shrink-0">
              <CalendarDays size={13} className="text-on-surface-variant" />
              <input
                type="date"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
                className="bg-transparent text-xs text-on-surface outline-none border-b border-outline w-28"
              />
              <span className="text-on-surface-variant text-xs">—</span>
              <input
                type="date"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
                className="bg-transparent text-xs text-on-surface outline-none border-b border-outline w-28"
              />
            </div>
          </div>
        )}

        {/* 结果列表 */}
        <div className="overflow-y-auto max-h-[50vh]">
          {loading && (
            <div className="flex items-center justify-center py-8 text-on-surface-variant text-sm">
              搜索中...
            </div>
          )}
          {!loading && error && (
            <div className="px-4 py-3 text-error text-sm">{error}</div>
          )}
          {!loading && !error && results.length === 0 && (text.trim() || activeTags.length > 0 || dateFrom || dateTo) && (
            <div className="flex items-center justify-center py-8 text-on-surface-variant text-sm">
              没有匹配的笔记
            </div>
          )}
          {!loading && !error && results.length === 0 && !text.trim() && activeTags.length === 0 && !dateFrom && !dateTo && (
            <div className="flex items-center justify-center py-6 text-on-surface-variant text-xs">
              输入关键词搜索笔记，或点击"过滤"按标签/日期筛选
            </div>
          )}
          {results.map((hit, idx) => (
            <button
              key={hit.id}
              onClick={() => openResult(hit)}
              onMouseEnter={() => setSelectedIdx(idx)}
              className={`w-full text-left px-4 py-3 border-b border-outline/50 last:border-0 transition-colors ${
                idx === selectedIdx ? "bg-primary/10" : "hover:bg-surface-container"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-sm font-medium text-on-surface leading-tight">
                  {highlight(hit.title || "无标题", text)}
                </span>
                <span className="text-xs text-on-surface-variant shrink-0 mt-0.5">
                  {formatDate(hit.updated_at)}
                </span>
              </div>
              {hit.tags.length > 0 && (
                <div className="flex flex-wrap gap-1 mt-1">
                  {hit.tags.map((tag) => (
                    <span
                      key={tag}
                      className="text-xs bg-secondary/15 text-secondary px-1.5 py-0.5 rounded-full"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              )}
            </button>
          ))}
        </div>

        {/* 底部提示 */}
        {results.length > 0 && (
          <div className="px-4 py-2 flex items-center justify-between text-xs text-on-surface-variant border-t border-outline bg-surface-container">
            <span>{results.length} 条结果</span>
            <span className="flex items-center gap-3">
              <span>↑↓ 移动</span>
              <span>Enter 打开</span>
              <span>Esc 关闭</span>
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
