import { useCallback, useEffect, useRef, useState } from "react";
import { FileText, Search, X } from "lucide-react";
import { useT } from "../i18n";
import { api } from "../lib/tauri";
import { useFileStore } from "../stores/fileStore";
import { useUiStore } from "../stores/uiStore";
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

export default function SearchPanel({ open, onClose }: SearchPanelProps) {
  const t = useT();
  const [text, setText] = useState("");
  const [results, setResults] = useState<SearchHit[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedIdx, setSelectedIdx] = useState(0);

  const inputRef = useRef<HTMLInputElement>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const openFile = useFileStore((state) => state.openFile);
  const { setView } = useUiStore();

  // 重置状态
  useEffect(() => {
    if (open) {
      setText("");
      setResults([]);
      setError(null);
      setSelectedIdx(0);
      setTimeout(() => inputRef.current?.focus(), 30);
    }
  }, [open]);

  const doSearch = useCallback(
    async (q: string) => {
      if (!q.trim()) {
        setResults([]);
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const hits = await api.searchWorkspace({ text: q.trim(), limit: 50 });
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
      doSearch(text);
    }, 200);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [text, open, doSearch]);

  async function openResult(hit: SearchHit) {
    const opened = await openFile(hit.id);
    if (!opened) return;
    setView("workspace");
    onClose();
  }

  function handleClose() {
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
            placeholder={t("search.placeholder")}
            className="flex-1 bg-transparent text-on-surface placeholder:text-on-surface-variant outline-none text-sm"
          />
          <button onClick={handleClose} className="text-on-surface-variant hover:text-on-surface transition-colors">
            <X size={16} />
          </button>
        </div>

        {/* 结果列表 */}
        <div className="overflow-y-auto max-h-[50vh]">
          {loading && (
            <div className="flex items-center justify-center py-8 text-on-surface-variant text-sm">
              {t("search.searching")}
            </div>
          )}
          {!loading && error && (
            <div className="px-4 py-3 text-error text-sm">{error}</div>
          )}
          {!loading && !error && results.length === 0 && text.trim() && (
            <div className="flex items-center justify-center py-8 text-on-surface-variant text-sm">
              {t("search.no_matches")}
            </div>
          )}
          {!loading && !error && results.length === 0 && !text.trim() && (
            <div className="flex items-center justify-center py-6 text-on-surface-variant text-xs">
              {t("search.hint")}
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
                <span className="flex min-w-0 items-center gap-2 text-sm font-medium text-on-surface leading-tight">
                  <FileText size={14} className="shrink-0 text-on-surface-variant" />
                  {highlight(hit.title || t("search.untitled"), text)}
                </span>
              </div>
              <div className="mt-1 truncate pl-[22px] text-xs text-on-surface-variant">{hit.id}</div>
            </button>
          ))}
        </div>

        {/* 底部提示 */}
        {results.length > 0 && (
          <div className="px-4 py-2 flex items-center justify-between text-xs text-on-surface-variant border-t border-outline bg-surface-container">
            <span>{t("search.results", { count: results.length })}</span>
            <span className="flex items-center gap-3">
              <span>{t("search.nav_move")}</span>
              <span>{t("search.nav_open")}</span>
              <span>{t("search.nav_close")}</span>
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
