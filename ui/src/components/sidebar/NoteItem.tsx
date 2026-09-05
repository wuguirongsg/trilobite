import { Lock, PenLine, Trash2 } from "lucide-react";
import { useState } from "react";
import { useT } from "../../i18n";
import { HistoryListItem } from "../common/HistoryListItem";
import type { GitFileStatus, NoteColor, NoteMetadata } from "../../types";

const COLOR_HEX: Record<NoteColor, string> = {
  red:    "#C4614A",
  orange: "#D0844A",
  yellow: "#C2A840",
  green:  "#7A8C3A",
  cyan:   "#3D8A7A",
  blue:   "#5B7DA8",
  purple: "#7B6A9A",
  gray:   "#9A8070",
};

function GitFileBadge({ status }: { status?: GitFileStatus }) {
  const t = useT();
  if (!status) return null;

  const dotClass =
    status.status === "added"
      ? "bg-primary"
      : status.status === "modified"
        ? "bg-secondary"
        : status.status === "deleted"
          ? "bg-red-400"
          : "bg-on-surface-variant/50";

  const title =
    status.status === "added"
      ? t("sidebar.git_untracked")
      : status.status === "modified"
        ? t("sidebar.git_modified")
        : status.status === "deleted"
          ? t("sidebar.git_deleted")
          : t("sidebar.git_staged");

  return (
    <span
      className={`h-1.5 w-1.5 rounded-full flex-shrink-0 ${dotClass}`}
      title={title}
    />
  );
}

function formatShortTime(isoStr: string): string {
  const diff = Date.now() - new Date(isoStr).getTime();
  const mins = Math.floor(diff / 60_000);
  if (mins < 1) return "刚刚";
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}mo`;
  return `${Math.floor(months / 12)}y`;
}

export function NoteItem({
  note,
  active,
  depth,
  gitStatus,
  onClick,
  onDelete,
  onTagClick,
  onContextMenu,
}: {
  note: NoteMetadata;
  active: boolean;
  depth: number;
  gitStatus?: GitFileStatus;
  onClick: () => void;
  onDelete: (id: string) => void;
  onTagClick?: (tag: string) => void;
  onContextMenu?: (noteId: string, x: number, y: number, noteTitle: string) => void;
}) {
  const t = useT();
  const [hovered, setHovered] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const colorHex = note.color ? COLOR_HEX[note.color] : undefined;

  const handleDeleteClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    setConfirming(true);
  };

  const handleConfirm = (e: React.MouseEvent) => {
    e.stopPropagation();
    setConfirming(false);
    onDelete(note.id);
  };

  const handleCancel = (e: React.MouseEvent) => {
    e.stopPropagation();
    setConfirming(false);
  };

  const noteMeta = (
    <>
      {note.note_type === "handwriting" && (
        <PenLine
          size={11}
          style={{ color: "var(--inknode-note-meta)" }}
          aria-label="手写笔记"
        />
      )}
      {note.encrypted && (
        <Lock
          size={11}
          style={{ color: "var(--inknode-note-meta)" }}
          aria-label="已加密"
        />
      )}
      {note.updated_at && (
        <span style={{ color: "var(--inknode-note-meta)" }}>
          {formatShortTime(note.updated_at)}
        </span>
      )}
      {gitStatus && <GitFileBadge status={gitStatus} />}
    </>
  );

  return (
    <>
      {confirming ? (
        <div
          style={{ paddingLeft: `${10 + depth * 14}px` }}
          className="flex items-center w-full py-2 pr-2 gap-1.5 rounded-lg bg-red-50 dark:bg-red-950/30 shadow-[2px_-2px_5px_rgba(24,24,22,0.10)] dark:shadow-[2px_-2px_6px_rgba(0,0,0,0.28)]"
        >
          <Trash2 size={11} className="text-red-400 flex-shrink-0" />
          <span className="text-[11px] text-red-600 flex-1 truncate">
            {t("sidebar.delete_note_confirm")}
          </span>
          <button
            onClick={handleConfirm}
            className="px-2 py-0.5 text-[10px] rounded-md bg-red-500 text-white hover:bg-red-600 flex-shrink-0 font-medium"
          >
            {t("sidebar.delete")}
          </button>
          <button
            onClick={handleCancel}
            className="px-2 py-0.5 text-[10px] rounded-md bg-surface-container text-on-surface-variant hover:bg-outline-variant/20 flex-shrink-0"
          >
            {t("sidebar.delete_cancel")}
          </button>
        </div>
      ) : (
        <HistoryListItem
          title={note.title || t("sidebar.untitled_note")}
          active={active}
          depth={depth}
          colorHex={colorHex}
          meta={noteMeta}
          titleLines={2}
          summary={note.summary && !note.encrypted ? note.summary : undefined}
          tags={note.tags.slice(0, 3).map((tag) => ({
            label: tag,
            onClick: (e) => { e.stopPropagation(); onTagClick?.(tag); },
          }))}
          onMouseEnter={() => setHovered(true)}
          onMouseLeave={() => { setHovered(false); setConfirming(false); }}
          onContextMenu={(e) => {
            e.preventDefault();
            e.stopPropagation();
            onContextMenu?.(note.id, e.clientX, e.clientY, note.title);
          }}
          onClick={onClick}
          dataNoteId={note.id}
          dataNoteTitle={note.title || "无标题"}
          action={hovered ? (
            <button
              onClick={handleDeleteClick}
              className="p-1 rounded-md hover:bg-red-100 dark:hover:bg-red-950/40 text-on-surface-variant/25 hover:text-red-500 transition-colors"
              title={t("sidebar.delete_note")}
            >
              <Trash2 size={11} />
            </button>
          ) : null}
        />
      )}
    </>
  );
}
