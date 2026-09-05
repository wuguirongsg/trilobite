import { useEffect, useRef } from "react";
import { ChevronDown, ChevronUp, X } from "lucide-react";

interface InPageSearchProps {
  term: string;
  onTermChange: (t: string) => void;
  onClose: () => void;
  matchCount: number;
  currentMatch: number; // 1-based
  onNext: () => void;
  onPrev: () => void;
}

export default function InPageSearch({
  term,
  onTermChange,
  onClose,
  matchCount,
  currentMatch,
  onNext,
  onPrev,
}: InPageSearchProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Escape") { onClose(); return; }
    if (e.key === "Enter") {
      e.shiftKey ? onPrev() : onNext();
    }
  }

  return (
    <div className="fixed top-16 right-4 z-40 flex items-center gap-1 bg-surface border border-outline rounded-xl shadow-lg px-3 py-1.5">
      <input
        ref={inputRef}
        value={term}
        onChange={(e) => onTermChange(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="在页面内搜索…"
        className="bg-transparent text-sm text-on-surface placeholder:text-on-surface-variant outline-none w-44"
      />

      {/* 计数 */}
      <span className="text-xs text-on-surface-variant shrink-0 min-w-[3rem] text-right">
        {matchCount === 0 ? "无结果" : `${currentMatch}/${matchCount}`}
      </span>

      <div className="w-px h-4 bg-outline mx-1" />

      <button
        onClick={onPrev}
        disabled={matchCount === 0}
        className="p-1 rounded hover:bg-surface-container disabled:opacity-30 transition-colors"
        title="上一个 (Shift+Enter)"
      >
        <ChevronUp size={14} />
      </button>
      <button
        onClick={onNext}
        disabled={matchCount === 0}
        className="p-1 rounded hover:bg-surface-container disabled:opacity-30 transition-colors"
        title="下一个 (Enter)"
      >
        <ChevronDown size={14} />
      </button>

      <div className="w-px h-4 bg-outline mx-1" />

      <button
        onClick={onClose}
        className="p-1 rounded hover:bg-surface-container text-on-surface-variant hover:text-on-surface transition-colors"
        title="关闭 (Esc)"
      >
        <X size={14} />
      </button>
    </div>
  );
}
