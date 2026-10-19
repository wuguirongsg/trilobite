import { useEffect, useState } from "react";
import { ChevronRight, FileText, Folder, Search } from "lucide-react";
import { api } from "../../lib/tauri";
import { currentConversationProjectId } from "../../lib/workspaceProject";
import type { WorkspaceEntry } from "../../types";
import { useT } from "../../i18n";

interface FileMentionPickerProps {
  onSelect: (file: { path: string; title: string }) => void;
  onClose: () => void;
  className?: string;
}

const DEFAULT_CLASS =
  "absolute bottom-full left-0 mb-2 w-72 max-h-80 bg-surface-container-lowest border border-outline-variant/30 rounded-xl shadow-lg flex flex-col z-50";

export function FileMentionPicker({ onSelect, onClose, className }: FileMentionPickerProps) {
  const t = useT();
  const [query, setQuery] = useState("");
  const [childrenByDir, setChildrenByDir] = useState<Record<string, WorkspaceEntry[]>>({});
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [hits, setHits] = useState<WorkspaceEntry[]>([]);
  const [searching, setSearching] = useState(false);

  async function loadDir(path: string) {
    // REQ-63：@ 引用列的是「当前选中对话的绑定项目」的根；未绑定不回落到别的项目。
    const projectId = currentConversationProjectId();
    if (!projectId) {
      setChildrenByDir((prev) => ({ ...prev, [path]: [] }));
      return;
    }
    try {
      const entries = await api.listWorkspaceDir(path || undefined, projectId);
      setChildrenByDir((prev) => ({ ...prev, [path]: entries }));
    } catch {
      setChildrenByDir((prev) => ({ ...prev, [path]: [] }));
    }
  }

  useEffect(() => {
    void loadDir("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const q = query.trim();
    const projectId = currentConversationProjectId();
    setHits([]);
    if (!q || !projectId) {
      setSearching(false);
      return;
    }
    setSearching(true);
    let active = true;
    const timer = setTimeout(() => {
      api
        .searchWorkspaceFiles(q, projectId, 30)
        .then((result) => {
          if (active) setHits(result);
        })
        .catch(() => {
          if (active) setHits([]);
        })
        .finally(() => {
          if (active) setSearching(false);
        });
    }, 180);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [query]);

  const toggleFolder = (path: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(path)) {
        next.delete(path);
      } else {
        next.add(path);
        void loadDir(path);
      }
      return next;
    });
  };

  const root = childrenByDir[""] ?? [];

  return (
    <div className={className || DEFAULT_CLASS}>
      <div className="flex items-center gap-2 px-3 py-2 border-b border-outline-variant/20">
        <Search size={14} className="text-on-surface-variant/40" />
        <input
          autoFocus
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("agent.mention_search")}
          className="flex-1 bg-transparent text-sm text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none"
        />
      </div>
      <div className="flex-1 overflow-y-auto p-2">
        {query.trim() ? (
          searching && hits.length === 0 ? (
            <div className="text-xs text-on-surface-variant/40 text-center py-4">…</div>
          ) : hits.length === 0 ? (
            <div className="text-xs text-on-surface-variant/40 text-center py-4">{t("agent.mention_empty")}</div>
          ) : (
            hits.map((hit) => (
              <button
                key={hit.relativePath}
                onClick={() => {
                  onSelect({ path: hit.relativePath, title: hit.name });
                  onClose();
                }}
                title={hit.relativePath}
                className="w-full flex items-center gap-1.5 px-2 py-1.5 text-xs text-on-surface hover:bg-primary/10 hover:text-primary rounded-md"
              >
                <FileText size={12} className="flex-shrink-0" />
                <span className="truncate">{hit.relativePath}</span>
              </button>
            ))
          )
        ) : root.length === 0 ? (
          <div className="text-xs text-on-surface-variant/40 text-center py-4">{t("agent.mention_empty")}</div>
        ) : (
          root.map((entry) => (
            <TreeItem
              key={entry.relativePath}
              entry={entry}
              depth={0}
              expanded={expanded}
              childrenByDir={childrenByDir}
              onToggle={toggleFolder}
              onSelect={(file) => {
                onSelect(file);
                onClose();
              }}
            />
          ))
        )}
      </div>
    </div>
  );
}

function TreeItem({
  entry,
  depth,
  expanded,
  childrenByDir,
  onToggle,
  onSelect,
}: {
  entry: WorkspaceEntry;
  depth: number;
  expanded: Set<string>;
  childrenByDir: Record<string, WorkspaceEntry[]>;
  onToggle: (path: string) => void;
  onSelect: (file: { path: string; title: string }) => void;
}) {
  const pad = { paddingLeft: `${8 + depth * 14}px` };

  if (entry.kind === "dir") {
    const isOpen = expanded.has(entry.relativePath);
    return (
      <div>
        <button
          onClick={() => onToggle(entry.relativePath)}
          style={pad}
          className="w-full flex items-center gap-1.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container rounded-md"
        >
          <ChevronRight size={12} className={`transition-transform ${isOpen ? "rotate-90" : ""}`} />
          <Folder size={12} />
          <span className="truncate">{entry.name}</span>
        </button>
        {isOpen && (
          <div>
            {(childrenByDir[entry.relativePath] ?? []).map((child) => (
              <TreeItem
                key={child.relativePath}
                entry={child}
                depth={depth + 1}
                expanded={expanded}
                childrenByDir={childrenByDir}
                onToggle={onToggle}
                onSelect={onSelect}
              />
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <button
      onClick={() => onSelect({ path: entry.relativePath, title: entry.name })}
      style={pad}
      title={entry.relativePath}
      className="w-full flex items-center gap-1.5 py-1.5 text-xs text-on-surface hover:bg-primary/10 hover:text-primary rounded-md"
    >
      <FileText size={12} className="flex-shrink-0" />
      <span className="truncate">{entry.name}</span>
    </button>
  );
}
