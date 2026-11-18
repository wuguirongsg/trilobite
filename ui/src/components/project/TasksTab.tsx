import { CalendarDays, CheckCircle2, CheckSquare2, Circle, Link2, Loader2, Plus, ShieldCheck, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useT, type I18nKey } from "../../i18n";
import { loadAgentPlan, type PlanRun } from "../../lib/agentPlans";
import { getStableCardTintClass } from "../../lib/cardTints";
import {
  DEFAULT_PAGE_SIZE,
  paginate,
  type PaginationSlice,
} from "../../lib/pagination";
import { ensureProjectBoundConversation, patchAndPersistFocus } from "../../lib/projectConversation";
import { api } from "../../lib/tauri";
import { useAgentStore } from "../../stores/agentStore";
import { useUiStore } from "../../stores/uiStore";
import type { ProjectDetail, ProjectTask } from "../../types";
import { ConfirmDialog } from "../ConfirmDialog";
import { FileSelector } from "./FileSelector";
import { Pagination } from "./Pagination";

const COLUMNS = [
  "todo",
  "in_progress",
  "done",
] as const;

type TaskStatus = (typeof COLUMNS)[number];

/** 完成合约徽标配色：只前进 open → submitted → verified。 */
function completionBadgeClass(completion: string): string {
  if (completion === "verified") {
    return "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30";
  }
  if (completion === "submitted") {
    return "bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30";
  }
  return "bg-surface-container text-on-surface-variant/70 border-outline-variant/30";
}

function TaskCompletionBadge({
  completion,
  t,
}: {
  completion: string;
  t: (key: I18nKey, vars?: Record<string, string | number>) => string;
}) {
  const state = ["open", "submitted", "verified"].includes(completion)
    ? completion
    : "open";
  return (
    <span
      className={`inline-flex items-center rounded-full border px-1.5 py-0.5 text-3xs font-medium ${completionBadgeClass(state)}`}
      title={t("project.tasks.completion")}
    >
      {t(`project.tasks.completion_state.${state}` as I18nKey)}
    </span>
  );
}

function normalizeTaskStatus(status: string): TaskStatus {
  // 兼容存量旧状态：backlog/need_material 归入待排期；review/need_rewrite/need_review 归入进行中
  if (status === "backlog" || status === "need_material") return "todo";
  if (status === "review" || status === "need_rewrite" || status === "need_review")
    return "in_progress";
  if (COLUMNS.includes(status as TaskStatus)) return status as TaskStatus;
  return "todo";
}

function statusLabel(
  t: (key: I18nKey, vars?: Record<string, string | number>) => string,
  status: string,
): string {
  const normalized = normalizeTaskStatus(status);
  if (normalized === "todo") return "待排期";
  if (normalized === "in_progress") return "进行中";
  if (normalized === "done") return "已完成";
  const key = `project.task_status.${status}` as I18nKey;
  const label = t(key);
  return label === key ? status : label;
}

export function TasksTab({
  detail,
  onChanged,
}: {
  detail: ProjectDetail;
  onChanged: () => Promise<void> | void;
}) {
  const t = useT();
  const openAgentPanel = useUiStore((s) => s.openAgentPanel);
  const [view, setView] = useState<"kanban" | "list">("kanban");
  const [listPage, setListPage] = useState(1);
  const [listPageSize, setListPageSize] = useState<number>(DEFAULT_PAGE_SIZE);
  /** 看板每列独立的页码（列内默认 50 条）。 */
  const [columnPages, setColumnPages] = useState<Record<string, number>>({});
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [dropTarget, setDropTarget] = useState<{ status: TaskStatus; taskId?: string } | null>(null);
  const [dragPoint, setDragPoint] = useState<{ x: number; y: number } | null>(null);
  const [handoffTaskId, setHandoffTaskId] = useState<string | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  const selected = detail.tasks.find((task) => task.id === selectedId) ?? null;
  const dragTask = detail.tasks.find((task) => task.id === dragId) ?? null;

  const byStatus = useMemo(() => {
    const map: Record<string, ProjectTask[]> = {};
    for (const col of COLUMNS) map[col] = [];
    for (const task of detail.tasks) {
      const key = normalizeTaskStatus(task.status);
      map[key].push(task);
    }
    for (const col of COLUMNS) {
      map[col].sort((a, b) => b.priority - a.priority);
    }
    return map;
  }, [detail.tasks]);

  // 看板每列独立分页：列头仍显示该列总数，列内默认只渲染 50 条
  const pagedColumns = useMemo(() => {
    const map: Record<string, PaginationSlice<ProjectTask>> = {};
    for (const col of COLUMNS) {
      map[col] = paginate(byStatus[col], columnPages[col] ?? 1, DEFAULT_PAGE_SIZE);
    }
    return map;
  }, [byStatus, columnPages]);

  // 列表视图分页
  const pagedList = useMemo(
    () => paginate(detail.tasks, listPage, listPageSize),
    [detail.tasks, listPage, listPageSize],
  );

  async function refresh() {
    await onChanged();
  }

  async function assignTaskToAgent(task: ProjectTask) {
    setBusy(true);
    setError(null);
    try {
      await ensureProjectBoundConversation({
        projectId: detail.project.id,
        projectTitle: detail.project.title,
        t,
      });
      const sessionId = useAgentStore.getState().selectedConversationId;
      await api.assignProjectTaskToAgent(detail.project.id, task.id, {
        sessionId,
      });
      await patchAndPersistFocus({ taskIds: [task.id], taskTitle: task.title });
      await refresh();
      openAgentPanel();
      setHandoffTaskId(task.id);
      window.setTimeout(() => {
        window.dispatchEvent(
          new CustomEvent("tlb:agent-draft", {
            detail: {
              text: `请基于当前项目上下文处理任务「${task.title}」。\n\n任务说明：${task.description || "（暂无补充说明）"}`,
            },
          }),
        );
      }, 0);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function createTask() {
    setBusy(true);
    setError(null);
    try {
      const task = await api.createProjectTask(detail.project.id, {
        title: t("project.tasks.title_placeholder"),
        status: "todo",
        priority: 0,
      });
      await refresh();
      setSelectedId(task.id);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveTask(taskId: string, patch: Parameters<typeof api.updateProjectTask>[2]) {
    setBusy(true);
    setError(null);
    try {
      await api.updateProjectTask(detail.project.id, taskId, patch);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeTask(taskId: string) {
    setBusy(true);
    setError(null);
    try {
      await api.deleteProjectTask(detail.project.id, taskId);
      if (selectedId === taskId) setSelectedId(null);
      setPendingDeleteId(null);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function moveTask(taskId: string, status: TaskStatus, targetId?: string) {
    const task = detail.tasks.find((x) => x.id === taskId);
    if (!task || (taskId === targetId)) {
      setDragId(null);
      return;
    }
    const sourceStatus = COLUMNS.includes(task.status as TaskStatus) ? (task.status as TaskStatus) : "todo";
    const destination = byStatus[status].filter((item) => item.id !== taskId);
    const targetIndex = targetId ? destination.findIndex((item) => item.id === targetId) : destination.length;
    destination.splice(targetIndex < 0 ? destination.length : targetIndex, 0, task);
    const source = sourceStatus === status
      ? []
      : byStatus[sourceStatus].filter((item) => item.id !== taskId);

    setBusy(true);
    setError(null);
    try {
      const ordered = sourceStatus === status
        ? destination.map((item) => ({ item, status }))
        : [
            ...source.map((item) => ({ item, status: sourceStatus })),
            ...destination.map((item) => ({ item, status })),
          ];
      // Persist sequentially: SQLite's single-writer model makes this more
      // reliable than a burst of concurrent updates from one drag gesture.
      for (const entry of ordered) {
        const inColumn = ordered.filter((candidate) => candidate.status === entry.status);
        const priority = inColumn.length - inColumn.indexOf(entry);
        if (entry.item.status !== entry.status || entry.item.priority !== priority) {
          await api.updateProjectTask(detail.project.id, entry.item.id, {
            status: entry.status,
            priority,
          });
        }
      }
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
      setDragId(null);
      setDropTarget(null);
      setDragPoint(null);
    }
  }

  useEffect(() => {
    if (!dragId) return;
    const previousUserSelect = document.body.style.userSelect;
    const preventSelection = (event: Event) => event.preventDefault();
    document.body.style.userSelect = "none";
    document.addEventListener("selectstart", preventSelection);
    const getDrop = (event: PointerEvent) => {
      const taskEl = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>("[data-project-task-id]");
      if (taskEl) {
        const taskId = taskEl.dataset.projectTaskId;
        const status = taskEl.dataset.projectTaskStatus as TaskStatus | undefined;
        if (taskId && status && taskId !== dragId && COLUMNS.includes(status)) return { status, taskId };
      }
      const colEl = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>("[data-project-task-column]");
      const status = colEl?.dataset.projectTaskColumn as TaskStatus | undefined;
      return status && COLUMNS.includes(status) ? { status } : null;
    };
    const onMove = (event: PointerEvent) => {
      setDragPoint({ x: event.clientX, y: event.clientY });
      setDropTarget(getDrop(event));
    };
    const onUp = (event: PointerEvent) => {
      const target = getDrop(event);
      if (target) void moveTask(dragId, target.status, target.taskId);
      else {
        setDragId(null);
        setDropTarget(null);
        setDragPoint(null);
      }
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp, { once: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.userSelect = previousUserSelect;
      document.removeEventListener("selectstart", preventSelection);
    };
  }, [dragId, detail.tasks]); // drag lifecycle intentionally owns the window listeners

  return (
    <div className="space-y-4">
      <div className="flex flex-col items-start justify-between gap-4 sm:flex-row">
        <div>
          <h2 className="text-xl font-semibold text-on-surface">{t("project.tasks.title")}</h2>
          <p className="mt-1 text-sm text-on-surface-variant/60">{t("project.tasks.subtitle")}</p>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => void createTask()}
          className="h-10 px-4 rounded-lg bg-primary text-on-primary text-sm font-medium inline-flex items-center gap-2"
        >
          <Plus size={15} />
          {t("project.tasks.new")}
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-sm text-error">{error}</div>
      )}
      {handoffTaskId && (
        <div className="flex items-center justify-between gap-3 rounded-lg border border-primary/20 bg-primary/5 px-3 py-2 text-xs text-on-surface-variant">
          <span>{t("project.tasks.agent_handoff_ready")}</span>
          <button type="button" onClick={() => openAgentPanel()} className="font-medium text-primary hover:underline">
            {t("project.tasks.open_agent")}
          </button>
        </div>
      )}

      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => setView("kanban")}
          className={`h-8 px-3 rounded-lg text-xs ${
            view === "kanban" ? "bg-primary text-on-primary" : "bg-surface-container text-on-surface-variant"
          }`}
        >
          {t("project.tasks.view_kanban")}
        </button>
        <button
          type="button"
          onClick={() => setView("list")}
          className={`h-8 px-3 rounded-lg text-xs ${
            view === "list" ? "bg-primary text-on-primary" : "bg-surface-container text-on-surface-variant"
          }`}
        >
          {t("project.tasks.view_list")}
        </button>
      </div>

      {view === "kanban" ? (
        <div className="overflow-x-auto pb-2">
          <div className="flex gap-3">
            {COLUMNS.map((col) => (
              <div
                key={col}
                data-project-task-column={col}
                className="flex-1 min-w-[240px] rounded-xl border border-outline-variant/20 bg-surface-container-lowest flex flex-col max-h-[560px]"
                aria-label={dropTarget?.status === col && !dropTarget.taskId ? t("project.tasks.drop_to_column", { status: statusLabel(t, col) }) : undefined}
              >
                <div className="px-3 py-2.5 border-b border-outline-variant/15 flex items-center justify-between">
                  <span className="text-xs font-medium text-on-surface">{statusLabel(t, col)}</span>
                  <span className="text-2xs text-on-surface-variant/45">{byStatus[col].length}</span>
                </div>
                <div className="flex-1 overflow-y-auto p-2 space-y-2">
                  {byStatus[col].length === 0 && !(dropTarget?.status === col && !dropTarget.taskId) ? (
                    <div className="px-2 py-6 text-2xs text-center text-on-surface-variant/35">—</div>
                  ) : (
                    pagedColumns[col].items.map((task) => (
                      <div key={task.id}>
                        {dropTarget?.taskId === task.id && (
                          <TaskDropPlaceholder title={dragTask?.title ?? null} label={t("project.tasks.drop_before", { title: task.title })} />
                        )}
                        <button
                        key={task.id}
                        type="button"
                        data-project-task-id={task.id}
                        data-project-task-status={col}
                        onClick={() => {
                          setSelectedId(task.id);
                          void patchAndPersistFocus({ taskIds: [task.id], taskTitle: task.title });
                        }}
                        className={`project-selection-card group ${getStableCardTintClass(task.id)} w-full text-left rounded-lg border p-3 transition-all ${
                          selectedId === task.id
                            ? "is-selected"
                            : "border-outline-variant/15 hover:border-primary/40"
                        } ${dragId === task.id ? "opacity-50" : ""} ${dropTarget?.taskId === task.id ? "ring-2 ring-primary/50" : ""}`}
                      >
                        <div className="flex items-start gap-1.5">
                          <span
                            className="mt-1 shrink-0 text-on-surface-variant/25 cursor-grab active:cursor-grabbing touch-none transition-colors group-hover:text-on-surface-variant/45"
                            aria-hidden="true"
                            onPointerDown={(e) => {
                              e.stopPropagation();
                              e.preventDefault();
                              setDragId(task.id);
                              setDropTarget(null);
                              setDragPoint({ x: e.clientX, y: e.clientY });
                            }}
                          >
                            <TaskDragHandle />
                          </span>
                          <div className="flex-1 min-w-0">
                            {(() => {
                              const req = task.reqId
                                ? detail.requirements?.find((r) => r.id === task.reqId)
                                : detail.requirements?.find((r) =>
                                    task.links.some((l) => l.linkType === "requirement" && l.targetId === r.id),
                                  );
                              if (!req) return null;
                              return (
                                <div className="mb-1">
                                  <span className="font-mono text-3xs font-semibold px-1.5 py-0.5 rounded bg-primary/10 text-primary border border-primary/20 truncate inline-block max-w-[140px]">
                                    {req.reqNo}
                                  </span>
                                </div>
                              );
                            })()}
                            <div className="text-sm font-medium text-on-surface line-clamp-2">{task.title}</div>
                          </div>
                        </div>
                        {task.description && (
                          <p className="mt-1 text-2xs text-on-surface-variant/55 line-clamp-2">
                            {task.description}
                          </p>
                        )}
                        <div className="mt-2 flex items-center gap-2 text-2xs text-on-surface-variant/40">
                          <span>{t("project.tasks.priority")}: {task.priority}</span>
                          <TaskCompletionBadge completion={task.completion ?? "open"} t={t} />
                        </div>
                        {(task.dueAt || task.checklist.length > 0 || task.links.length > 0) && (
                          <div className="mt-2 flex flex-wrap gap-1.5 text-2xs text-on-surface-variant/55">
                            {task.dueAt && <span className="rounded bg-surface-container px-1.5 py-0.5">{task.dueAt.slice(0, 10)}</span>}
                            {task.checklist.length > 0 && <span className="rounded bg-surface-container px-1.5 py-0.5">{task.checklist.filter((item) => item.done).length}/{task.checklist.length} {t("project.tasks.checklist")}</span>}
                            {task.links.length > 0 && <span className="rounded bg-surface-container px-1.5 py-0.5">{task.links.length} {t("project.tasks.linked")}</span>}
                          </div>
                        )}
                      </button>
                      </div>
                    ))
                  )}
                  {dropTarget?.status === col && !dropTarget.taskId && (
                    <TaskDropPlaceholder title={dragTask?.title ?? null} label={t("project.tasks.drop_to_column", { status: statusLabel(t, col) })} />
                  )}
                </div>
                <Pagination
                  compact
                  page={pagedColumns[col].page}
                  pageCount={pagedColumns[col].pageCount}
                  total={pagedColumns[col].total}
                  start={pagedColumns[col].start}
                  end={pagedColumns[col].end}
                  pageSize={DEFAULT_PAGE_SIZE}
                  onPageChange={(next) =>
                    setColumnPages((prev) => ({ ...prev, [col]: next }))
                  }
                />
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest overflow-hidden">
          {detail.tasks.length === 0 ? (
            <div className="px-4 py-10 text-center text-sm text-on-surface-variant/50">
              {t("project.tasks.empty")}
            </div>
          ) : (
            pagedList.items.map((task) => (
              <button
                key={task.id}
                type="button"
                onClick={() => {
                  setSelectedId(task.id);
                  void patchAndPersistFocus({ taskIds: [task.id], taskTitle: task.title });
                }}
                className={`project-task-list-item ${getStableCardTintClass(task.id)} w-full flex items-center gap-3 border-b border-l-2 px-4 py-3 last:border-b-0 text-left transition-colors ${
                  selectedId === task.id
                    ? "is-selected"
                    : "border-l-transparent border-outline-variant/10"
                }`}
              >
                <span className="flex-1 text-sm font-medium text-on-surface truncate">{task.title}</span>
                <TaskCompletionBadge completion={task.completion ?? "open"} t={t} />
                <span className="text-xs text-on-surface-variant/55">{statusLabel(t, task.status)}</span>
              </button>
            ))
          )}
          <Pagination
            page={pagedList.page}
            pageCount={pagedList.pageCount}
            total={pagedList.total}
            start={pagedList.start}
            end={pagedList.end}
            pageSize={listPageSize}
            onPageChange={setListPage}
            onPageSizeChange={(size) => {
              setListPageSize(size);
              setListPage(1);
            }}
          />
        </div>
      )}

      {selected && (
        <TaskDetail
          key={selected.id}
          task={selected}
          busy={busy}
          onClose={() => setSelectedId(null)}
          onSave={(patch) => void saveTask(selected.id, patch)}
          onDelete={() => setPendingDeleteId(selected.id)}
          detail={detail}
          onAssignAgent={() => void assignTaskToAgent(selected)}
          onAcceptReview={() => {
            void (async () => {
              setBusy(true);
              setError(null);
              try {
                await api.acceptProjectTaskReview(detail.project.id, selected.id);
                await refresh();
              } catch (e) {
                setError(String(e));
              } finally {
                setBusy(false);
              }
            })();
          }}
          t={t}
        />
      )}
      {dragTask && dragPoint && (
        <div
          className="fixed z-50 w-52 -translate-y-1/2 pointer-events-none rounded-lg border border-primary/45 bg-surface-container-lowest/95 px-3 py-2 shadow-lg motion-safe:transition-transform"
          style={{ left: dragPoint.x + 14, top: dragPoint.y + 14 }}
        >
          <div className="text-2xs text-primary">{t("project.tasks.dragging")}</div>
          <div className="mt-0.5 truncate text-sm text-on-surface">{dragTask.title}</div>
        </div>
      )}
      {pendingDeleteId && (
        <ConfirmDialog
          title={t("common.delete_confirm_title")}
          message={t("project.tasks.delete_confirm")}
          confirmLabel={t("common.delete_confirm_action")}
          cancelLabel={t("common.cancel")}
          busy={busy}
          onCancel={() => setPendingDeleteId(null)}
          onConfirm={() => void removeTask(pendingDeleteId)}
        />
      )}
    </div>
  );
}

function TaskDragHandle() {
  return (
    <span className="flex flex-col gap-[3px] py-0.5">
      <span className="h-[2px] w-[9px] rounded-full bg-current" />
      <span className="h-[2px] w-[9px] rounded-full bg-current" />
    </span>
  );
}

function TaskDropPlaceholder({ title, label }: { title: string | null; label: string }) {
  return (
    <div className="relative h-1 border-t-2 border-dashed border-primary/70">
      <div className="absolute left-0 -top-5 max-w-full truncate rounded bg-primary px-1.5 py-0.5 text-2xs text-on-primary shadow-sm">
        {label} · {title}
      </div>
    </div>
  );
}

function TaskDetail({
  task,
  busy,
  onClose,
  onSave,
  onDelete,
  detail,
  onAssignAgent,
  onAcceptReview,
  t,
}: {
  task: ProjectTask;
  busy: boolean;
  onClose: () => void;
  onSave: (patch: {
    title?: string;
    description?: string;
    status?: string;
    priority?: number;
    dueAt?: string | null;
    planRunId?: string | null;
    checklist?: ProjectTask["checklist"];
    links?: ProjectTask["links"];
  }) => void;
  onDelete: () => void;
  detail: ProjectDetail;
  onAssignAgent: () => void;
  onAcceptReview: () => void;
  t: (key: I18nKey, vars?: Record<string, string | number>) => string;
}) {
  const [title, setTitle] = useState(task.title);
  const [description, setDescription] = useState(task.description);
  const [priority, setPriority] = useState(String(task.priority));
  const [dueAt, setDueAt] = useState(task.dueAt?.slice(0, 10) ?? "");
  const [newChecklistItem, setNewChecklistItem] = useState("");
  const linkGroups = [
    { type: "requirement", label: "关联需求", items: (detail.requirements || []).map((item) => ({ id: item.id, title: `${item.reqNo}: ${item.title}` })) },
    { type: "material", label: t("project.tasks.link_material"), items: detail.materials.map((item) => ({ id: item.id, title: item.title })) },
    { type: "note", label: t("project.tasks.link_note"), items: [] },
  ];

  function saveChecklist(checklist: ProjectTask["checklist"]) {
    onSave({ checklist });
  }

  function addLink(linkType: string, targetId: string) {
    if (!targetId || task.links.some((link) => link.linkType === linkType && link.targetId === targetId)) return;
    onSave({ links: [...task.links, { linkType, targetId }] });
  }

  // 需求验收标准逐条与任务清单比对，列出尚未覆盖的验收项。
  const linkedReq =
    (task.reqId ? detail.requirements?.find((r) => r.id === task.reqId) : undefined) ??
    detail.requirements?.find((r) =>
      task.links.some((l) => l.linkType === "requirement" && l.targetId === r.id),
    );
  const uncoveredCriteria = useMemo(() => {
    const raw = (linkedReq?.acceptanceCriteria ?? "").trim();
    if (!raw) return [] as string[];
    const items = raw
      .split(/\r?\n/)
      .map((line) => line.replace(/^\s*(?:[-*•]|\d+[.)、]|\[[ xX]\])\s*/, "").trim())
      .filter(Boolean);
    const checked = new Set(
      task.checklist.filter((c) => c.done).map((c) => c.text.trim().toLowerCase()),
    );
    return items.filter((item) => !checked.has(item.toLowerCase()));
  }, [linkedReq?.acceptanceCriteria, task.checklist]);

  return (
    <div className="max-h-[720px] overflow-y-auto rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-4">
      <div className="flex items-center justify-between mb-3">
        <div className="text-sm font-medium text-on-surface">{t("project.tasks.description")}</div>
        <button type="button" onClick={onClose} className="p-1 rounded hover:bg-surface-container">
          <X size={14} />
        </button>
      </div>

      <input
        value={title}
        disabled={busy}
        onChange={(e) => setTitle(e.target.value)}
        onBlur={() => {
          if (title.trim() && title.trim() !== task.title) onSave({ title: title.trim() });
        }}
        className="w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm font-medium"
      />

      <div className="mt-3 grid grid-cols-2 gap-3">
        <label className="block">
          <span className="text-xs text-on-surface-variant/55">{t("project.structure.status")}</span>
          <select
            value={task.status}
            disabled={busy}
            onChange={(e) => onSave({ status: e.target.value })}
            className="mt-1 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm"
          >
            {COLUMNS.map((col) => (
              <option key={col} value={col}>
                {statusLabel(t, col)}
              </option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="text-xs text-on-surface-variant/55">{t("project.tasks.priority")}</span>
          <input
            type="number"
            value={priority}
            disabled={busy}
            onChange={(e) => setPriority(e.target.value)}
            onBlur={() => {
              const n = Number(priority);
              if (!Number.isNaN(n) && n !== task.priority) onSave({ priority: n });
            }}
            className="mt-1 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm"
          />
        </label>
      </div>

      <label className="mt-3 block">
        <span className="text-xs text-on-surface-variant/55 inline-flex items-center gap-1"><CalendarDays size={12} />{t("project.tasks.due_date")}</span>
        <input
          type="date"
          value={dueAt}
          disabled={busy}
          onChange={(e) => setDueAt(e.target.value)}
          onBlur={() => {
            const value = dueAt || null;
            if (value !== (task.dueAt?.slice(0, 10) ?? null)) onSave({ dueAt: value });
          }}
          className="mt-1 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm"
        />
      </label>

      <textarea
        value={description}
        disabled={busy}
        rows={5}
        onChange={(e) => setDescription(e.target.value)}
        onBlur={() => {
          if (description !== task.description) onSave({ description });
        }}
        className="mt-3 w-full resize-none rounded-lg border border-outline-variant/25 bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary/45"
        placeholder={t("project.tasks.description")}
      />

      <section className="mt-3 rounded-lg border border-outline-variant/20 p-3">
        <div className="flex items-center justify-between">
          <div className="text-xs font-medium text-on-surface inline-flex items-center gap-1.5">
            <ShieldCheck size={13} />
            {t("project.tasks.completion")}
          </div>
          <TaskCompletionBadge completion={task.completion ?? "open"} t={t} />
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-2xs text-on-surface-variant/60">
          <span>
            {t("project.tasks.evidence_kind")}:{" "}
            {t(
              `project.tasks.evidence_kind_value.${task.evidenceKind ?? "manual"}` as I18nKey,
            )}
          </span>
        </div>
        <div className="mt-2">
          <div className="text-2xs text-on-surface-variant/45">{t("project.tasks.evidence_refs")}</div>
          {(task.evidenceRefs ?? []).length === 0 ? (
            <div className="mt-1 text-2xs text-on-surface-variant/35">{t("project.tasks.evidence_none")}</div>
          ) : (
            <ul className="mt-1 space-y-1">
              {(task.evidenceRefs ?? []).map((ref, index) => (
                <li
                  key={`${ref.kind}-${ref.at ?? ""}-${index}`}
                  className="flex flex-wrap items-center gap-x-2 gap-y-0.5 rounded bg-surface-container/60 px-2 py-1 text-2xs text-on-surface-variant/75"
                >
                  <span className="font-mono text-3xs uppercase text-on-surface-variant/50">{ref.kind}</span>
                  {ref.command && <span className="font-mono truncate max-w-full">{ref.command}</span>}
                  {typeof ref.exitCode === "number" && (
                    <span className={ref.exitCode === 0 ? "text-emerald-600 dark:text-emerald-400" : "text-error"}>
                      {t("project.tasks.evidence_exit_code", { code: ref.exitCode })}
                    </span>
                  )}
                  {ref.note && <span className="truncate">{ref.note}</span>}
                  {ref.at && <span className="text-on-surface-variant/40">{ref.at.slice(0, 19).replace("T", " ")}</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
        {uncoveredCriteria.length > 0 && (
          <div className="mt-3 rounded-lg border border-amber-500/25 bg-amber-500/5 p-2.5">
            <div className="text-2xs font-medium text-amber-700 dark:text-amber-400">
              {t("project.tasks.uncovered_criteria")} · {uncoveredCriteria.length}
            </div>
            <div className="mt-0.5 text-3xs text-on-surface-variant/55">
              {t("project.tasks.uncovered_criteria_hint", { count: uncoveredCriteria.length })}
            </div>
            <ul className="mt-1.5 space-y-1">
              {uncoveredCriteria.map((item, index) => (
                <li key={`${item}-${index}`} className="flex items-start gap-1.5 text-2xs text-on-surface-variant/75">
                  <Circle size={10} className="mt-0.5 shrink-0 text-amber-600 dark:text-amber-400" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <div className="mt-4 grid items-start gap-3 lg:grid-cols-2">
      <section className="rounded-lg border border-outline-variant/20 p-3">
        <div className="text-xs font-medium text-on-surface inline-flex items-center gap-1"><CheckSquare2 size={13} />{t("project.tasks.checklist")}</div>
        <div className="mt-2 space-y-1.5">
          {task.checklist.map((item) => (
            <label key={item.id} className="flex items-center gap-2 rounded px-1 py-1 text-sm text-on-surface hover:bg-surface-container">
              <input
                type="checkbox"
                checked={item.done}
                disabled={busy}
                onChange={() => saveChecklist(task.checklist.map((candidate) => candidate.id === item.id ? { ...candidate, done: !candidate.done } : candidate))}
              />
              <span className={item.done ? "line-through text-on-surface-variant/45" : ""}>{item.text}</span>
              <button type="button" disabled={busy} onClick={() => saveChecklist(task.checklist.filter((candidate) => candidate.id !== item.id))} className="ml-auto text-on-surface-variant/45 hover:text-error"><X size={13} /></button>
            </label>
          ))}
        </div>
        <form className="mt-2 flex gap-2" onSubmit={(e) => {
          e.preventDefault();
          const text = newChecklistItem.trim();
          if (!text) return;
          saveChecklist([...task.checklist, { id: crypto.randomUUID(), text, done: false }]);
          setNewChecklistItem("");
        }}>
          <input value={newChecklistItem} disabled={busy} onChange={(e) => setNewChecklistItem(e.target.value)} placeholder={t("project.tasks.checklist_placeholder")} className="min-w-0 flex-1 h-8 rounded border border-outline-variant/25 bg-surface px-2 text-xs" />
          <button type="submit" disabled={busy || !newChecklistItem.trim()} className="h-8 px-2 rounded bg-surface-container text-xs text-on-surface"><Plus size={13} /></button>
        </form>
      </section>

      <section className="rounded-lg border border-outline-variant/20 p-3">
        <div className="text-xs font-medium text-on-surface inline-flex items-center gap-1"><Link2 size={13} />{t("project.tasks.linked")}</div>
        <div className="mt-2 grid gap-2 sm:grid-cols-3">
          {linkGroups.filter((group) => group.type !== "note").map((group) => (
            <select key={group.type} disabled={busy || group.items.length === 0} defaultValue="" onChange={(e) => { addLink(group.type, e.target.value); e.currentTarget.value = ""; }} className="h-8 rounded border border-outline-variant/25 bg-surface px-2 text-xs">
              <option value="">{group.label}</option>
              {group.items.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
            </select>
          ))}
          <FileSelector
            onChange={(path) => {
              if (path) addLink("note", path);
            }}
            placeholder={t("project.tasks.link_note")}
            disabled={busy}
            className="h-8 rounded border border-outline-variant/25 bg-surface px-2 text-xs text-on-surface-variant/75 hover:bg-surface-container/30"
          />
        </div>
        {task.links.length > 0 && <div className="mt-2 flex flex-wrap gap-1.5">
          {task.links.map((link) => {
            const label = linkGroups.find((group) => group.type === link.linkType)?.items.find((item) => item.id === link.targetId)?.title ?? link.targetId;
            return <button key={`${link.linkType}-${link.targetId}`} type="button" disabled={busy} onClick={() => onSave({ links: task.links.filter((candidate) => candidate !== link) })} className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-1 text-2xs text-primary hover:bg-error/10 hover:text-error">{label}<X size={11} /></button>;
          })}
        </div>}
      </section>
      </div>

      <div className="mt-3 grid items-start gap-3 lg:grid-cols-2">
        {task.planRunId && <TaskPlanSummary planId={task.planRunId} t={t} />}
        <section className={`mt-3 rounded-lg border border-outline-variant/20 p-3 ${!task.planRunId ? "lg:col-span-2" : ""}`}>
          <div className="text-xs font-medium text-on-surface">{t("project.tasks.activity")}</div>
          <div className="mt-2 space-y-1 text-2xs text-on-surface-variant/55">
            <div>{t("project.tasks.created_at")}: {new Date(task.createdAt).toLocaleString()}</div>
            <div>{t("project.tasks.updated_at")}: {new Date(task.updatedAt).toLocaleString()}</div>
          </div>
        </section>
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          disabled={busy}
          className="h-9 px-3 rounded-lg bg-primary text-on-primary text-xs font-medium"
          onClick={() => {
            onAssignAgent();
          }}
        >
          {t("project.tasks.assign_agent")}
        </button>
        {task.status === "need_review" && (
          <button
            type="button"
            disabled={busy}
            className="h-9 px-3 rounded-lg border border-primary/30 text-primary text-xs font-medium"
            onClick={onAcceptReview}
          >
            {t("project.tasks.accept_review")}
          </button>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={onDelete}
          className="h-9 px-3 rounded-lg border border-error/30 text-error text-xs inline-flex items-center gap-1"
        >
          <Trash2 size={12} />
          {t("project.tasks.delete")}
        </button>
      </div>
    </div>
  );
}

function TaskPlanSummary({ planId, t }: { planId: string; t: (key: I18nKey, vars?: Record<string, string | number>) => string }) {
  const [plan, setPlan] = useState<PlanRun | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => { let active = true; void loadAgentPlan(planId).then((value) => { if (active) setPlan(value); }).catch(() => { if (active) setFailed(true); }); return () => { active = false; }; }, [planId]);
  if (failed) return <div className="mt-3 rounded-lg border border-error/20 bg-error/5 px-3 py-2 text-xs text-error">{t("project.tasks.plan_load_failed")}</div>;
  if (!plan) return <div className="mt-3 flex items-center gap-2 rounded-lg bg-surface-container px-3 py-3 text-xs text-on-surface-variant"><Loader2 size={13} className="animate-spin" />{t("project.tasks.plan_loading")}</div>;
  const completed = plan.steps.filter((step) => step.status === "completed").length;
  return <section className="mt-3 rounded-lg border border-primary/20 bg-primary/5 p-3"><div className="flex items-center justify-between gap-2"><div><div className="text-xs font-medium text-on-surface">{plan.title}</div><div className="mt-0.5 text-2xs text-on-surface-variant">{plan.status} · {completed}/{plan.steps.length}</div></div><button type="button" onClick={() => useUiStore.getState().openAgentPanel()} className="rounded bg-primary/10 px-2 py-1 text-2xs text-primary">{t("project.tasks.open_plan")}</button></div><div className="mt-2 space-y-1.5">{plan.steps.slice(0, 5).map((step) => <div key={step.id} className="flex items-start gap-1.5 text-2xs text-on-surface-variant">{step.status === "completed" ? <CheckCircle2 size={12} className="mt-0.5 text-primary" /> : <Circle size={12} className="mt-0.5" />}<span>{step.index}. {step.title}</span></div>)}</div>{plan.artifacts.length > 0 && <div className="mt-2 text-2xs text-primary">{plan.artifacts.length} {t("project.tasks.plan_artifacts")}</div>}</section>;
}
