import type { SuggestionMenuProps } from "@blocknote/react";
import { FileText } from "lucide-react";

export interface WikiLinkSuggestion {
  id: string;
  title: string;
  path: string;
  onItemClick: () => void;
}

export function WikiLinkMenu({
  items,
  selectedIndex,
  onItemClick,
}: SuggestionMenuProps<WikiLinkSuggestion>) {
  return (
    <div className="max-h-72 w-72 overflow-y-auto rounded-lg border border-outline-variant/30 bg-surface-container-lowest p-1.5 shadow-xl">
      <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-on-surface-variant/45">
        链接到笔记
      </div>
      {items.length === 0 && (
        <div className="px-2 py-3 text-xs text-on-surface-variant/45">没有匹配的笔记</div>
      )}
      {items.map((item, index) => (
        <button
          key={item.id}
          type="button"
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => onItemClick?.(item)}
          className={`flex w-full items-center gap-2 rounded-md px-2 py-2 text-left ${
            selectedIndex === index ? "bg-primary/10 text-primary" : "text-on-surface hover:bg-surface-container"
          }`}
        >
          <FileText size={14} className="shrink-0 opacity-60" />
          <span className="min-w-0">
            <span className="block truncate text-xs font-medium">{item.title}</span>
            <span className="block truncate text-[10px] text-on-surface-variant/45">{item.path}</span>
          </span>
        </button>
      ))}
    </div>
  );
}
