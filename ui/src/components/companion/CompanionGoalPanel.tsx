import { useId, useState, type CSSProperties, type FormEvent } from "react";
import { Plus, X } from "lucide-react";
import type { ProjectSummary } from "../../types";
import { mutateCompanionGoal, type CompanionDesire, type CompanionGoal, type CompanionGoalAgenda,
  type CompanionGoalMutation } from "./companionMessagesClient";
import "./companionGoals.css";

const STATUS: Record<string, string> = {
  proposed: "待确认", active: "已启用", paused: "已暂停", completed: "已验收", ended: "已结束",
  ready: "排队中", running: "执行中", evaluating: "待 B 验收", waiting: "等待条件", cancelled: "已调整",
};

export function CompanionGoalPanel({ agenda, projects, onChange, onClose, onOpenTask }: {
  agenda: CompanionGoalAgenda; projects: ProjectSummary[]; onChange: (state: CompanionDesire) => void;
  onClose: () => void; onOpenTask: (taskId: string) => void;
}) {
  const formId = useId();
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
    try { onChange(await mutateCompanionGoal(payload)); setEditing(null); }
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
    <header><div><h2>长期目标</h2><p>用户目标优先；没有可推进的用户目标时，B 观察主智能体运行并改进系统。</p></div>
      <button type="button" aria-label="关闭目标管理" onClick={onClose}><X size={16} /></button></header>
    <div className="companion-goals__toolbar"><span>主 Agent 观察 {agenda.observation_count} 条 · A {agenda.queue?.running ?? 0}/{agenda.a_concurrency_limit} · 排队 {agenda.queue?.queued ?? 0}</span>
      <button type="button" disabled={busy} onClick={() => edit("new")}><Plus size={14} />新建长期目标</button></div>
    {error && <p role="alert" className="companion-goals__error">{error}</p>}
    {editing && <form onSubmit={save} aria-label="编辑长期目标">
      <label htmlFor={`${formId}-statement`}>目标</label><textarea id={`${formId}-statement`} required maxLength={2000}
        value={statement} onChange={(e) => setStatement(e.target.value)} disabled={busy} rows={2} />
      <label htmlFor={`${formId}-criterion`}>怎样算完成</label><textarea id={`${formId}-criterion`} required maxLength={2000}
        value={criterion} onChange={(e) => setCriterion(e.target.value)} disabled={busy} rows={2} />
      <div className="companion-goals__fields"><label>项目范围<select value={projectId} disabled={busy} onChange={(e) => setProjectId(e.target.value)}>
        <option value="">由 B 按子目标选择</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
      </select></label><label>优先级<input type="number" min={-10} max={10} value={priority} disabled={busy}
        onChange={(e) => setPriority(Number(e.target.value))} /></label></div>
      <div className="companion-goals__actions"><button type="submit" disabled={busy || !statement.trim() || !criterion.trim()}>{busy ? "保存中…" : "保存目标"}</button>
        <button type="button" disabled={busy} onClick={() => setEditing(null)}>取消</button></div>
    </form>}
    <div className="companion-goals__list">{agenda.goals.map((goal) => <article key={goal.goal_id}>
      <div className="companion-goals__goal-head"><span>{goal.source === "default" ? "系统默认" : "用户目标"} · {STATUS[goal.status] ?? goal.status}{agenda.focus_goal_id === goal.goal_id ? " · 当前调度" : ""}</span>
        {goal.source === "user" && <div className="companion-goals__actions">
          {goal.status === "proposed" ? <button type="button" disabled={busy} onClick={() => void mutate({ operation: "confirm", goal_id: goal.goal_id, version: goal.version })}>确认启用</button>
            : ["active", "paused"].includes(goal.status) && <><button type="button" disabled={busy} onClick={() => edit(goal)}>编辑</button>
              <button type="button" disabled={busy} onClick={() => void mutate({ operation: goal.status === "active" ? "pause" : "resume", goal_id: goal.goal_id, version: goal.version })}>{goal.status === "active" ? "暂停目标" : "恢复目标"}</button></>}
          {!["ended", "completed"].includes(goal.status) && <button type="button" disabled={busy} onClick={() => void mutate({ operation: "end", goal_id: goal.goal_id, version: goal.version })}>{goal.status === "proposed" ? "不采用" : "结束目标"}</button>}
        </div>}
      </div>
      <h3>{goal.statement}</h3><p>完成标准：{goal.success_signal}</p>
      {goal.nodes.length > 0 && <p>子目标验收 {goal.nodes.filter((n) => n.status === "completed").length}/{goal.nodes.filter((n) => n.status !== "cancelled").length}</p>}
      {goal.reason && <p className="companion-goals__reason">当前：{goal.reason}</p>}
      {goal.nodes.length > 0 ? <ul aria-label={`${goal.statement}的子目标`}>{goal.nodes.map((node) => <li key={node.node_id}
        style={{ "--goal-depth": Math.max(0, node.depth - 1) } as CSSProperties}>
        <div><strong>{node.title}</strong><span>{STATUS[node.status] ?? node.status}</span></div>
        <p>验收：{node.success_signal}</p>{node.reason && <p>{node.reason}</p>}
        <details><summary>查看依据与依赖</summary><p>项目：{projects.find((p) => p.id === node.project_id)?.title ?? node.project_id ?? "待 B 确定"}</p>
          <p>依赖：{node.dependencies.map((id) => goal.nodes.find((n) => n.node_id === id)?.title ?? id).join("、") || "无"}</p>
          {node.evidence.map((ref) => <code key={ref}>{ref}</code>)}</details>
        {node.task_id && <button type="button" onClick={() => onOpenTask(node.task_id!)}>查看 A 任务与执行记录</button>}
      </li>)}</ul> : <p>{goal.status === "proposed" ? "确认后 B 才会拆解和推进。" : goal.source === "default" ? "等待真实运行证据，不根据项目数量制造任务。" : "B 将先拆解子目标，再逐步执行。"}</p>}
      {agenda.issues.some((issue) => issue.goal_id === goal.goal_id) && <details><summary>发现的问题</summary>
        {agenda.issues.filter((issue) => issue.goal_id === goal.goal_id).map((issue) => <div key={issue.issue_id}><strong>{issue.title}</strong><p>{issue.rationale}</p><p>验证：{issue.verification}</p></div>)}</details>}
      {agenda.evaluations.some((e) => e.goal_id === goal.goal_id) && <details><summary>最近评估与调整</summary>
        <ol>{agenda.evaluations.filter((e) => e.goal_id === goal.goal_id).slice(0, 5).map((e) => <li key={e.seq}>{e.reason}{e.run_id && <code>运行 {e.run_id}</code>}</li>)}</ol></details>}
    </article>)}</div>
  </section>;
}
