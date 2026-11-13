import { useId, useState, type CSSProperties, type FormEvent } from "react";
import { Archive, Bot, CheckCircle2, ChevronDown, Circle, Flag, Inbox, ListTodo, MessageCircle, Plus, Search, Target, ToggleLeft, ToggleRight, X } from "lucide-react";
import { useT, type TFunction } from "../../i18n";
import type { I18nKey } from "../../i18n/types";
import type { ProjectSummary } from "../../types";
import { mutateCompanionGoal, type CompanionDesire, type CompanionGoal, type CompanionGoalAgenda,
  type CompanionGoalMutation } from "./companionMessagesClient";
import { CompanionGoalPolicyEditor } from "./CompanionGoalPolicyEditor";
import { CompanionDecisionInbox } from "./CompanionDecisionInbox";
import "./companionGoals.css";

/** 目标/子任务状态 → i18n key：文案在语言包里，这里只做「状态码 → key」的映射。 */
const STATUS_KEYS: Record<string, I18nKey> = {
  proposed: "companion.goals.status.proposed", active: "companion.goals.status.active",
  paused: "companion.goals.status.paused", completed: "companion.goals.status.completed",
  ended: "companion.goals.status.ended", ready: "companion.goals.status.ready",
  running: "companion.goals.status.running", evaluating: "companion.goals.status.evaluating",
  waiting: "companion.goals.status.waiting", cancelled: "companion.goals.status.cancelled",
  awaiting_decision: "companion.goals.status.awaiting_decision",
};

function statusLabel(t: TFunction, status: string): string {
  const key = STATUS_KEYS[status];
  return key ? t(key) : status;
}

export function CompanionGoalPanel({ agenda, projects, onChange, onClose, onOpenTask, onOpenGoal }: {
  agenda: CompanionGoalAgenda; projects: ProjectSummary[]; onChange: (state: CompanionDesire) => void;
  onClose: () => void; onOpenTask: (taskId: string) => void;
  onOpenGoal?: (conversationId: string) => void;
}) {
  const t = useT();
  const formId = useId();
  type View = "all" | "default" | "user" | "tasks" | "archive" | "decisions";
  const [view, setView] = useState<View>("all");
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const archived = (goal: CompanionGoal) => ["completed", "ended"].includes(goal.status);
  // 停滞只表示「agent 该动却没动」，人对人的等待不会进这个分支。
  const stalledFor = (seconds?: number | null) => {
    if (!seconds) return "";
    if (seconds < 3600) return t("companion.goals.stalled_minutes", { count: Math.max(1, Math.round(seconds / 60)) });
    return t("companion.goals.stalled_hours", { count: (seconds / 3600).toFixed(1) });
  };
  const views = [
    { id: "decisions" as const, label: t("companion.goals.view_decisions"), icon: Inbox, count: agenda.pending_decision_count ?? 0 },
    { id: "all" as const, label: t("companion.goals.view_all"), icon: Target, count: agenda.goals.filter((g) => !archived(g)).length },
    { id: "default" as const, label: t("companion.goals.view_default"), icon: Bot, count: agenda.goals.filter((g) => g.source === "default" && !archived(g)).length },
    { id: "user" as const, label: t("companion.goals.view_user"), icon: Flag, count: agenda.goals.filter((g) => g.source === "user" && !archived(g)).length },
    { id: "tasks" as const, label: t("companion.goals.view_tasks"), icon: ListTodo, count: agenda.goals.filter((g) => !archived(g)).reduce((n, g) => n + g.nodes.filter((node) => !["completed", "cancelled"].includes(node.status)).length, 0) },
    { id: "archive" as const, label: t("companion.goals.view_archive"), icon: Archive, count: agenda.goals.filter((g) => archived(g) || g.phase_history?.length).length },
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
    catch (cause) { setError(t("companion.goals.mutate_failed", { error: cause instanceof Error ? cause.message : String(cause) })); }
    finally { setBusy(false); }
  }
  function save(event: FormEvent) {
    event.preventDefault();
    if (!editing || !statement.trim() || !criterion.trim()) return;
    void mutate({ operation: editing === "new" ? "create" : "update",
      ...(editing === "new" ? {} : { goal_id: editing.goal_id, version: editing.version }),
      statement: statement.trim(), success_signal: criterion.trim(), project_id: projectId || null, priority });
  }
  return <section className="companion-goals" aria-label={t("companion.goals.panel_aria")}>
    <aside className="companion-goals__sidebar" aria-label={t("companion.goals.views_aria")}>
      <div className="companion-goals__sidebar-title">{t("companion.goals.sidebar_title")}</div>
      <nav>{views.map(({ id, label, icon: Icon, count }) => <button type="button" key={id} aria-current={view === id ? "page" : undefined}
        onClick={() => setView(id)}><Icon size={17} /><span>{label}</span><small>{count}</small></button>)}</nav>
      <div className="companion-goals__sidebar-note"><p>{t("companion.goals.note_title")}</p><span>{t("companion.goals.note_body")}</span></div>
      <button type="button" className="companion-goals__back" onClick={onClose}><MessageCircle size={16} />{t("companion.goals.back")}</button>
    </aside>
    <div className="companion-goals__main">
      <header className="companion-goals__header"><h2>{t("companion.goals.title")}</h2>
        <div className="companion-goals__header-actions"><label className="companion-goals__search"><Search size={16} aria-hidden="true" />
          <input type="search" aria-label={t("companion.goals.search_aria")} placeholder={t("companion.goals.search_placeholder")} value={query} onChange={(event) => setQuery(event.target.value)} /></label>
          <button type="button" className="companion-goals__primary" disabled={busy} onClick={() => edit("new")}><Plus size={16} />{t("companion.goals.create")}</button></div>
      </header>
      <div className="companion-goals__scroll">
        {view === "decisions" && <><CompanionDecisionInbox decisions={agenda.decisions ?? []} goals={agenda.goals} query={query} busy={busy} onDecide={mutate} />{error && <p role="alert" className="companion-goals__error">{error}</p>}</>}
        {view !== "decisions" && <>
        <div className="companion-goals__toolbar"><h3>{views.find((item) => item.id === view)?.label}<span>{t("companion.goals.count_goals", { count: visible.length })}</span></h3>
          <div><span className="companion-goals__telemetry">{t("companion.goals.telemetry", {
            observed: agenda.observation_count, running: agenda.queue?.running ?? 0,
            queued: agenda.queue?.queued ?? 0, limit: agenda.a_concurrency_limit })}</span>
            {view !== "tasks" && visible.length > 0 && <button type="button" onClick={() => setCollapsed(visible.every((goal) => collapsed.has(goal.goal_id)) ? new Set() : new Set(visible.map((goal) => goal.goal_id)))}>
              <ChevronDown size={14} />{visible.every((goal) => collapsed.has(goal.goal_id)) ? t("companion.goals.expand_all") : t("companion.goals.collapse_all")}</button>}</div>
        </div>
        {agenda.scheduling && <details className="companion-goals__scheduling">
          <summary>{t("companion.goals.sched_summary")}</summary>
          <p>{t("companion.goals.sched_body1", { user: agenda.scheduling.user_weight, default: agenda.scheduling.default_weight })}</p>
          <p>{t("companion.goals.sched_body2", { every: agenda.scheduling.aging_every })}</p>
          <dl>{(["b", "a"] as const).map((lane) => {
            const state = agenda.scheduling!.lanes[lane];
            return <div key={lane}><dt>{lane === "b" ? t("companion.goals.sched_lane_b") : t("companion.goals.sched_lane_a")}</dt>
              <dd>{t("companion.goals.sched_lane_totals", { user: state.totals.user?.admissions ?? 0, default: state.totals.default?.admissions ?? 0 })}</dd>
              <dd>{state.last_dispatch ? t("companion.goals.sched_last", { reason: state.last_dispatch.reason }) : t("companion.goals.sched_none")}</dd></div>;
          })}</dl>
        </details>}
        {error && <p role="alert" className="companion-goals__error">{error}</p>}
        {editingPolicy && <CompanionGoalPolicyEditor key={editingPolicy.goal_id} goal={editingPolicy} projects={projects} busy={busy} onSave={mutate} onClose={() => setEditingPolicy(null)} />}
        {editing && <form onSubmit={save} aria-label={t("companion.goals.editor_aria")} className="companion-goals__editor">
          {editing === "new" && <p>{t("companion.goals.editor_new_note")}</p>}
          <div className="companion-goals__editor-heading"><h3>{editing === "new" ? t("companion.goals.editor_new_title") : t("companion.goals.editor_edit_title")}</h3><button type="button" aria-label={t("companion.goals.editor_cancel")} disabled={busy} onClick={() => setEditing(null)}><X size={16} /></button></div>
          <label htmlFor={`${formId}-statement`}>{t("companion.goals.field_goal")}</label><textarea id={`${formId}-statement`} autoFocus required maxLength={2000}
            value={statement} onChange={(e) => setStatement(e.target.value)} disabled={busy} rows={2} />
          <label htmlFor={`${formId}-criterion`}>{t("companion.goals.field_criterion")}</label><textarea id={`${formId}-criterion`} required maxLength={2000}
            value={criterion} onChange={(e) => setCriterion(e.target.value)} disabled={busy} rows={2} />
          <div className="companion-goals__fields"><label>{t("companion.goals.field_project")}<select value={projectId} disabled={busy} onChange={(e) => setProjectId(e.target.value)}>
            <option value="">{t("companion.goals.project_auto")}</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
          </select></label><label>{t("companion.goals.field_priority")}<input type="number" min={-10} max={10} value={priority} disabled={busy}
            onChange={(e) => setPriority(Number(e.target.value))} /></label></div>
          <div className="companion-goals__actions"><button type="submit" className="companion-goals__primary" disabled={busy || !statement.trim() || !criterion.trim()}>{busy ? t("companion.goals.saving") : t("companion.goals.save")}</button>
            <button type="button" disabled={busy} onClick={() => setEditing(null)}>{t("companion.goals.cancel")}</button></div>
        </form>}
        {visible.length === 0 && <div className="companion-goals__empty"><Target size={28} /><h3>{query ? t("companion.goals.empty_no_match") : view === "archive" ? t("companion.goals.empty_archive") : view === "tasks" ? t("companion.goals.empty_tasks") : t("companion.goals.empty_none")}</h3>
          <p>{query ? t("companion.goals.empty_no_match_body") : view === "archive" ? t("companion.goals.empty_archive_body") : view === "tasks" ? t("companion.goals.empty_tasks_body") : t("companion.goals.empty_none_body")}</p></div>}
        <div className="companion-goals__list">{visible.map((goal) => {
          const nodes = goal.nodes.filter((node) => node.status !== "cancelled");
          const done = nodes.filter((node) => node.status === "completed").length;
          const isCollapsed = view !== "tasks" && collapsed.has(goal.goal_id);
          return <article key={goal.goal_id} className={goal.source === "default" ? "is-default" : "is-user"}>
            {goal.a_capacity && <p className="companion-goals__telemetry">{t("companion.goals.capacity", { running: goal.a_capacity.running, limit: goal.a_capacity.limit, queued: goal.a_capacity.queued })}{!!goal.a_capacity.model_waiting && t("companion.goals.capacity_model_wait", { count: goal.a_capacity.model_waiting })}{goal.a_capacity.waiting_reasons.map((reason) => ({
              capacity: t("companion.goals.capacity_reason_capacity"),
              workspace: t("companion.goals.capacity_reason_workspace"),
              scheduler: t("companion.goals.capacity_reason_scheduler"),
            } as Record<string, string>)[reason] ?? ` · ${reason}`).join("")}</p>}
            {goal.cost && goal.cost.runs > 0 && <p className="companion-goals__telemetry" data-testid="goal-cost">{t("companion.goals.cost", { calls: goal.cost.model_calls, input: goal.cost.input_tokens.toLocaleString(), output: goal.cost.output_tokens.toLocaleString() })}{goal.cost.measured_runs < goal.cost.runs && t("companion.goals.cost_partial", { measured: goal.cost.measured_runs, total: goal.cost.runs })}</p>}
            <div className="companion-goals__goal-head">
              <button type="button" className="companion-goals__disclosure" aria-expanded={!isCollapsed} aria-controls={`${formId}-${goal.goal_id}`} aria-label={t(isCollapsed ? "companion.goals.disclosure_expand" : "companion.goals.disclosure_collapse", { statement: goal.statement })} onClick={() => toggle(goal.goal_id)} disabled={view === "tasks"}><ChevronDown size={16} className={isCollapsed ? "is-collapsed" : ""} /></button>
              <div className="companion-goals__goal-title"><div><span className="companion-goals__source">{goal.source === "default" ? t("companion.goals.source_default") : t("companion.goals.source_user")}</span>
                {agenda.focus_goal_id === goal.goal_id && <span className="companion-goals__focus">{t("companion.goals.focus")}</span>}</div><h3>{goal.statement}</h3></div>
              {nodes.length > 0 && <div className="companion-goals__progress"><span>{done}/{nodes.length}</span><progress aria-label={t("companion.goals.progress_aria", { statement: goal.statement })} value={done} max={nodes.length} /></div>}
              {goal.status === "active" && goal.stage === "awaiting_decision" && <span className="companion-goals__status">{t("companion.goals.awaiting_decision")}</span>}
              {goal.progress?.state === "stalled" && <span className="companion-goals__status" data-status="stalled" title={t("companion.goals.stalled_title", { duration: stalledFor(goal.progress.since_progress_seconds), reason: goal.progress.waiting_for?.reason ?? "" })}>{t("companion.goals.stalled", { duration: stalledFor(goal.progress.since_progress_seconds) })}</span>}
              {["active", "paused"].includes(goal.status) ? <button type="button" role="switch"
                aria-label={t("companion.goals.switch_aria", { statement: goal.statement })} aria-checked={goal.status === "active"} disabled={busy}
                className="companion-goals__run-switch" title={t("companion.goals.switch_title")}
                onClick={() => void mutate({ operation: goal.status === "active" ? "pause" : "resume", goal_id: goal.goal_id, version: goal.version })}>
                {goal.status === "active" ? <ToggleRight size={22} aria-hidden="true" /> : <ToggleLeft size={22} aria-hidden="true" />}
                {goal.status === "active" ? t("companion.goals.enable") : t("companion.goals.stop")}
              </button> : <span className="companion-goals__status" data-status={goal.status}>{statusLabel(t, goal.status)}</span>}
            </div>
            {!isCollapsed && <div id={`${formId}-${goal.goal_id}`}>
              {view !== "tasks" && <div className="companion-goals__description"><p>{t("companion.goals.criterion_line", { text: goal.success_signal })}</p>
                {goal.reason && <p>{t("companion.goals.reason_line", { text: goal.reason })}</p>}
                <div className="companion-goals__actions"><button type="button" disabled={busy || ["ended", "completed"].includes(goal.status)} onClick={() => { setEditing(null); setEditingPolicy(goal); }}>{t("companion.goals.configure_policy")}</button>
                  {goal.conversation_id && onOpenGoal && goal.status !== "proposed" && <button type="button" onClick={() => onOpenGoal(goal.conversation_id!)}>{t("companion.goals.open_goal_chat")}</button>}
                  <span>{goal.policy?.file_write === "deny" ? t("companion.goals.policy_readonly") : goal.policy?.file_write === "ask" ? t("companion.goals.policy_ask") : t("companion.goals.policy_allow")}</span></div>
                {goal.source === "user" && <div className="companion-goals__actions">
                  {goal.status === "proposed" ? <button type="button" disabled={busy} onClick={() => void mutate({ operation: "confirm", goal_id: goal.goal_id, version: goal.version })}>{t("companion.goals.confirm_goal")}</button>
                    : ["active", "paused"].includes(goal.status) && <button type="button" disabled={busy} onClick={() => edit(goal)}>{t("companion.goals.edit_goal")}</button>}
                  {!["ended", "completed"].includes(goal.status) && <button type="button" disabled={busy} onClick={() => void mutate({ operation: "end", goal_id: goal.goal_id, version: goal.version })}>{goal.status === "proposed" ? t("companion.goals.drop_goal") : t("companion.goals.end_goal")}</button>}
                </div>}
              </div>}
              {goal.nodes.length > 0 ? <ul aria-label={t("companion.goals.nodes_aria", { statement: goal.statement })}>{goal.nodes.filter((node) => view !== "tasks" || !["completed", "cancelled"].includes(node.status)).map((node) => <li key={node.node_id}
                style={{ "--goal-depth": Math.max(0, node.depth - 1) } as CSSProperties}>
                <div className="companion-goals__node-row">{node.status === "completed" ? <CheckCircle2 size={17} className="is-complete" /> : <Circle size={17} />}
                  <strong>{node.title}</strong><span className="companion-goals__assignee">{node.task_id ? t("companion.goals.assignee_a") : t("companion.goals.assignee_b")}</span>
                  <span className="companion-goals__status" data-status={node.status}>{statusLabel(t, node.status)}</span></div>
                <details className="companion-goals__node-detail"><summary>{t("companion.goals.node_detail")}</summary><p>{t("companion.goals.node_acceptance", { text: node.success_signal })}</p>{node.reason && <p>{node.reason}</p>}
                  <p>{t("companion.goals.node_project", { project: projects.find((p) => p.id === node.project_id)?.title ?? node.project_id ?? t("companion.goals.node_project_pending") })}</p>
                  <p>{node.access_mode === "read_only" ? t("companion.goals.node_mode_readonly") : t("companion.goals.node_mode_shared")}</p>
                  <p>{t("companion.goals.node_deps", { deps: node.dependencies.map((id) => goal.nodes.find((n) => n.node_id === id)?.title ?? id).join("、") || t("companion.goals.node_deps_none") })}</p>
                  {node.evidence.map((ref) => <code key={ref}>{ref}</code>)}</details>
                {node.task_id && <button type="button" className="companion-goals__task-link" onClick={() => onOpenTask(node.task_id!)}>{t("companion.goals.node_task_link")}</button>}
              </li>)}</ul> : <p className="companion-goals__awaiting">{goal.status === "proposed" ? t("companion.goals.awaiting_proposed") : goal.status === "paused" ? t("companion.goals.awaiting_paused") : goal.source === "default" ? t("companion.goals.awaiting_default") : t("companion.goals.awaiting_user")}</p>}
              {view !== "tasks" && <div className="companion-goals__review">
                {Boolean(goal.phase_history?.length) && <details><summary>{t("companion.goals.phases_summary", { count: goal.phase_history!.length })}</summary>
                  <p>{t("companion.goals.phases_note")}</p>
                  {goal.phase_history!.map((phase) => {
                    const snapshot = phase.snapshot;
                    return <section key={phase.phase_id}>
                      <h4>{t("companion.goals.phase_title", { revision: phase.revision, reason: phase.reason })}</h4><p>{snapshot?.goal?.statement ?? t("companion.goals.phase_no_snapshot")}</p>
                      <p>{t("companion.goals.phase_criterion", { text: snapshot?.goal?.success_signal ?? t("companion.goals.phase_no_record") })}</p>
                      {phase.archived_at ? <time dateTime={new Date(phase.archived_at * 1000).toISOString()}>{new Date(phase.archived_at * 1000).toLocaleString()}</time> : null}
                      <ul>{(snapshot?.nodes ?? []).map((node) => <li key={node.node_id}>{node.title} · {statusLabel(t, node.status)}
                        {node.task_id && <button type="button" onClick={() => onOpenTask(node.task_id!)}>{t("companion.goals.phase_task")}</button>}</li>)}</ul>
                    </section>;
                  })}</details>}
                {agenda.issues.some((issue) => issue.goal_id === goal.goal_id) && <details><summary>{t("companion.goals.issues_summary")}</summary>
                  {agenda.issues.filter((issue) => issue.goal_id === goal.goal_id).map((issue) => <div key={issue.issue_id}><strong>{issue.title}</strong><p>{issue.rationale}</p><p>{t("companion.goals.issue_verify", { text: issue.verification })}</p></div>)}</details>}
                {agenda.evaluations.some((e) => e.goal_id === goal.goal_id) && <details><summary>{t("companion.goals.evals_summary")}</summary>
                  <ol>{agenda.evaluations.filter((e) => e.goal_id === goal.goal_id).slice(0, 5).map((e) => <li key={e.seq}>{e.reason}{e.run_id && <code>{t("companion.goals.eval_run", { id: e.run_id })}</code>}</li>)}</ol></details>}
              </div>}
            </div>}
          </article>;
        })}</div>
        </>}
      </div>
    </div>
  </section>;
}
