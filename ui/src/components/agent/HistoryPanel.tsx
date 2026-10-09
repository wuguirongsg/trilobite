import { Archive, FolderKanban, MessageCircle, Pencil, Square, Trash2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import { useAgentStore } from "../../stores/agentStore";
import { useProjectAgentStore } from "../../stores/projectAgentStore";
import { afterDeleteConversation, openConversation } from "./conversationActions";
import { stopConversationRun } from "./chatRunClient";
import { activeConvs, archiveConv, deleteConv, fmtDate, getConvIndexSync, loadConvMessages, makeWelcomeMsg, refreshConvIndex, updateConvTitle } from "./convStorage";
import type { ConvMeta } from "./types";

/**
 * 对话标题（REQ-81）：默认单行省略号；标题被裁掉时，鼠标划过向左滚动一次。
 * 位移量渲染后测量（面板拖宽、窗口变化都会重算），放得下就不动。
 */
function MarqueeTitle({ text }: { text: string }) {
  const boxRef = useRef<HTMLSpanElement>(null);
  const [shift, setShift] = useState(0);

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const measure = () => setShift(Math.max(0, Math.round(el.scrollWidth - el.clientWidth)));
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [text]);

  const duration = Math.max(1400, Math.min(6000, shift * 40));

  return (
    <span ref={boxRef} className="tlb-marquee-box min-w-0 flex-1 overflow-hidden truncate">
      <span
        className="tlb-marquee inline-block whitespace-nowrap"
        style={{ "--marquee-shift": `-${shift}px`, "--marquee-duration": `${duration}ms` } as React.CSSProperties}
      >
        {text}
      </span>
    </span>
  );
}

export function HistoryPanel() {
  const t = useT();
  const currentId = useAgentStore((s) => s.selectedConversationId);
  const runsById = useAgentStore((s) => s.runsById);
  const activeRunByConversation = useAgentStore((s) => s.activeRunByConversation);
  const navigationProjectId = useProjectAgentStore((s) => s.navigation?.projectId ?? null);
  const preferProjectId = navigationProjectId;
  const [index, setIndex] = useState<ConvMeta[]>(() => getConvIndexSync());
  const [projectTitles, setProjectTitles] = useState<Record<string, string>>({});

  useEffect(() => {
    let alive = true;
    const apply = (list: ConvMeta[]) => {
      if (alive) setIndex(list);
    };
    const onChanged = () => apply(getConvIndexSync());
    window.addEventListener("tlb:conv-index-changed", onChanged);
    void refreshConvIndex().then(apply);
    return () => {
      alive = false;
      window.removeEventListener("tlb:conv-index-changed", onChanged);
    };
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
    // 已归档会话不再出现在活跃列表；归档管理在「设置 → 已归档对话」。
    const visible = activeConvs(index);
    if (!preferProjectId) return visible;
    return [...visible].sort((a, b) => {
      const aMatch = a.projectBinding?.projectId === preferProjectId ? 0 : 1;
      const bMatch = b.projectBinding?.projectId === preferProjectId ? 0 : 1;
      if (aMatch !== bMatch) return aMatch - bMatch;
      return b.updatedAt - a.updatedAt;
    });
  }, [index, preferProjectId]);

  function handleDelete(e: React.MouseEvent, id: string) {
    e.stopPropagation();
    void deleteConv(id);
    afterDeleteConversation(id, t);
  }

  function handleArchive(e: React.MouseEvent, id: string) {
    e.stopPropagation();
    // 归档后该会话从活跃列表消失；若正是当前会话，按删除后的既有语义切到一个新会话。
    void archiveConv(id).then(() => afterDeleteConversation(id, t));
  }

  function handleRename(e: React.MouseEvent, conv: ConvMeta) {
    e.stopPropagation();
    const title = window.prompt("重命名对话", conv.title)?.trim();
    if (title) void updateConvTitle(conv.id, title);
  }

  async function handleSelect(conv: ConvMeta) {
    const msgs = await loadConvMessages(conv.id);
    await openConversation(t, conv.id, msgs.length > 0 ? msgs : [makeWelcomeMsg(t)]);
  }

  return (
    <div className="px-1.5 pb-2">
      {index.length === 0 && (
        <div className="px-2 py-6 text-center text-xs text-on-surface-variant/45">
          {t("agent.no_history")}
        </div>
      )}
      {sortedIndex.map((conv) => {
        const isCurrent = conv.id === currentId;
        const projectId = conv.projectBinding?.projectId;
        const bound = Boolean(projectId);
        const runId = activeRunByConversation[conv.id];
        const runStatus = runId ? runsById[runId]?.status : undefined;
        const badge =
          (projectId && projectTitles[projectId]) ||
          (bound ? t("agent.project_scope") : null);
        return (
          <div
            key={conv.id}
            className={`group/conv relative flex items-center gap-1.5 rounded-md px-1.5 py-1 text-sm ${
              isCurrent
                ? "bg-primary-container text-primary font-medium"
                : "text-on-surface hover:bg-surface-container"
            }`}
          >
            <button
              type="button"
              className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
              onClick={() => { void handleSelect(conv); }}
            >
              {bound ? (
                <FolderKanban size={14} className="flex-shrink-0 opacity-70" />
              ) : (
                <MessageCircle size={14} className="flex-shrink-0 opacity-70" />
              )}
              <MarqueeTitle text={conv.title} />
              {badge && (
                <span className="max-w-[4.5rem] truncate text-[10px] text-primary font-medium leading-tight shrink-0">
                  {badge}
                </span>
              )}
              {conv.compressed && (
                <span className="text-[10px] text-tertiary font-medium leading-tight shrink-0">
                  {t("agent.history_compressed")}
                </span>
              )}
              {runStatus && (
                <span
                  className={`shrink-0 rounded px-1 py-0.5 text-[10px] font-semibold leading-tight ${
                    runStatus === "awaiting_auth"
                      ? "bg-warning/15 text-warning"
                      : runStatus === "queued"
                        ? "bg-on-surface-variant/15 text-on-surface-variant"
                        : "bg-primary/15 text-primary"
                  }`}
                >
                  {runStatus === "running" ? "RUN" : runStatus === "queued" ? "QUEUE" : "AUTH"}
                </span>
              )}
              <span className="shrink-0 text-[11px] text-on-surface-variant">
                {fmtDate(conv.updatedAt, t)}
              </span>
            </button>
            {runStatus && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  stopConversationRun(conv.id);
                }}
                className="p-0.5 rounded hover:bg-surface-container-high hover:text-error text-on-surface-variant transition-all flex-shrink-0"
                title="停止"
              >
                <Square size={10} fill="currentColor" strokeWidth={0} />
              </button>
            )}
            {/* 操作按钮不占位：鼠标划过时整体浮在行上，标题与时间不再被挤压（REQ-81）。 */}
            <div
              className={`pointer-events-none absolute top-1/2 z-10 flex -translate-y-1/2 items-center gap-0.5 rounded-md border border-outline-variant bg-surface-container-high px-0.5 py-0.5 opacity-0 shadow-sm transition-opacity group-hover/conv:pointer-events-auto group-hover/conv:opacity-100 ${
                runStatus ? "right-7" : "right-0.5"
              }`}
            >
              <button
                type="button"
                onClick={(e) => handleRename(e, conv)}
                className="p-0.5 rounded hover:bg-surface-container-highest hover:text-primary text-on-surface-variant transition-colors"
                title="重命名对话"
              >
                <Pencil size={12} />
              </button>
              <button
                type="button"
                onClick={(e) => handleArchive(e, conv.id)}
                className="p-0.5 rounded hover:bg-surface-container-highest hover:text-primary text-on-surface-variant transition-colors"
                title={t("agent.archive_conv")}
              >
                <Archive size={12} />
              </button>
              <button
                type="button"
                onClick={(e) => handleDelete(e, conv.id)}
                className="p-0.5 rounded hover:bg-surface-container-highest hover:text-error text-on-surface-variant transition-colors"
                title={t("agent.delete_conv")}
              >
                <Trash2 size={12} />
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
