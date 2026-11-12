import { useId, useState, type CSSProperties, type FormEvent } from "react";
import { Archive, Bot, CheckCircle2, ChevronDown, Circle, Flag, Inbox, ListTodo, MessageCircle, Plus, Search, Target, ToggleLeft, ToggleRight, X } from "lucide-react";
import type { ProjectSummary } from "../../types";
import { mutateCompanionGoal, type CompanionDesire, type CompanionGoal, type CompanionGoalAgenda,
  type CompanionGoalMutation } from "./companionMessagesClient";
import { CompanionGoalPolicyEditor } from "./CompanionGoalPolicyEditor";
import { CompanionDecisionInbox } from "./CompanionDecisionInbox";
import "./companionGoals.css";

const STATUS: Record<string, string> = {
  proposed: "待确认", active: "已启用", paused: "已停止", completed: "已验收", ended: "已结束",
  ready: "排队中", running: "执行中", evaluating: "待 B 验收", waiting: "等待条件", cancelled: "已调整", awaiting_decision: "待你决定",
};

export function CompanionGoalPanel({ agenda, projects, onChange, onClose, onOpenTask, onOpenGoal }: {
  agenda: CompanionGoalAgenda; projects: ProjectSummary[]; onChange: (state: CompanionDesire) => void;
  onClose: () => void; onOpenTask: (taskId: string) => void;
  onOpenGoal?: (conversationId: string) => void;
}) {
  const formId = useId();
  type View = "all" | "default" | "user" | "tasks" | "archive" | "decisions";
  const [view, setView] = useState<View>("all");
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const archived = (goal: CompanionGoal) => ["completed", "ended"].includes(goal.status);
  // 停滞只表示「agent 该动却没动」，人对人的等待不会进这个分支。
  const stalledFor = (seconds?: number | null) => {
    if (!seconds) return "";
    if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))} 分钟`;
    return `${(seconds / 3600).toFixed(1)} 小时`;
  };
  const views = [
    { id: "decisions" as const, label: "待你决定", icon: Inbox, count: agenda.pending_decision_count ?? 0 },
    { id: "all" as const, label: "目标总览", icon: Target, count: agenda.goals.filter((g) => !archived(g)).length },
    { id: "default" as const, label: "系统默认", icon: Bot, count: agenda.goals.filter((g) => g.source === "default" && !archived(g)).length },
    { id: "user" as const, label: "用户目标", icon: Flag, count: agenda.goals.filter((g) => g.source === "user" && !archived(g)).length },
    { id: "tasks" as const, label: "子任务看板", icon: ListTodo, count: agenda.goals.filter((g) => !archived(g)).reduce((n, g) => n + g.nodes.filter((node) => !["completed", "cancelled"].includes(node.status)).length, 0) },
    { id: "archive" as const, label: "历史归档", icon: Archive, count: agenda.goals.filter((g) => archived(g) || g.phase_history?.length).length },
  ];
  const visible = agenda.goals.filter((goal) => {
    if (view === "archive" ? !(archived(goal) || goal.phase_history?.length) : archived(goal)) return false;
    if (view === "tasks" && !goal.nodes.some((node) => !["completed", "cancelled"].includes(node.status))) return false;
    if ((view === "default" || view === "user") && goal.source !== view) return false;
    const text = [goal.statement, goal.success_signal, ...goal.nodes.map((node) => node.title)].join(" ").toLocaleLowerCase();
    return text.includes(query.trim().toLocaleLowerCase());
  });
  function toggle(goalId: string) {
    setCollapsed((previous) => { const next = new Set(previous); if (next.has(goalId)) next.delete(goalId); else next.add(goalId); return next; });
  }
  const [editingPolicy, setEditingPolicy] = useState<CompanionGoal | null>(null);
  const [editing, setEditing] = useState<CompanionGoal | "new" | null>(null);
  const [statement, setStatement] = useState("");
  const [criterion, setCriterion] = useState("");
  const [projectId, setProjectId] = useState("");
  const [priority, setPriority] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  function edit(goal: CompanionGoal | "new") {
    setEditing(goal); setError("");
    setStatement(goal === "new" ? "" : goal.statement);
    setCriterion(goal === "new" ? "" : goal.success_signal);
    setProjectId(goal === "new" ? "" : goal.project_id ?? "");
    setPriority(goal === "new" ? 0 : goal.priority);
  }
  async function mutate(payload: CompanionGoalMutation) {
    setBusy(true); setError("");
    try {
      onChange(await mutateCompanionGoal(payload)); setEditing(null); setEditingPolicy(null);
      if (payload.operation === "create") { setView("user"); setQuery(""); }
    }
    catch (cause) { setError(`${cause instanceof Error ? cause.message : String(cause)}。请刷新目标状态后重试。`); }
    finally { setBusy(false); }
  }
  function save(event: FormEvent) {
    event.preventDefault();
    if (!editing || !statement.trim() || !criterion.trim()) return;
    void mutate({ operation: editing === "new" ? "create" : "update",
      ...(editing === "new" ? {} : { goal_id: editing.goal_id, version: editing.version }),
      statement: statement.trim(), success_signal: criterion.trim(), project_id: projectId || null, priority });
  }
  return <section className="companion-goals" aria-label="B 长期目标管理">
    <aside className="companion-goals__sidebar" aria-label="目标视图">
      <div className="companion-goals__sidebar-title">目标与任务</div>
      <nav>{views.map(({ id, label, icon: Icon, count }) => <button type="button" key={id} aria-current={view === id ? "page" : undefined}
        onClick={() => setView(id)}><Icon size={17} /><span>{label}</span><small>{count}</small></button>)}</nav>
      <div className="companion-goals__sidebar-note"><p>按目标启用</p><span>仅推进已启用的目标。多个目标启用时用户目标优先，系统默认目标也会获得执行机会。</span></div>
      <button type="button" className="companion-goals__back" onClick={onClose}><MessageCircle size={16} />返回协作对话</button>
    </aside>
    <div className="companion-goals__main">
      <header className="companion-goals__header"><h2>目标管理</h2>
        <div className="companion-goals__header-actions"><label className="companion-goals__search"><Search size={16} aria-hidden="true" />
          <input type="search" aria-label="搜索目标或子任务" placeholder="搜索目标或子任务…" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
          <button type="button" className="companion-goals__primary" disabled={busy} onClick={() => edit("new")}><Plus size={16} />新建长期目标</button></div>
      </header>
      <div className="companion-goals__scroll">
        {view === "decisions" && <><CompanionDecisionInbox decisions={agenda.decisions ?? []} goals={agenda.goals} query={query} busy={busy} onDecide={mutate} />{error && <p role="alert" className="companion-goals__error">{error}</p>}</>}
        {view !== "decisions" && <>
        <div className="companion-goals__toolbar"><h3>{views.find((item) => item.id === view)?.label}<span>{visible.length} 个目标</span></h3>
          <div><span className="companion-goals__telemetry">主 Agent 观察 {agenda.observation_count} 条 · A 运行 {agenda.queue?.running ?? 0} · 排队 {agenda.queue?.queued ?? 0} · 每目标上限 {agenda.a_concurrency_limit}</span>
            {view !== "tasks" && visible.length > 0 && <button type="button" onClick={() => setCollapsed(visible.every((goal) => collapsed.has(goal.goal_id)) ? new Set() : new Set(visible.map((goal) => goal.goal_id)))}>
              <ChevronDown size={14} />{visible.every((goal) => collapsed.has(goal.goal_id)) ? "全部展开" : "全部收起"}</button>}</div>
        </div>
        {agenda.scheduling && <details className="companion-goals__scheduling">
          <summary>调度详情 · 在已启用目标间分配机会</summary>
          <p>两组都有可执行工作时，按用户组 {agenda.scheduling.user_weight} 次、系统默认组 {agenda.scheduling.default_weight} 次分配机会。无可执行工作时让出份额；此比例不代表耗时或费用。</p>
          <p>用户组内结合优先级与等待轮数选择，每等待 {agenda.scheduling.aging_every} 次接纳增加一档优先级。</p>
          <dl>{(["b", "a"] as const).map((lane) => {
            const state = agenda.scheduling!.lanes[lane];
            return <div key={lane}><dt>{lane === "b" ? "B 认知轮" : "A 任务领取"}</dt>
              <dd>用户 {state.totals.user?.admissions ?? 0} 次 · 系统默认 {state.totals.default?.admissions ?? 0} 次</dd>
              <dd>{state.last_dispatch ? `最近选择：${state.last_dispatch.reason}` : "尚未接纳执行"}</dd></div>;
          })}</dl>
        </details>}
        {error && <p role="alert" className="companion-goals__error">{error}</p>}
        {editingPolicy && <CompanionGoalPolicyEditor key={editingPolicy.goal_id} goal={editingPolicy} projects={projects} busy={busy} onSave={mutate} onClose={() => setEditingPolicy(null)} />}
        {editing && <form onSubmit={save} aria-label="编辑长期目标" className="companion-goals__editor">
          {editing === "new" && <p>保存后保持停止；你可以单独启用此目标开始测试。</p>}
          <div className="companion-goals__editor-heading"><h3>{editing === "new" ? "新建长期目标" : "编辑长期目标"}</h3><button type="button" aria-label="取消编辑" disabled={busy} onClick={() => setEditing(null)}><X size={16} /></button></div>
          <label htmlFor={`${formId}-statement`}>目标</label><textarea id={`${formId}-statement`} autoFocus required maxLength={2000}
            value={statement} onChange={(e) => setStatement(e.target.value)} disabled={busy} rows={2} />
          <label htmlFor={`${formId}-criterion`}>怎样算完成</label><textarea id={`${formId}-criterion`} required maxLength={2000}
            value={criterion} onChange={(e) => setCriterion(e.target.value)} disabled={busy} rows={2} />
          <div className="companion-goals__fields"><label>项目范围<select value={projectId} disabled={busy} onChange={(e) => setProjectId(e.target.value)}>
            <option value="">由 B 按子目标选择</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
          </select></label><label>优先级<input type="number" min={-10} max={10} value={priority} disabled={busy}
            onChange={(e) => setPriority(Number(e.target.value))} /></label></div>
          <div className="companion-goals__actions"><button type="submit" className="companion-goals__primary" disabled={busy || !statement.trim() || !criterion.trim()}>{busy ? "保存中…" : "保存目标"}</button>
            <button type="button" disabled={busy} onClick={() => setEditing(null)}>取消</button></div>
        </form>}
        {visible.length === 0 && <div className="companion-goals__empty"><Target size={28} /><h3>{query ? "没有匹配的目标" : view === "archive" ? "还没有归档目标" : view === "tasks" ? "没有待推进的子任务" : "这里还没有目标"}</h3>
          <p>{query ? "试试其他关键词，或切换左侧视图。" : view === "archive" ? "已验收和已结束的目标会保留在这里。" : view === "tasks" ? "B 拆解目标后，待执行和待验收的子任务会显示在这里。" : "新建一个长期目标，写清完成标准，B 会将它拆解为可执行的子目标。"}</p></div>}
        <div className="companion-goals__list">{visible.map((goal) => {
          const nodes = goal.nodes.filter((node) => node.status !== "cancelled");
          const done = nodes.filter((node) => node.status === "completed").length;
          const isCollapsed = view !== "tasks" && collapsed.has(goal.goal_id);
          return <article key={goal.goal_id} className={goal.source === "default" ? "is-default" : "is-user"}>
            {goal.a_capacity && <p className="companion-goals__telemetry">A 在途 {goal.a_capacity.running}/{goal.a_capacity.limit} · 排队 {goal.a_capacity.queued}{!!goal.a_capacity.model_waiting && ` · ${goal.a_capacity.model_waiting} 个等待模型容量`}{goal.a_capacity.waiting_reasons.map((reason) => ` · ${{ capacity: "等待执行名额", workspace: "等待共享工作区", scheduler: "等待调度" }[reason] ?? reason}`).join("")}</p>}
            <div className="companion-goals__goal-head">
              <button type="button" className="companion-goals__disclosure" aria-expanded={!isCollapsed} aria-controls={`${formId}-${goal.goal_id}`} aria-label={`${isCollapsed ? "展开" : "收起"}目标：${goal.statement}`} onClick={() => toggle(goal.goal_id)} disabled={view === "tasks"}><ChevronDown size={16} className={isCollapsed ? "is-collapsed" : ""} /></button>
              <div className="companion-goals__goal-title"><div><span className="companion-goals__source">{goal.source === "default" ? "系统默认 · 持续改进" : "用户目标"}</span>
                {agenda.focus_goal_id === goal.goal_id && <span className="companion-goals__focus">当前调度</span>}</div><h3>{goal.statement}</h3></div>
              {nodes.length > 0 && <div className="companion-goals__progress"><span>{done}/{nodes.length}</span><progress aria-label={`${goal.statement}的子目标验收进度`} value={done} max={nodes.length} /></div>}
              {goal.status === "active" && goal.stage === "awaiting_decision" && <span className="companion-goals__status">待你决定</span>}
              {goal.progress?.state === "stalled" && <span className="companion-goals__status" data-status="stalled" title={`声称在工作但已 ${stalledFor(goal.progress.since_progress_seconds)} 无进展：${goal.progress.waiting_for?.reason ?? ""}`}>停滞 {stalledFor(goal.progress.since_progress_seconds)}</span>}
              {["active", "paused"].includes(goal.status) ? <button type="button" role="switch"
                aria-label={`自主推进：${goal.statement}`} aria-checked={goal.status === "active"} disabled={busy}
                className="companion-goals__run-switch" title="仅控制此目标；停止后保留进度，取消该目标正在运行的 B/A 任务。"
                onClick={() => void mutate({ operation: goal.status === "active" ? "pause" : "resume", goal_id: goal.goal_id, version: goal.version })}>
                {goal.status === "active" ? <ToggleRight size={22} aria-hidden="true" /> : <ToggleLeft size={22} aria-hidden="true" />}
                {goal.status === "active" ? "启用" : "停止"}
              </button> : <span className="companion-goals__status" data-status={goal.status}>{STATUS[goal.status] ?? goal.status}</span>}
            </div>
            {!isCollapsed && <div id={`${formId}-${goal.goal_id}`}>
              {view !== "tasks" && <div className="companion-goals__description"><p>完成标准：{goal.success_signal}</p>
                {goal.reason && <p>当前：{goal.reason}</p>}
                <div className="companion-goals__actions"><button type="button" disabled={busy || ["ended", "completed"].includes(goal.status)} onClick={() => { setEditing(null); setEditingPolicy(goal); }}>配置行动规则</button>
                  {goal.conversation_id && onOpenGoal && goal.status !== "proposed" && <button type="button" onClick={() => onOpenGoal(goal.conversation_id!)}>进入目标对话</button>}
                  <span>文件写入：{goal.policy?.file_write === "deny" ? "只读" : goal.policy?.file_write === "ask" ? "先询问" : "范围内常规文件可自主修改"}</span></div>
                {goal.source === "user" && <div className="companion-goals__actions">
                  {goal.status === "proposed" ? <button type="button" disabled={busy} onClick={() => void mutate({ operation: "confirm", goal_id: goal.goal_id, version: goal.version })}>确认启用</button>
                    : ["active", "paused"].includes(goal.status) && <button type="button" disabled={busy} onClick={() => edit(goal)}>编辑</button>}
                  {!["ended", "completed"].includes(goal.status) && <button type="button" disabled={busy} onClick={() => void mutate({ operation: "end", goal_id: goal.goal_id, version: goal.version })}>{goal.status === "proposed" ? "不采用" : "结束目标"}</button>}
                </div>}
              </div>}
              {goal.nodes.length > 0 ? <ul aria-label={`${goal.statement}的子目标`}>{goal.nodes.filter((node) => view !== "tasks" || !["completed", "cancelled"].includes(node.status)).map((node) => <li key={node.node_id}
                style={{ "--goal-depth": Math.max(0, node.depth - 1) } as CSSProperties}>
                <div className="companion-goals__node-row">{node.status === "completed" ? <CheckCircle2 size={17} className="is-complete" /> : <Circle size={17} />}
                  <strong>{node.title}</strong><span className="companion-goals__assignee">{node.task_id ? "A 智能体" : "B 智能体"}</span>
                  <span className="companion-goals__status" data-status={node.status}>{STATUS[node.status] ?? node.status}</span></div>
                <details className="companion-goals__node-detail"><summary>验收与执行依据</summary><p>验收：{node.success_signal}</p>{node.reason && <p>{node.reason}</p>}
                  <p>项目：{projects.find((p) => p.id === node.project_id)?.title ?? node.project_id ?? "待 B 确定"}</p>
                  <p>执行方式：{node.access_mode === "read_only" ? "受限只读，可与独立只读任务并行" : "共享工作区独占执行"}</p>
                  <p>依赖：{node.dependencies.map((id) => goal.nodes.find((n) => n.node_id === id)?.title ?? id).join("、") || "无"}</p>
                  {node.evidence.map((ref) => <code key={ref}>{ref}</code>)}</details>
                {node.task_id && <button type="button" className="companion-goals__task-link" onClick={() => onOpenTask(node.task_id!)}>查看 A 任务与执行记录</button>}
              </li>)}</ul> : <p className="companion-goals__awaiting">{goal.status === "proposed" ? "确认后 B 才会拆解和推进。" : goal.status === "paused" ? "已停止。启用此目标后，B 会接着已有进度分析和执行；其他目标不受影响。" : goal.source === "default" ? "等待真实运行证据，不根据项目数量制造任务。" : "B 将先拆解子目标，再逐步执行。"}</p>}
              {view !== "tasks" && <div className="companion-goals__review">
                {Boolean(goal.phase_history?.length) && <details><summary>已归档执行阶段（{goal.phase_history!.length}）</summary>
                  <p>旧阶段保留供查阅，不会自动带入新阶段的执行上下文。</p>
                  {goal.phase_history!.map((phase) => {
                    const snapshot = phase.snapshot;
                    return <section key={phase.phase_id}>
                      <h4>阶段 {phase.revision} · {phase.reason}</h4><p>{snapshot?.goal?.statement ?? "（该阶段没有保存快照）"}</p>
                      <p>完成标准：{snapshot?.goal?.success_signal ?? "未记录"}</p>
                      {phase.archived_at ? <time dateTime={new Date(phase.archived_at * 1000).toISOString()}>{new Date(phase.archived_at * 1000).toLocaleString()}</time> : null}
                      <ul>{(snapshot?.nodes ?? []).map((node) => <li key={node.node_id}>{node.title} · {STATUS[node.status] ?? node.status}
                        {node.task_id && <button type="button" onClick={() => onOpenTask(node.task_id!)}>查看历史任务</button>}</li>)}</ul>
                    </section>;
                  })}</details>}
                {agenda.issues.some((issue) => issue.goal_id === goal.goal_id) && <details><summary>发现的问题</summary>
                  {agenda.issues.filter((issue) => issue.goal_id === goal.goal_id).map((issue) => <div key={issue.issue_id}><strong>{issue.title}</strong><p>{issue.rationale}</p><p>验证：{issue.verification}</p></div>)}</details>}
                {agenda.evaluations.some((e) => e.goal_id === goal.goal_id) && <details><summary>最近评估与调整</summary>
                  <ol>{agenda.evaluations.filter((e) => e.goal_id === goal.goal_id).slice(0, 5).map((e) => <li key={e.seq}>{e.reason}{e.run_id && <code>运行 {e.run_id}</code>}</li>)}</ol></details>}
              </div>}
            </div>}
          </article>;
        })}</div>
        </>}
      </div>
    </div>
  </section>;
}
