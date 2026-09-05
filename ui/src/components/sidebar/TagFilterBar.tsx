import { Check, ChevronDown, Search, Tag, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useT } from "../../i18n";

export function TagFilterBar({
  tags,
  selected,
  onToggle,
}: {
  tags: { name: string; count: number }[];
  selected: Set<string>;
  onToggle: (tag: string) => void;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);

  const visibleTags = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    if (!normalized) return tags;
    return tags.filter((tag) => tag.name.toLocaleLowerCase().includes(normalized));
  }, [query, tags]);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: MouseEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  useEffect(() => {
    if (!open && query) setQuery("");
  }, [open, query]);

  if (tags.length === 0) return null;

  const selectedTags = tags.filter((tag) => selected.has(tag.name));
  const summary =
    selectedTags.length === 0
      ? t("sidebar.tag_filter")
      : selectedTags.length === 1
        ? `#${selectedTags[0].name}`
        : t("sidebar.tag_selected_count", { n: selectedTags.length });

  const clearSelected = () => {
    selected.forEach((tag) => onToggle(tag));
  };

  return (
    <div ref={containerRef} className="relative px-3 mb-1.5 flex-shrink-0">
      <div
        className={`w-full h-8 flex items-center rounded-lg border transition-colors ${
          open
            ? "border-primary/35 bg-surface-container text-on-surface"
            : "border-outline-variant/20 bg-surface-container-low hover:bg-surface-container text-on-surface-variant"
        }`}
      >
        <button
          onClick={() => setOpen((value) => !value)}
          className="h-full flex-1 min-w-0 flex items-center gap-2 px-2.5 text-left"
          aria-expanded={open}
          aria-haspopup="listbox"
          aria-label={t("sidebar.tag_filter")}
        >
          <Tag size={11} className={selected.size > 0 ? "text-primary" : "text-on-surface-variant/45"} />
          <span className={`flex-1 min-w-0 truncate text-[11px] ${selected.size > 0 ? "font-medium text-primary" : ""}`}>
            {summary}
          </span>
          {selected.size === 0 && (
            <span className="text-[9px] tabular-nums text-on-surface-variant/40">
              {tags.length}
            </span>
          )}
          <ChevronDown
            size={11}
            className={`text-on-surface-variant/40 transition-transform ${open ? "rotate-180" : ""}`}
          />
        </button>
        {selected.size > 0 && (
          <button
            onClick={clearSelected}
            className="mr-2 p-0.5 rounded hover:bg-primary/10 text-primary/60 hover:text-primary transition-colors"
            title={t("sidebar.tag_clear")}
          >
            <X size={10} />
          </button>
        )}
      </div>

      {open && (
        <div
          className="absolute z-30 left-3 right-3 top-full mt-1 rounded-xl border border-outline-variant/30 bg-surface-container-lowest shadow-xl overflow-hidden"
          role="dialog"
          aria-label={t("sidebar.tag_filter")}
        >
          <div className="p-2 border-b border-outline-variant/20">
            <div className="relative">
              <Search
                size={11}
                className="absolute left-2.5 top-1/2 -translate-y-1/2 text-on-surface-variant/40"
              />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t("sidebar.tag_search")}
                autoFocus
                className="w-full h-7 rounded-lg border border-outline-variant/25 bg-surface-container-low pl-7 pr-2 text-[11px] text-on-surface placeholder:text-on-surface-variant/35 focus:outline-none focus:border-primary/40"
              />
            </div>
          </div>

          <div className="max-h-64 overflow-y-auto p-1.5" role="listbox" aria-multiselectable="true">
            {visibleTags.length === 0 && (
              <p className="px-2 py-5 text-center text-[11px] text-on-surface-variant/45">
                {t("sidebar.tag_no_match")}
              </p>
            )}
            {visibleTags.map((tag) => {
              const active = selected.has(tag.name);
              return (
                <button
                  key={tag.name}
                  onClick={() => onToggle(tag.name)}
                  role="option"
                  aria-selected={active}
                  className={`w-full flex items-center gap-2 rounded-lg px-2 py-1.5 text-left transition-colors ${
                    active
                      ? "bg-primary/8 text-primary"
                      : "text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
                  }`}
                >
                  <span
                    className={`w-3.5 h-3.5 rounded border flex items-center justify-center flex-shrink-0 ${
                      active ? "border-primary bg-primary text-on-primary" : "border-outline-variant/40"
                    }`}
                  >
                    {active && <Check size={9} strokeWidth={2.5} />}
                  </span>
                  <span className="flex-1 min-w-0 truncate text-[11px] font-medium">#{tag.name}</span>
                  <span className="text-[9px] tabular-nums text-on-surface-variant/40">{tag.count}</span>
                </button>
              );
            })}
          </div>

          {selected.size > 0 && (
            <div className="p-1.5 border-t border-outline-variant/20">
              <button
                onClick={clearSelected}
                className="w-full rounded-lg px-2 py-1.5 text-[10px] text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface transition-colors"
              >
                {t("sidebar.tag_clear")}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
