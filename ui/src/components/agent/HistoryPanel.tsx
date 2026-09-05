import { Clock3, FolderKanban, MessageCircle, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import { useProjectAgentStore } from "../../stores/projectAgentStore";
import { HistoryListItem } from "../common/HistoryListItem";
import { deleteConv, fmtDate, getConvIndexSync, loadConvMessages, makeWelcomeMsg } from "./convStorage";
import type { ConvMeta, Message } from "./types";

// ── 历史对话面板 ──────────────────────────────────────────────

export function HistoryPanel({
  currentId,
  onSelect,
  onDelete,
  onClose,
}: {
  currentId: string;
  onSelect: (id: string, messages: Message[]) => void;
  onDelete: (id: string) => void;
  onClose: () => void;
}) {
  const t = useT();
  const navigationProjectId = useProjectAgentStore((s) => s.navigation?.projectId ?? null);
  const scopeProjectId = useProjectAgentStore((s) => s.scope?.projectId ?? null);
  const preferProjectId = navigationProjectId ?? scopeProjectId;
  const [index, setIndex] = useState<ConvMeta[]>(() => getConvIndexSync());
  const [projectTitles, setProjectTitles] = useState<Record<string, string>>({});

  useEffect(() => {
    const refresh = () => setIndex(getConvIndexSync());
    window.addEventListener("inknote:conv-index-changed", refresh);
    return () => window.removeEventListener("inknote:conv-index-changed", refresh);
  }, []);

  useEffect(() => {
    let alive = true;
    void api
      .listProjects()
      .then((list) => {
        if (!alive) return;
        const map: Record<string, string> = {};
        for (const p of list) map[p.id] = p.title;
        setProjectTitles(map);
      })
      .catch(() => {
        if (alive) setProjectTitles({});
      });
    return () => {
      alive = false;
    };
  }, []);

  const sortedIndex = useMemo(() => {
    if (!preferProjectId) return index;
    return [...index].sort((a, b) => {
      const aMatch = a.projectBinding?.projectId === preferProjectId ? 0 : 1;
      const bMatch = b.projectBinding?.projectId === preferProjectId ? 0 : 1;
      if (aMatch !== bMatch) return aMatch - bMatch;
      return b.updatedAt - a.updatedAt;
    });
  }, [index, preferProjectId]);

  function handleDelete(e: React.MouseEvent, id: string) {
    e.stopPropagation();
    void deleteConv(id);
    onDelete(id);
  }

  async function handleSelect(conv: ConvMeta) {
    const msgs = await loadConvMessages(conv.id);
    onSelect(conv.id, msgs.length > 0 ? msgs : [makeWelcomeMsg(t)]);
  }

  return (
    <div className="absolute inset-0 z-10 flex flex-col bg-surface-container-low">
      <div className="mx-auto flex h-full w-full max-w-[620px] flex-col px-3 py-4">
        {/* 面板 Header */}
        <div className="mb-3 flex flex-shrink-0 items-center justify-between">
          <div className="flex items-center gap-2 min-w-0">
            <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-surface-container-lowest text-primary shadow-sm">
              <Clock3 size={14} />
            </span>
            <span className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/70">
              {t("agent.history")}
            </span>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-surface-container text-on-surface-variant/50 hover:text-on-surface transition-colors"
          >
            <X size={14} />
          </button>
        </div>

        {/* 对话列表 */}
        <div className="flex-1 overflow-y-auto pr-1 space-y-2">
          {index.length === 0 && (
            <div className="flex min-h-[160px] flex-col items-center justify-center rounded-xl border border-dashed border-outline-variant/25 bg-surface-container-lowest/60 px-6 text-center">
              <MessageCircle size={22} className="mb-2 text-on-surface-variant/25" />
              <div className="text-xs text-on-surface-variant/45">
                {t("agent.no_history")}
              </div>
            </div>
          )}
          {sortedIndex.map((conv) => {
            const isCurrent = conv.id === currentId;
            const projectId = conv.projectBinding?.projectId;
            const bound = Boolean(projectId);
            const badge =
              (projectId && projectTitles[projectId]) ||
              (bound ? t("agent.project_scope") : null);
            return (
              <HistoryListItem
                key={conv.id}
                title={conv.title}
                active={isCurrent}
                leading={bound ? <FolderKanban size={13} /> : <MessageCircle size={13} />}
                meta={
                  <span className="flex items-center gap-1.5">
                    {badge && (
                      <span className="max-w-[9rem] truncate text-[9px] px-1 py-px rounded bg-primary/10 text-primary/70 font-medium leading-tight shrink-0">
                        {badge}
                      </span>
                    )}
                    {conv.compressed && (
                      <span className="text-[9px] px-1 py-px rounded bg-tertiary/10 text-tertiary/60 font-medium leading-tight shrink-0">
                        {t("agent.history_compressed")}
                      </span>
                    )}
                    {fmtDate(conv.updatedAt, t)}
                  </span>
                }
                titleClassName={isCurrent ? "font-semibold text-primary" : "font-medium text-on-surface/90"}
                onClick={() => { void handleSelect(conv); }}
                action={(
                  <button
                    onClick={(e) => handleDelete(e, conv.id)}
                    className="opacity-0 group-hover/history-list-item:opacity-100 p-1 rounded-md hover:bg-error/10 hover:text-error text-on-surface-variant/35 transition-all"
                    title={t("agent.delete_conv")}
                  >
                    <Trash2 size={11} />
                  </button>
                )}
              />
            );
          })}
        </div>
      </div>
    </div>
  );
}
