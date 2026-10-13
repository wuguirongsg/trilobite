import { Archive, ChevronDown, ChevronRight, FolderKanban, MessageCircle, Pencil, Square, Trash2 } from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import { useAgentStore } from "../../stores/agentStore";
import { ConfirmDialog } from "../ConfirmDialog";
import { TextInputDialog } from "../TextInputDialog";
import { useProjectAgentStore } from "../../stores/projectAgentStore";
import { afterDeleteConversation, openConversation } from "./conversationActions";
import { stopConversationRun } from "./chatRunClient";
import { activeConvs, archiveConv, deleteConv, fmtTooltipTime, getConvIndexSync, loadConvMessages, makeWelcomeMsg, refreshConvIndex, updateConvTitle } from "./convStorage";
import type { ConvMeta } from "./types";

/** 已折叠的项目分组记忆键（REQ-82）：只存 id，重开面板仍保持折叠。 */
const COLLAPSED_GROUPS_KEY = "tlb:agent:history:collapsed-projects";

/** 项目分组默认只铺开近期多少条，其余折在「更多」入口后（REQ-82）。 */
export const GROUP_PREVIEW_LIMIT = 5;

/** 读取已折叠的项目分组 id；localStorage 不可用或数据损坏时按全部展开处理。 */
export function readCollapsedGroups(): Set<string> {
  try {
    const raw = localStorage.getItem(COLLAPSED_GROUPS_KEY);
    if (!raw) return new Set();
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return new Set();
    return new Set(parsed.filter((v): v is string => typeof v === "string"));
  } catch {
    return new Set();
  }
}

/** 切换单个项目分组的折叠状态并落盘，返回新集合（落盘失败只影响记忆，不影响本次折叠）。 */
export function toggleCollapsedGroup(prev: Set<string>, projectId: string): Set<string> {
  const next = new Set(prev);
  if (next.has(projectId)) next.delete(projectId);
  else next.add(projectId);
  try {
    localStorage.setItem(COLLAPSED_GROUPS_KEY, JSON.stringify([...next]));
  } catch {
    // 隐私模式 / 配额不足：忽略
  }
  return next;
}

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

/**
 * 分组标题（REQ-82）：对话列表分「未绑定项目」与各「项目」两段。
 * 标题字号与图标比行内文字放大一号、并用主题色标注，让分组层次一眼可辨；
 * 传了 onToggle 的项目分组可点击折叠（未绑定段固定展开）。
 */
function GroupHeader({
  label,
  icon,
  collapsed,
  onToggle,
}: {
  label: string;
  icon?: ReactNode;
  collapsed?: boolean;
  onToggle?: () => void;
}) {
  const content = (
    <>
      {onToggle &&
        (collapsed ? (
          <ChevronRight size={14} className="flex-shrink-0" />
        ) : (
          <ChevronDown size={14} className="flex-shrink-0" />
        ))}
      {icon}
      <span className="truncate">{label}</span>
    </>
  );

  const className =
    "flex w-full items-center gap-1.5 rounded-md px-2.5 pb-1 pt-3 text-[12px] font-semibold tracking-wide text-primary";

  if (!onToggle) return <div className={className}>{content}</div>;

  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={!collapsed}
      className={`${className} transition-colors hover:bg-primary/5`}
    >
      {content}
    </button>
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
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(() => readCollapsedGroups());
  /** 已点开「更多」、铺开全部会话的项目分组（只影响本次面板，不做跨重开记忆）。 */
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(new Set());
  /** 重命名/删除走应用内对话框：window.prompt 在 Tauri WebView 不可用，删除也需二次确认。 */
  const [renameTarget, setRenameTarget] = useState<ConvMeta | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<ConvMeta | null>(null);
  const [dialogBusy, setDialogBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    const apply = (list: ConvMeta[]) => {
      // 复制成新数组再入库：缓存被就地修改时引用不变，React 会跳过重渲染（归档后不刷新）。
      if (alive) setIndex([...list]);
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

  /**
   * 两段式分组（REQ-82）：
   * ① 上段＝未绑定项目的活跃对话，按 updatedAt 倒序（纯时间序）；
   * ② 下段＝按 projectId 分组，组内按 updatedAt 倒序，组间按组内最近 updatedAt 倒序。
   * 已归档会话不进任何一段（归档管理在「设置 → 已归档对话」）。
   * 正在浏览的项目分组置顶，保留原「项目对话优先」的可观察行为。
   */
  const { unbound, projectGroups, activeTotal } = useMemo(() => {
    const visible = activeConvs(index);
    const sorted = [...visible].sort((a, b) => b.updatedAt - a.updatedAt);
    const unboundConvs: ConvMeta[] = [];
    const byProject = new Map<string, ConvMeta[]>();

    for (const conv of sorted) {
      const projectId = conv.projectBinding?.projectId;
      if (!projectId) {
        unboundConvs.push(conv);
        continue;
      }
      const list = byProject.get(projectId);
      if (list) list.push(conv);
      else byProject.set(projectId, [conv]);
    }

    const groups = [...byProject.entries()].map(([projectId, convs]) => ({
      projectId,
      convs,
      latest: convs.reduce((max, conv) => Math.max(max, conv.updatedAt), 0),
    }));
    groups.sort((a, b) => {
      const aMatch = a.projectId === preferProjectId ? 0 : 1;
      const bMatch = b.projectId === preferProjectId ? 0 : 1;
      if (aMatch !== bMatch) return aMatch - bMatch;
      return b.latest - a.latest;
    });

    return { unbound: unboundConvs, projectGroups: groups, activeTotal: sorted.length };
  }, [index, preferProjectId]);

  function handleToggleGroup(projectId: string) {
    setCollapsedGroups((prev) => toggleCollapsedGroup(prev, projectId));
  }

  /** 项目分组的「更多 / 收起」：只在当前面板内切换是否铺开该组全部会话。 */
  function handleToggleGroupMore(projectId: string) {
    setExpandedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(projectId)) next.delete(projectId);
      else next.add(projectId);
      return next;
    });
  }

  function handleDelete(e: React.MouseEvent, conv: ConvMeta) {
    e.stopPropagation();
    // 删除不可恢复：先弹二次确认，确认后再执行。
    setDeleteTarget(conv);
  }

  function handleArchive(e: React.MouseEvent, id: string) {
    e.stopPropagation();
    // 归档后该会话从活跃列表消失；若正是当前会话，按删除后的既有语义切到一个新会话。
    void archiveConv(id).then(() => afterDeleteConversation(id, t));
  }

  function handleRename(e: React.MouseEvent, conv: ConvMeta) {
    e.stopPropagation();
    // 应用内对话框：window.prompt 在 Tauri WebView 返回 null，点击会毫无反应。
    setRenameValue(conv.title);
    setRenameTarget(conv);
  }

  async function submitRename() {
    if (!renameTarget || dialogBusy) return;
    const title = renameValue.trim();
    if (!title || title === renameTarget.title) {
      setRenameTarget(null);
      return;
    }
    setDialogBusy(true);
    try {
      await updateConvTitle(renameTarget.id, title);
    } finally {
      setDialogBusy(false);
      setRenameTarget(null);
    }
  }

  async function confirmDelete() {
    if (!deleteTarget || dialogBusy) return;
    const id = deleteTarget.id;
    setDialogBusy(true);
    try {
      await deleteConv(id);
      afterDeleteConversation(id, t);
    } finally {
      setDialogBusy(false);
      setDeleteTarget(null);
    }
  }

  async function handleSelect(conv: ConvMeta) {
    const msgs = await loadConvMessages(conv.id);
    await openConversation(t, conv.id, msgs.length > 0 ? msgs : [makeWelcomeMsg(t)]);
  }

  function renderRow(conv: ConvMeta) {
    const isCurrent = conv.id === currentId;
    const runId = activeRunByConversation[conv.id];
    const runStatus = runId ? runsById[runId]?.status : undefined;
    return (
      <div
        key={conv.id}
        className={`tlb-conv-row group/conv relative flex items-center gap-1.5 rounded-md py-1 pr-1.5 ${
          isCurrent
            ? "bg-primary-container text-primary font-medium"
            : "text-on-surface hover:bg-surface-container"
        }`}
      >
        <button
          type="button"
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
          title={fmtTooltipTime(conv.updatedAt)}
          onClick={() => { void handleSelect(conv); }}
        >
          <MarqueeTitle text={conv.title} />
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
        {/* 操作按钮不占位：鼠标划过时整体浮在行上，标题不再被挤压（REQ-81）。 */}
        <div
          className={`pointer-events-none absolute top-1/2 z-10 flex -translate-y-1/2 items-center gap-0.5 rounded-md border border-outline-variant bg-surface-container-high px-0.5 py-0.5 opacity-0 shadow-sm transition-opacity group-hover/conv:pointer-events-auto group-hover/conv:opacity-100 ${
            runStatus ? "right-7" : "right-0.5"
          }`}
        >
          <button
            type="button"
            onClick={(e) => handleRename(e, conv)}
            className="p-0.5 rounded hover:bg-surface-container-highest hover:text-primary text-on-surface-variant transition-colors"
            title={t("agent.rename_conv")}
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
            onClick={(e) => handleDelete(e, conv)}
            className="p-0.5 rounded hover:bg-surface-container-highest hover:text-error text-on-surface-variant transition-colors"
            title={t("agent.delete_conv")}
          >
            <Trash2 size={12} />
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="px-1.5 pb-2">
      {activeTotal === 0 && (
        <div className="px-2 py-6 text-center text-xs text-on-surface-variant/45">
          {t("agent.no_history")}
        </div>
      )}

      {unbound.length > 0 && (
        <section>
          <GroupHeader
            label={t("agent.history_unbound")}
            icon={<MessageCircle size={14} className="flex-shrink-0" />}
          />
          {unbound.map(renderRow)}
        </section>
      )}

      {projectGroups.map((group) => {
        const collapsed = collapsedGroups.has(group.projectId);
        const showAll = expandedGroups.has(group.projectId);
        // 默认只铺近期 GROUP_PREVIEW_LIMIT 条（组内已按 updatedAt 倒序），其余折在「更多」后。
        const rows = showAll ? group.convs : group.convs.slice(0, GROUP_PREVIEW_LIMIT);
        const hiddenCount = group.convs.length - rows.length;
        return (
          <section key={group.projectId}>
            <GroupHeader
              label={projectTitles[group.projectId] ?? t("agent.project_scope")}
              icon={<FolderKanban size={14} className="flex-shrink-0" />}
              collapsed={collapsed}
              onToggle={() => handleToggleGroup(group.projectId)}
            />
            {!collapsed && (
              <>
                {rows.map(renderRow)}
                {group.convs.length > GROUP_PREVIEW_LIMIT && (
                  <button
                    type="button"
                    onClick={() => handleToggleGroupMore(group.projectId)}
                    className="tlb-faint-text ml-[16px] mt-0.5 rounded px-1.5 py-0.5 text-[11px] transition-colors hover:bg-surface-container"
                  >
                    {showAll
                      ? t("agent.history_show_less")
                      : `${t("agent.history_show_more")} +${hiddenCount}`}
                  </button>
                )}
              </>
            )}
          </section>
        );
      })}

      {renameTarget && (
        <TextInputDialog
          title={t("agent.rename_conv")}
          value={renameValue}
          placeholder={t("agent.rename_conv_placeholder")}
          confirmLabel={t("common.save")}
          cancelLabel={t("common.cancel")}
          busy={dialogBusy}
          onChange={setRenameValue}
          onConfirm={() => void submitRename()}
          onCancel={() => setRenameTarget(null)}
        />
      )}

      {deleteTarget && (
        <ConfirmDialog
          title={t("agent.delete_conv_confirm")}
          message={t("agent.delete_conv_confirm_detail", { title: deleteTarget.title })}
          confirmLabel={t("agent.delete_conv")}
          cancelLabel={t("common.cancel")}
          busy={dialogBusy}
          onConfirm={() => void confirmDelete()}
          onCancel={() => setDeleteTarget(null)}
        />
      )}
    </div>
  );
}
