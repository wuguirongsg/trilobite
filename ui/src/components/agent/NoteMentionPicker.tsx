import { useMemo, useState } from "react";
import { ChevronRight, FileText, Folder, Search } from "lucide-react";
import { buildTree } from "../sidebar/buildTree";
import type { TreeNode, TreeNote } from "../sidebar/types";
import type { NoteMetadata } from "../../types";
import { useT } from "../../i18n";

interface NoteMentionPickerProps {
  notes: NoteMetadata[];
  onSelect: (note: NoteMetadata) => void;
  onClose: () => void;
  className?: string;
}

export function NoteMentionPicker({ notes, onSelect, onClose, className }: NoteMentionPickerProps) {
  const t = useT();
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const filteredNotes = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return notes;
    return notes.filter((n) => n.title.toLowerCase().includes(q) || n.id.toLowerCase().includes(q));
  }, [notes, query]);

  const tree = useMemo(() => buildTree(filteredNotes), [filteredNotes]);

  const toggleFolder = (path: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  return (
    <div className={className || "absolute bottom-full left-0 mb-2 w-72 max-h-80 bg-surface-container-lowest border border-outline-variant/30 rounded-xl shadow-lg flex flex-col z-50"}>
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
        {tree.length === 0 ? (
          <div className="text-xs text-on-surface-variant/40 text-center py-4">{t("agent.mention_empty")}</div>
        ) : (
          tree.map((node, i) => (
            <TreeNodeItem
              key={i}
              node={node}
              depth={0}
              expanded={expanded}
              onToggle={toggleFolder}
              onSelectNote={(note) => {
                onSelect(note);
                onClose();
              }}
            />
          ))
        )}
      </div>
    </div>
  );
}

function TreeNodeItem({
  node,
  depth,
  expanded,
  onToggle,
  onSelectNote,
}: {
  node: TreeNode;
  depth: number;
  expanded: Set<string>;
  onToggle: (path: string) => void;
  onSelectNote: (note: NoteMetadata) => void;
}) {
  const pad = { paddingLeft: `${8 + depth * 14}px` };

  if (node.kind === "folder") {
    const isOpen = expanded.has(node.path);
    return (
      <div>
        <button
          onClick={() => onToggle(node.path)}
          style={pad}
          className="w-full flex items-center gap-1.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container rounded-md"
        >
          <ChevronRight size={12} className={`transition-transform ${isOpen ? "rotate-90" : ""}`} />
          <Folder size={12} />
          <span className="truncate">{node.name}</span>
        </button>
        {isOpen && (
          <div>
            {node.children.map((child, i) => (
              <TreeNodeItem
                key={i}
                node={child}
                depth={depth + 1}
                expanded={expanded}
                onToggle={onToggle}
                onSelectNote={onSelectNote}
              />
            ))}
          </div>
        )}
      </div>
    );
  }

  const note = (node as TreeNote).note;
  return (
    <button
      onClick={() => onSelectNote(note)}
      style={pad}
      className="w-full flex items-center gap-1.5 py-1.5 text-xs text-on-surface hover:bg-primary/10 hover:text-primary rounded-md"
      title={note.id}
    >
      <FileText size={12} />
      <span className="truncate">{note.title || note.id}</span>
    </button>
  );
}
