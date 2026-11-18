import {
  AlertCircle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ListTodo,
  Loader2,
  Pencil,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import { DEFAULT_PAGE_SIZE, paginate } from "../../lib/pagination";
import { api } from "../../lib/tauri";
import { useUiStore } from "../../stores/uiStore";
import type {
  CreateRequirementInput,
  ProjectDetail,
  ProjectTask,
  RequirementItem,
  RequirementPriority,
  RequirementStatus,
  UpdateRequirementInput,
} from "../../types";
import { ConfirmDialog } from "../ConfirmDialog";
import { Pagination } from "./Pagination";

const PRIORITIES: { id: RequirementPriority; label: string; tone: string; badge: string }[] = [
  { id: "p0", label: "P0 紧急", tone: "text-red-500", badge: "bg-red-500/10 text-red-500 border-red-500/20" },
  { id: "p1", label: "P1 重要", tone: "text-amber-500", badge: "bg-amber-500/10 text-amber-500 border-amber-500/20" },
  { id: "p2", label: "P2 普通", tone: "text-blue-500", badge: "bg-blue-500/10 text-blue-500 border-blue-500/20" },
  { id: "p3", label: "P3 低优", tone: "text-on-surface-variant/70", badge: "bg-surface-container text-on-surface-variant border-outline-variant/30" },
];

const STATUSES: { id: RequirementStatus; label: string; tone: string; badge: string }[] = [
  { id: "draft", label: "草稿", tone: "text-on-surface-variant/60", badge: "bg-surface-container text-on-surface-variant" },
  { id: "ready", label: "已确认", tone: "text-indigo-500", badge: "bg-indigo-500/10 text-indigo-500 border-indigo-500/20" },
  { id: "done", label: "已完成", tone: "text-emerald-500", badge: "bg-emerald-500/10 text-emerald-500 border-emerald-500/20" },
];

/** 兼容存量旧状态值：映射到新的三态枚举。 */
function normalizeRequirementStatus(status: string): RequirementStatus {
  if (status === "ready" || status === "done" || status === "draft") return status;
  if (status === "planned" || status === "in_progress") return "ready";
  if (status === "accepted" || status === "rejected") return "done";
  return "draft";
}

export function RequirementsTab({
  detail,
  onChanged,
}: {
  detail: ProjectDetail;
  onChanged: () => Promise<void> | void;
}) {
  const openAgentPanel = useUiStore((s) => s.openAgentPanel);

  const [search, setSearch] = useState("");
  const [priorityFilter, setPriorityFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [expandedIds, setExpandedIds] = useState<Set<string>>(() => new Set());
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number>(DEFAULT_PAGE_SIZE);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // 弹窗状态
  const [editReq, setEditReq] = useState<RequirementItem | null>(null);
  const [isCreating, setIsCreating] = useState(false);
  const [decomposingReq, setDecomposingReq] = useState<RequirementItem | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  // 表单状态
  const [formReqNo, setFormReqNo] = useState("");
  const [formTitle, setFormTitle] = useState("");
  const [formDescription, setFormDescription] = useState("");
  const [formPriority, setFormPriority] = useState<RequirementPriority>("p1");
  const [formStatus, setFormStatus] = useState<RequirementStatus>("draft");
  const [formCriteria, setFormCriteria] = useState("");

  // 拆解任务表单
  const [taskTitle, setTaskTitle] = useState("");
  const [taskDescription, setTaskDescription] = useState("");
  const [taskPriority, setTaskPriority] = useState<number>(0);

  const requirements = detail.requirements || [];
  const tasks = detail.tasks || [];

  // 计算需求下关联的任务
  const tasksByReqId = useMemo(() => {
    const map = new Map<string, ProjectTask[]>();
    for (const task of tasks) {
      let rId = task.reqId;
      if (!rId) {
        const link = task.links.find((l) => l.linkType === "requirement");
        if (link) rId = link.targetId;
      }
      if (rId) {
        const list = map.get(rId) || [];
        list.push(task);
        map.set(rId, list);
      }
    }
    return map;
  }, [tasks]);

  // 过滤后的需求列表
  const filteredRequirements = useMemo(() => {
    return requirements.filter((req) => {
      if (search.trim()) {
        const q = search.toLowerCase();
        const hitTitle = req.title.toLowerCase().includes(q);
        const hitNo = req.reqNo.toLowerCase().includes(q);
        const hitDesc = (req.description || "").toLowerCase().includes(q);
        if (!hitTitle && !hitNo && !hitDesc) return false;
      }
      if (priorityFilter !== "all" && req.priority !== priorityFilter) return false;
      if (statusFilter !== "all" && normalizeRequirementStatus(req.status) !== statusFilter)
        return false;
      return true;
    });
  }, [requirements, search, priorityFilter, statusFilter]);

  // 分页切片：默认每页 50 条；搜索/筛选变化时由 onChange 重置到第 1 页
  const pagedRequirements = useMemo(
    () => paginate(filteredRequirements, page, pageSize),
    [filteredRequirements, page, pageSize],
  );

  const toggleExpand = (id: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleOpenCreate = () => {
    const nextNo = `REQ-${requirements.length + 1}`;
    setFormReqNo(nextNo);
    setFormTitle("");
    setFormDescription("");
    setFormPriority("p1");
    setFormStatus("draft");
    setFormCriteria("");
    setEditReq(null);
    setIsCreating(true);
  };

  const handleOpenEdit = (req: RequirementItem) => {
    setFormReqNo(req.reqNo);
    setFormTitle(req.title);
    setFormDescription(req.description || "");
    setFormPriority((req.priority as RequirementPriority) || "p1");
    setFormStatus(normalizeRequirementStatus(req.status));
    setFormCriteria(req.acceptanceCriteria || "");
    setEditReq(req);
    setIsCreating(false);
  };

  const handleSaveRequirement = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formTitle.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      if (editReq) {
        const patch: UpdateRequirementInput = {
          reqNo: formReqNo.trim() || undefined,
          title: formTitle.trim(),
          description: formDescription,
          priority: formPriority,
          status: formStatus,
          acceptanceCriteria: formCriteria,
        };
        await api.updateProjectRequirement(detail.project.id, editReq.id, patch);
      } else {
        const input: CreateRequirementInput = {
          reqNo: formReqNo.trim() || undefined,
          title: formTitle.trim(),
          description: formDescription,
          priority: formPriority,
          status: formStatus,
          acceptanceCriteria: formCriteria,
        };
        await api.createProjectRequirement(detail.project.id, input);
      }
      setEditReq(null);
      setIsCreating(false);
      await onChanged();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (id: string) => {
    setBusy(true);
    setError(null);
    try {
      await api.deleteProjectRequirement(detail.project.id, id);
      setPendingDeleteId(null);
      await onChanged();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleOpenDecompose = (req: RequirementItem) => {
    setDecomposingReq(req);
    setTaskTitle(req.title);
    setTaskDescription(req.description || "");
    setTaskPriority(req.priority === "p0" ? 2 : req.priority === "p1" ? 1 : 0);
  };

  const handleCreateDecomposedTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!taskTitle.trim() || !decomposingReq || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.createProjectTask(detail.project.id, {
        title: taskTitle.trim(),
        description: taskDescription.trim(),
        status: "todo",
        priority: taskPriority,
        links: [
          {
            linkType: "requirement",
            targetId: decomposingReq.id,
          },
        ],
      });
      // 将需求状态由 draft 自动置为 ready（若合适）
      if (decomposingReq.status === "draft") {
        await api.updateProjectRequirement(detail.project.id, decomposingReq.id, {
          status: "ready",
        });
      }
      setDecomposingReq(null);
      await onChanged();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDelegateToAgent = (req: RequirementItem) => {
    openAgentPanel();
    setTimeout(() => {
      window.dispatchEvent(
        new CustomEvent("tlb:agent-draft", {
          detail: {
            text: `请审阅并协助推进当前项目的需求「${req.reqNo}: ${req.title}」。\n\n需求说明：\n${req.description || "（暂无详细说明）"}\n\n验收标准：\n${req.acceptanceCriteria || "（暂无验收标准）"}`,
          },
        }),
      );
    }, 50);
  };

  return (
    <div className="flex flex-col h-full overflow-hidden bg-background">
      {/* 顶部工具筛选栏 */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3 border-b border-outline-variant/20 bg-surface/60 backdrop-blur">
        <div className="flex items-center gap-3 flex-1 min-w-[280px]">
          <div className="relative flex-1 max-w-sm">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant/40" size={14} />
            <input
              type="text"
              placeholder="搜索需求编号或标题..."
              value={search}
              onChange={(e) => {
                setPage(1);
                setSearch(e.target.value);
              }}
              className="w-full pl-9 pr-3 py-1.5 text-xs bg-surface-container border border-outline-variant/30 rounded-lg focus:outline-none focus:border-primary text-on-surface"
            />
          </div>

          <select
            value={priorityFilter}
            onChange={(e) => {
              setPage(1);
              setPriorityFilter(e.target.value);
            }}
            className="px-2.5 py-1.5 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary"
          >
            <option value="all">所有优先级</option>
            {PRIORITIES.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>

          <select
            value={statusFilter}
            onChange={(e) => {
              setPage(1);
              setStatusFilter(e.target.value);
            }}
            className="px-2.5 py-1.5 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary"
          >
            <option value="all">所有状态</option>
            {STATUSES.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
        </div>

        <button
          onClick={handleOpenCreate}
          className="flex items-center gap-1.5 px-3 py-1.5 bg-primary text-on-primary rounded-lg text-xs font-medium hover:opacity-90 transition-opacity shadow-sm"
        >
          <Plus size={14} />
          <span>新建需求</span>
        </button>
      </div>

      {error && (
        <div className="mx-6 mt-3 px-3 py-2 bg-error/10 border border-error/20 rounded-lg text-xs text-error flex items-center gap-2">
          <AlertCircle size={14} />
          <span className="flex-1">{error}</span>
          <button onClick={() => setError(null)} className="text-error/70 hover:text-error">
            <X size={12} />
          </button>
        </div>
      )}

      {/* 需求列表区 */}
      <div className="flex-1 overflow-y-auto px-6 py-4 space-y-3">
        {filteredRequirements.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-64 text-on-surface-variant/50 border border-dashed border-outline-variant/30 rounded-2xl p-8">
            <ListTodo size={36} className="mb-3 stroke-1 text-primary/40" />
            <p className="text-sm font-medium text-on-surface">暂无匹配的需求</p>
            <p className="text-xs text-on-surface-variant mt-1">
              通过需求管理沉淀功能特性、用户故事与验收标准，并拆解为看板任务。
            </p>
            <button
              onClick={handleOpenCreate}
              className="mt-4 px-3 py-1.5 bg-surface-container-high hover:bg-surface-container border border-outline-variant/30 text-xs rounded-lg text-on-surface transition-colors"
            >
              新建第一个需求
            </button>
          </div>
        ) : (
          pagedRequirements.items.map((req) => {
            const isExpanded = expandedIds.has(req.id);
            const reqTasks = tasksByReqId.get(req.id) || [];
            const doneTasks = reqTasks.filter((t) => t.status === "done").length;
            const priorityMeta = PRIORITIES.find((p) => p.id === req.priority) || PRIORITIES[1];
            const statusMeta =
              STATUSES.find((s) => s.id === normalizeRequirementStatus(req.status)) || STATUSES[0];

            return (
              <div
                key={req.id}
                className="bg-surface border border-outline-variant/30 rounded-xl overflow-hidden shadow-xs hover:border-outline-variant/50 transition-colors"
              >
                {/* 需求主卡片 */}
                <div className="p-4 flex items-start gap-3">
                  <button
                    onClick={() => toggleExpand(req.id)}
                    className="mt-0.5 p-1 text-on-surface-variant/50 hover:text-on-surface rounded transition-colors"
                  >
                    {isExpanded ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                  </button>

                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2 mb-1.5">
                      <span className="font-mono text-2xs font-semibold px-1.5 py-0.5 rounded bg-surface-container-high border border-outline-variant/30 text-primary">
                        {req.reqNo}
                      </span>
                      <span className={`text-2xs font-medium px-2 py-0.5 rounded-full border ${priorityMeta.badge}`}>
                        {priorityMeta.label}
                      </span>
                      <span className={`text-2xs font-medium px-2 py-0.5 rounded-full ${statusMeta.badge}`}>
                        {statusMeta.label}
                      </span>
                      {reqTasks.length > 0 && (
                        <span className="text-2xs text-on-surface-variant/70 bg-surface-container px-2 py-0.5 rounded-full">
                          任务 {doneTasks}/{reqTasks.length} 完成
                        </span>
                      )}
                    </div>

                    <h3 className="text-sm font-semibold text-on-surface truncate">{req.title}</h3>
                    {req.description && (
                      <p className="text-xs text-on-surface-variant/80 mt-1 line-clamp-2 leading-relaxed">
                        {req.description}
                      </p>
                    )}
                  </div>

                  {/* 快捷动作组 */}
                  <div className="flex items-center gap-1.5">
                    <button
                      onClick={() => handleOpenDecompose(req)}
                      title="拆解为看板任务"
                      className="flex items-center gap-1 px-2.5 py-1 bg-surface-container text-primary hover:bg-primary/10 rounded-lg text-xs transition-colors"
                    >
                      <Plus size={13} />
                      <span>拆解任务</span>
                    </button>
                    <button
                      onClick={() => handleDelegateToAgent(req)}
                      title="呼出 Agent 推进此需求"
                      className="p-1.5 text-on-surface-variant/60 hover:text-purple-500 rounded-lg hover:bg-purple-500/10 transition-colors"
                    >
                      <Bot size={15} />
                    </button>
                    <button
                      onClick={() => handleOpenEdit(req)}
                      title="编辑需求"
                      className="p-1.5 text-on-surface-variant/60 hover:text-on-surface rounded-lg hover:bg-surface-container transition-colors"
                    >
                      <Pencil size={14} />
                    </button>
                    <button
                      onClick={() => setPendingDeleteId(req.id)}
                      title="删除需求"
                      className="p-1.5 text-on-surface-variant/60 hover:text-error rounded-lg hover:bg-error/10 transition-colors"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>

                {/* 展开的详情面板 */}
                {isExpanded && (
                  <div className="px-5 pb-4 pt-1 bg-surface-container-lowest/50 border-t border-outline-variant/15 space-y-3">
                    {req.acceptanceCriteria && (
                      <div className="text-xs space-y-1">
                        <div className="font-medium text-on-surface flex items-center gap-1.5">
                          <CheckCircle2 size={13} className="text-emerald-500" />
                          <span>验收标准 (Acceptance Criteria)</span>
                        </div>
                        <div className="p-3 bg-surface rounded-lg border border-outline-variant/20 text-on-surface-variant text-xs whitespace-pre-wrap leading-relaxed">
                          {req.acceptanceCriteria}
                        </div>
                      </div>
                    )}

                    {/* 关联的看板任务列表 */}
                    <div className="text-xs space-y-1.5">
                      <div className="font-medium text-on-surface flex items-center justify-between">
                        <span className="flex items-center gap-1.5">
                          <ListTodo size={13} className="text-primary" />
                          <span>关联任务 ({reqTasks.length})</span>
                        </span>
                        <button
                          onClick={() => handleOpenDecompose(req)}
                          className="text-primary hover:underline text-2xs"
                        >
                          + 添加子任务
                        </button>
                      </div>

                      {reqTasks.length === 0 ? (
                        <p className="text-2xs text-on-surface-variant/60 italic">尚未拆解任何看板任务</p>
                      ) : (
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                          {reqTasks.map((t) => (
                            <div
                              key={t.id}
                              className="flex items-center justify-between p-2.5 bg-surface border border-outline-variant/20 rounded-lg text-xs"
                            >
                              <div className="flex items-center gap-2 truncate">
                                <span
                                  className={`w-1.5 h-1.5 rounded-full ${
                                    t.status === "done"
                                      ? "bg-emerald-500"
                                      : t.status === "in_progress"
                                      ? "bg-amber-500"
                                      : "bg-outline"
                                  }`}
                                />
                                <span className="text-on-surface truncate">{t.title}</span>
                              </div>
                              <span className="text-2xs font-mono text-on-surface-variant/60 uppercase">
                                {t.status}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {filteredRequirements.length > 0 && (
        <Pagination
          page={pagedRequirements.page}
          pageCount={pagedRequirements.pageCount}
          total={pagedRequirements.total}
          start={pagedRequirements.start}
          end={pagedRequirements.end}
          pageSize={pageSize}
          onPageChange={setPage}
          onPageSizeChange={(size) => {
            setPageSize(size);
            setPage(1);
          }}
        />
      )}

      {/* 新建 / 编辑需求弹窗 */}
      {(isCreating || editReq) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4">
          <div className="w-full max-w-lg bg-surface border border-outline-variant/30 rounded-2xl shadow-xl overflow-hidden flex flex-col">
            <div className="flex items-center justify-between px-6 py-4 border-b border-outline-variant/20">
              <h3 className="text-base font-semibold text-on-surface">
                {editReq ? "编辑需求" : "新建需求"}
              </h3>
              <button
                onClick={() => {
                  setIsCreating(false);
                  setEditReq(null);
                }}
                className="text-on-surface-variant/60 hover:text-on-surface"
              >
                <X size={16} />
              </button>
            </div>

            <form onSubmit={handleSaveRequirement} className="p-6 space-y-4 overflow-y-auto max-h-[80vh]">
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-2xs font-medium text-on-surface-variant mb-1">需求编号</label>
                  <input
                    type="text"
                    value={formReqNo}
                    onChange={(e) => setFormReqNo(e.target.value)}
                    placeholder="REQ-1"
                    className="w-full px-3 py-1.5 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary font-mono"
                  />
                </div>
                <div>
                  <label className="block text-2xs font-medium text-on-surface-variant mb-1">优先级</label>
                  <select
                    value={formPriority}
                    onChange={(e) => setFormPriority(e.target.value as RequirementPriority)}
                    className="w-full px-3 py-1.5 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary"
                  >
                    {PRIORITIES.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-2xs font-medium text-on-surface-variant mb-1">状态</label>
                  <select
                    value={formStatus}
                    onChange={(e) => setFormStatus(e.target.value as RequirementStatus)}
                    className="w-full px-3 py-1.5 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary"
                  >
                    {STATUSES.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-2xs font-medium text-on-surface-variant mb-1">
                  需求标题 <span className="text-red-500">*</span>
                </label>
                <input
                  type="text"
                  required
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  placeholder="例如：支持工作区与项目统一"
                  className="w-full px-3 py-1.5 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary"
                />
              </div>

              <div>
                <label className="block text-2xs font-medium text-on-surface-variant mb-1">
                  详细描述 / 用户故事 (User Story)
                </label>
                <textarea
                  rows={4}
                  value={formDescription}
                  onChange={(e) => setFormDescription(e.target.value)}
                  placeholder="作为 [用户角色]，我希望 [系统行为]，以便于 [业务收益]..."
                  className="w-full p-3 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary resize-none leading-relaxed"
                />
              </div>

              <div>
                <label className="block text-2xs font-medium text-on-surface-variant mb-1">
                  验收标准 (Acceptance Criteria)
                </label>
                <textarea
                  rows={3}
                  value={formCriteria}
                  onChange={(e) => setFormCriteria(e.target.value)}
                  placeholder="- [ ] 满足条件一&#10;- [ ] 满足条件二"
                  className="w-full p-3 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary resize-none leading-relaxed font-mono"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => {
                    setIsCreating(false);
                    setEditReq(null);
                  }}
                  className="px-4 py-1.5 text-xs text-on-surface-variant hover:text-on-surface"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={busy || !formTitle.trim()}
                  className="flex items-center gap-1.5 px-4 py-1.5 bg-primary text-on-primary rounded-lg text-xs font-medium hover:opacity-90 transition-opacity disabled:opacity-50"
                >
                  {busy && <Loader2 size={12} className="animate-spin" />}
                  <span>保存</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* 拆解任务弹窗 */}
      {decomposingReq && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4">
          <div className="w-full max-w-md bg-surface border border-outline-variant/30 rounded-2xl shadow-xl overflow-hidden flex flex-col">
            <div className="flex items-center justify-between px-6 py-4 border-b border-outline-variant/20">
              <h3 className="text-sm font-semibold text-on-surface">
                拆解为看板任务 · <span className="text-primary font-mono">{decomposingReq.reqNo}</span>
              </h3>
              <button onClick={() => setDecomposingReq(null)} className="text-on-surface-variant/60 hover:text-on-surface">
                <X size={16} />
              </button>
            </div>

            <form onSubmit={handleCreateDecomposedTask} className="p-6 space-y-4">
              <div>
                <label className="block text-2xs font-medium text-on-surface-variant mb-1">任务名称</label>
                <input
                  type="text"
                  required
                  value={taskTitle}
                  onChange={(e) => setTaskTitle(e.target.value)}
                  className="w-full px-3 py-1.5 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary"
                />
              </div>

              <div>
                <label className="block text-2xs font-medium text-on-surface-variant mb-1">优先级</label>
                <select
                  value={taskPriority}
                  onChange={(e) => setTaskPriority(Number(e.target.value))}
                  className="w-full px-3 py-1.5 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary"
                >
                  <option value={2}>高优先级 (High)</option>
                  <option value={1}>中优先级 (Medium)</option>
                  <option value={0}>普通优先级 (Normal)</option>
                </select>
              </div>

              <div>
                <label className="block text-2xs font-medium text-on-surface-variant mb-1">任务说明</label>
                <textarea
                  rows={3}
                  value={taskDescription}
                  onChange={(e) => setTaskDescription(e.target.value)}
                  className="w-full p-3 text-xs bg-surface-container border border-outline-variant/30 rounded-lg text-on-surface focus:outline-none focus:border-primary resize-none leading-relaxed"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setDecomposingReq(null)}
                  className="px-4 py-1.5 text-xs text-on-surface-variant hover:text-on-surface"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={busy || !taskTitle.trim()}
                  className="flex items-center gap-1.5 px-4 py-1.5 bg-primary text-on-primary rounded-lg text-xs font-medium hover:opacity-90 transition-opacity disabled:opacity-50"
                >
                  {busy && <Loader2 size={12} className="animate-spin" />}
                  <span>加入任务看板</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* 删除确认弹窗 */}
      {pendingDeleteId !== null && (
        <ConfirmDialog
          title="删除需求"
          message="确认要删除此需求吗？删除后不可恢复，但已拆解的看板任务仍将保留。"
          confirmLabel="删除"
          cancelLabel="取消"
          busy={busy}
          onConfirm={() => {
            if (pendingDeleteId) void handleDelete(pendingDeleteId);
          }}
          onCancel={() => setPendingDeleteId(null)}
        />
      )}
    </div>
  );
}
