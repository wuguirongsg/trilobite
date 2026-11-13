import { Archive, ChevronDown, ChevronRight, FolderKanban, MessageCircle, Pencil, Plus, Square, Star, StickyNote, Trash2 } from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import { startProjectConversation } from "../../lib/projectConversation";
import { useAgentStore } from "../../stores/agentStore";
import type { ProjectSummary } from "../../types";
import { ConfirmDialog } from "../ConfirmDialog";
import { TextInputDialog } from "../TextInputDialog";
import { useProjectAgentStore } from "../../stores/projectAgentStore";
import { afterDeleteConversation, openConversation } from "./conversationActions";
import { stopConversationRun } from "./chatRunClient";
import { activeConvs, archiveConv, compareConvOrder, deleteConv, fmtTooltipTime, getConvIndexSync, refreshConvIndex, updateConvStarred, updateConvTitle } from "./convStorage";
import type { ConvMeta } from "./types";

/** 已折叠的项目分组记忆键（REQ-82）：只存 id，重开面板仍保持折叠。 */
const COLLAPSED_GROUPS_KEY = "tlb:agent:history:collapsed-projects";

/** 项目分组默认只铺开近期多少条，其余折在「更多」入口后（REQ-82）。 */
export const GROUP_PREVIEW_LIMIT = 5;

/**
 * 预览截断：标星会话不计入 {@link GROUP_PREVIEW_LIMIT} 名额，永远全部显示；
 * 未标星会话才按该上限截断，多出的折在「更多 +N」后。
 * 入参须已按 `compareConvOrder` 排好序（标星在前）；这里再按标星分组拼接，
 * 保证标星数超过上限时普通会话仍能出现。
 */
export function previewConvs(
  convs: ConvMeta[],
  showAll: boolean,
): { rows: ConvMeta[]; restCount: number; hiddenCount: number } {
  const starred = convs.filter((c) => c.starred);
  const rest = convs.filter((c) => !c.starred);
  const shown = showAll ? rest : rest.slice(0, GROUP_PREVIEW_LIMIT);
  return {
    rows: [...starred, ...shown],
    restCount: rest.length,
    hiddenCount: rest.length - shown.length,
  };
}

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
 * 分组标题（REQ-82 / REQ-93）：对话列表分「日常会话」与各「项目」两段。
 * 标题字号与图标比行内文字放大一号、并用主题色标注，让分组层次一眼可辨；
 * 传了 onToggle 的项目分组可点击折叠，传了 onStartConversation 的分组在鼠标划过时右侧露出「+」。
 * 折叠按钮与「+」是并列的兄弟按钮（不嵌套 button），点「+」不触发折叠。
 */
function GroupHeader({
  label,
  icon,
  collapsed,
  onToggle,
  onStartConversation,
  startLabel,
}: {
  label: string;
  icon?: ReactNode;
  collapsed?: boolean;
  onToggle?: () => void;
  onStartConversation?: () => void;
  startLabel?: string;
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
      <span className="min-w-0 flex-1 truncate">{label}</span>
    </>
  );

  const className =
    "group/group flex w-full items-center gap-1.5 rounded-md px-2.5 pb-1 pt-3 text-[12px] font-semibold tracking-wide text-primary transition-colors hover:bg-primary/5";

  return (
    <div className={className}>
      {onToggle ? (
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={!collapsed}
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
        >
          {content}
        </button>
      ) : (
        <span className="flex min-w-0 flex-1 items-center gap-1.5">{content}</span>
      )}
      {onStartConversation && (
        <button
          type="button"
          title={startLabel}
          aria-label={startLabel}
          onClick={(e) => {
            e.stopPropagation();
            onStartConversation();
          }}
          className="pointer-events-none flex-shrink-0 rounded p-0.5 opacity-0 transition-opacity hover:bg-surface-container-high hover:text-primary group-hover/group:pointer-events-auto group-hover/group:opacity-100"
        >
          <Plus size={12} />
        </button>
      )}
    </div>
  );
}

/** 日常会话段「更多」用的内部折叠 key（不会与 projectId 冲突）。 */
const UNBOUND_GROUP_KEY = "__unbound__";

export interface HistoryGroup {
  projectId: string;
  /** 项目名（来自 list_projects；项目列表未加载或项目已删时为 undefined）。 */
  title?: string;
  convs: ConvMeta[];
  /** 组内最近一条会话的 updatedAt；无会话为 0。 */
  latest: number;
  hasConvs: boolean;
  /** 项目列表顺序，仅用于给无会话分组排序。 */
  order: number;
}

/**
 * 项目分组（REQ-93）：以「有会话的项目」为基底，再补上 list_projects 中
 * 没有任何会话的项目，保证项目列表全量可见。
 * 排序：正在浏览的项目置顶 → 有会话的按组内最近会话时间倒序 → 无会话的按项目列表顺序。
 * 传入的 convs 需已按 updatedAt 倒序，组内顺序直接沿用。
 */
export function buildProjectGroups(
  convs: ConvMeta[],
  projects: Array<{ id: string; title: string }>,
  preferProjectId?: string | null,
): HistoryGroup[] {
  const titleById = new Map(projects.map((p) => [p.id, p.title]));
  const byProject = new Map<string, ConvMeta[]>();
  for (const conv of convs) {
    const projectId = conv.projectBinding?.projectId;
    if (!projectId) continue;
    const list = byProject.get(projectId);
    if (list) list.push(conv);
    else byProject.set(projectId, [conv]);
  }

  const groups: HistoryGroup[] = [];
  let order = 0;
  for (const [projectId, list] of byProject) {
    groups.push({
      projectId,
      title: titleById.get(projectId),
      convs: list,
      latest: list.reduce((max, conv) => Math.max(max, conv.updatedAt), 0),
      hasConvs: true,
      order: order++,
    });
  }
  for (const project of projects) {
    if (byProject.has(project.id)) continue;
    groups.push({
      projectId: project.id,
      title: project.title,
      convs: [],
      latest: 0,
      hasConvs: false,
      order: order++,
    });
  }

  groups.sort((a, b) => {
    const aPinned = a.projectId === preferProjectId ? 0 : 1;
    const bPinned = b.projectId === preferProjectId ? 0 : 1;
    if (aPinned !== bPinned) return aPinned - bPinned;
    if (a.hasConvs !== b.hasConvs) return a.hasConvs ? -1 : 1;
    if (a.hasConvs && b.hasConvs) return b.latest - a.latest;
    return a.order - b.order;
  });
  return groups;
}

export function HistoryPanel() {
  const t = useT();
  const currentId = useAgentStore((s) => s.selectedConversationId);
  const runsById = useAgentStore((s) => s.runsById);
  const activeRunByConversation = useAgentStore((s) => s.activeRunByConversation);
  const navigationProjectId = useProjectAgentStore((s) => s.navigation?.projectId ?? null);
  const preferProjectId = navigationProjectId;
  const [index, setIndex] = useState<ConvMeta[]>(() => getConvIndexSync());
  /** 全量项目列表（保持 list_projects 顺序）：没有会话的项目也要铺出来（REQ-93）。 */
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(() => readCollapsedGroups());
  /** 已点开「更多」、铺开全部分组内容的分组 key（项目 id 或日常会话段；只影响本次面板，不做跨重开记忆）。 */
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(new Set());
  /** 「+」正在发起的项目 id：防重复点击。 */
  const [startingProject, setStartingProject] = useState<string | null>(null);
  /** 重命名/删除走应用内对话框：window.prompt 在 Tauri WebView 不可用，删除也需二次确认。 */
  const [renameTarget, setRenameTarget] = useState<ConvMeta | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<ConvMeta | null>(null);
  const [dialogBusy, setDialogBusy] = useState(false);
  /** 备注悬停预览（REQ-176）：固定定位到行的右侧，避免被列表滚动容器裁剪。 */
  const [notePreview, setNotePreview] = useState<{ id: string; note: string; top: number; left: number } | null>(null);

  // 列表滚动或窗口尺寸变化时，固定定位的预览会与行脱节，直接收起。
  useEffect(() => {
    if (!notePreview) return;
    const dismiss = () => setNotePreview(null);
    window.addEventListener("scroll", dismiss, true);
    window.addEventListener("resize", dismiss);
    return () => {
      window.removeEventListener("scroll", dismiss, true);
      window.removeEventListener("resize", dismiss);
    };
  }, [notePreview]);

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
        // 复制成新数组：上游若就地修改，引用不变会让 React 跳过重渲染。
        if (alive) setProjects([...list]);
      })
      .catch(() => {
        if (alive) setProjects([]);
      });
    return () => {
      alive = false;
    };
  }, []);

  /**
   * 两段式分组（REQ-82 / REQ-93 / REQ-175）：
   * ① 上段＝日常会话（未绑定项目的活跃对话），标星优先 + updatedAt 倒序；
   * ② 下段＝项目分组，含 list_projects 里没有会话的项目；组内同样标星优先 + updatedAt 倒序。
   * 已归档会话不进任何一段（归档管理在「设置 → 已归档对话」）。
   * 正在浏览的项目分组置顶，保留原「项目对话优先」的可观察行为。
   */
  const { unbound, projectGroups, activeTotal } = useMemo(() => {
    const visible = activeConvs(index);
    // 标星置顶（REQ-175）：必须在「更多 +N」截断之前排好，否则星标会话会被折进「更多」。
    const sorted = [...visible].sort(compareConvOrder);
    const unboundConvs: ConvMeta[] = [];
    const boundConvs: ConvMeta[] = [];
    for (const conv of sorted) {
      if (conv.projectBinding?.projectId) boundConvs.push(conv);
      else unboundConvs.push(conv);
    }

    return {
      unbound: unboundConvs,
      projectGroups: buildProjectGroups(boundConvs, projects, preferProjectId),
      activeTotal: sorted.length,
    };
  }, [index, projects, preferProjectId]);

  function handleToggleGroup(projectId: string) {
    setCollapsedGroups((prev) => toggleCollapsedGroup(prev, projectId));
  }

  /** 分组的「更多 / 收起」：只在当前面板内切换是否铺开该组全部内容（key＝项目 id 或日常会话段）。 */
  function handleToggleGroupMore(groupKey: string) {
    setExpandedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(groupKey)) next.delete(groupKey);
      else next.add(groupKey);
      return next;
    });
  }

  /**
   * 分组底部的「更多 +N / 收起」：组内**未标星**会话超过预览上限时出现（REQ-82 / REQ-93）。
   * 标星会话全部常驻、不占名额，所以判定用未标星条数；展开后按钮仍要在（否则没法收起），
   * 因此不用隐藏数判定。
   */
  function moreEntry(groupKey: string, restCount: number, hiddenCount: number) {
    if (restCount <= GROUP_PREVIEW_LIMIT) return null;
    const showAll = expandedGroups.has(groupKey);
    return (
      <button
        type="button"
        onClick={() => handleToggleGroupMore(groupKey)}
        className="tlb-faint-text ml-[16px] mt-0.5 rounded px-1.5 py-0.5 text-[11px] transition-colors hover:bg-surface-container"
      >
        {showAll
          ? t("agent.history_show_less")
          : `${t("agent.history_show_more")} +${hiddenCount}`}
      </button>
    );
  }

  /** 项目分组标题的「+」：发起一条绑定该项目的新对话（REQ-93）。 */
  async function handleStartProjectConversation(projectId: string) {
    if (startingProject) return;
    setStartingProject(projectId);
    try {
      const detail = await api.getProject(projectId).catch(() => null);
      await startProjectConversation({
        projectId,
        projectTitle: detail?.project.title ?? t("agent.project_scope"),
        workspacePath: detail?.project.path ?? detail?.workspaceProfile?.rootPath,
        workspaceType: detail?.workspaceProfile?.workspaceType,
        t,
      });
    } catch (e) {
      console.error("startProjectConversation failed:", e);
    } finally {
      setStartingProject(null);
    }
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

  /** 标星/取消标星（REQ-175）：写 Host 会话索引，成功后由 tlb:conv-index-changed 触发重排。 */
  function handleToggleStar(e: React.MouseEvent, conv: ConvMeta) {
    e.stopPropagation();
    void updateConvStarred(conv.id, !conv.starred);
  }

  /** 悬停在带备注的会话行上时，在行右侧浮出只读预览（REQ-176）。 */
  function showNotePreview(e: React.MouseEvent<HTMLDivElement>, conv: ConvMeta) {
    if (!conv.note) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const width = 240;
    setNotePreview({
      id: conv.id,
      note: conv.note,
      top: rect.top,
      // 窄窗口下贴着视口右缘收回来，避免预览被裁在屏幕外。
      left: Math.max(8, Math.min(rect.right + 8, window.innerWidth - width - 8)),
    });
  }

  function hideNotePreview(id: string) {
    setNotePreview((prev) => (prev && prev.id === id ? null : prev));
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
    await openConversation(t, conv.id);
  }

  function renderRow(conv: ConvMeta) {
    const isCurrent = conv.id === currentId;
    const runId = activeRunByConversation[conv.id];
    const runStatus = runId ? runsById[runId]?.status : undefined;
    return (
      <div
        key={conv.id}
        className={`tlb-conv-row group/conv relative flex items-center gap-1 rounded-md py-1 pr-1.5 ${
          isCurrent
            ? "bg-primary-container text-primary font-medium"
            : "text-on-surface hover:bg-surface-container"
        }`}
        onMouseEnter={(e) => showNotePreview(e, conv)}
        onMouseLeave={() => hideNotePreview(conv.id)}
      >
        {/* 星标槽（REQ-175）：悬停露出空心星，标星后常驻金黄实心星；槽宽固定，切换时不推挤标题。 */}
        <div className="flex h-4 w-3.5 flex-shrink-0 items-center justify-center">
          <button
            type="button"
            onClick={(e) => handleToggleStar(e, conv)}
            title={conv.starred ? t("agent.unstar_conv") : t("agent.star_conv")}
            aria-label={conv.starred ? t("agent.unstar_conv") : t("agent.star_conv")}
            aria-pressed={conv.starred ? true : false}
            className={`rounded transition-opacity hover:opacity-80 ${
              conv.starred
                ? "text-[#E8B33A] opacity-100"
                : "text-on-surface-variant opacity-0 group-hover/conv:opacity-100 focus-visible:opacity-100"
            }`}
          >
            <Star size={11} fill={conv.starred ? "currentColor" : "none"} />
          </button>
        </div>
        <button
          type="button"
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
          title={fmtTooltipTime(conv.updatedAt)}
          onClick={() => { void handleSelect(conv); }}
        >
          <MarqueeTitle text={conv.title} />
          {conv.note && (
            <span className="shrink-0 text-[#E8B33A]" aria-label={t("agent.note_preview")}>
              <StickyNote size={11} />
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
        </button>
        {runStatus && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              stopConversationRun(conv.id);
            }}
            className="p-0.5 rounded hover:bg-surface-container-high hover:text-error text-on-surface-variant transition-all flex-shrink-0"
            title={t("agent.stop")}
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

  // 日常会话段与项目分组共用「标星全显 + 未标星只铺近期 GROUP_PREVIEW_LIMIT 条 + 更多」的展示规则（REQ-93 / REQ-175）。
  const unboundShowAll = expandedGroups.has(UNBOUND_GROUP_KEY);
  const unboundPreview = previewConvs(unbound, unboundShowAll);

  return (
    <div className="px-1 pb-2">
      {activeTotal === 0 && projects.length === 0 && (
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
          {unboundPreview.rows.map(renderRow)}
          {moreEntry(UNBOUND_GROUP_KEY, unboundPreview.restCount, unboundPreview.hiddenCount)}
        </section>
      )}

      {projectGroups.map((group) => {
        const collapsed = collapsedGroups.has(group.projectId);
        const showAll = expandedGroups.has(group.projectId);
        // 标星全显；未标星只铺近期 GROUP_PREVIEW_LIMIT 条（组内已按 updatedAt 倒序），其余折在「更多」后。
        const preview = previewConvs(group.convs, showAll);
        return (
          <section key={group.projectId}>
            <GroupHeader
              label={group.title ?? t("agent.project_scope")}
              icon={<FolderKanban size={14} className="flex-shrink-0" />}
              collapsed={collapsed}
              onToggle={() => handleToggleGroup(group.projectId)}
              onStartConversation={() => { void handleStartProjectConversation(group.projectId); }}
              startLabel={t("agent.history_start_project_conv")}
            />
            {!collapsed && (
              <>
                {group.convs.length === 0 && (
                  <div className="tlb-faint-text ml-[16px] px-1.5 py-1 text-[11px]">
                    {t("agent.history_no_convs")}
                  </div>
                )}
                {preview.rows.map(renderRow)}
                {moreEntry(group.projectId, preview.restCount, preview.hiddenCount)}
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

      {/* 备注预览（REQ-176）：portal 到 body 用 fixed 定位，避免被列表滚动容器裁剪；只读、不拦点击。 */}
      {notePreview &&
        createPortal(
          <div
            role="tooltip"
            className="pointer-events-none fixed z-[60] w-60 overflow-auto rounded-lg border border-outline-variant bg-surface-container-high p-2 text-[11px] leading-relaxed text-on-surface shadow-lg"
            style={{
              top: notePreview.top,
              left: notePreview.left,
              maxHeight: Math.max(96, Math.min(320, window.innerHeight - notePreview.top - 16)),
            }}
          >
            <div className="mb-1 text-[10px] font-semibold text-on-surface-variant">
              {t("agent.note_preview")}
            </div>
            <div className="whitespace-pre-wrap break-words">{notePreview.note}</div>
          </div>,
          document.body,
        )}
    </div>
  );
}
