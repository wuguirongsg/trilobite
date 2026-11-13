import { useState } from "react";
import { Inbox } from "lucide-react";
import { useT, type TFunction } from "../../i18n";
import type { I18nKey } from "../../i18n/types";
import type { CompanionGoal, CompanionGoalDecision, CompanionGoalMutation } from "./companionMessagesClient";

/** 决定状态 → i18n key：文案在语言包里，这里只做「状态码 → key」映射。 */
const STATUS_KEYS: Record<string, I18nKey> = {
  draft: "companion.decisions.status.draft", plan_accepted: "companion.decisions.status.plan_accepted",
  pending: "companion.decisions.status.pending", approved: "companion.decisions.status.approved",
  deferred: "companion.decisions.status.deferred", rejected: "companion.decisions.status.rejected",
  stale: "companion.decisions.status.stale", executing: "companion.decisions.status.executing",
  completed: "companion.decisions.status.completed", failed: "companion.decisions.status.failed",
  superseded: "companion.decisions.status.superseded",
};
const EVALUATION_KEYS: Record<string, I18nKey> = {
  fixed_and_targeted_python: "companion.decisions.evaluation_fixed_and_targeted_python",
  fixed_typescript: "companion.decisions.evaluation_fixed_typescript",
  fixed_and_targeted_ui: "companion.decisions.evaluation_fixed_and_targeted_ui",
  fixed_ui_build: "companion.decisions.evaluation_fixed_ui_build",
};
const VARIANT_ERROR_KEYS: Record<string, I18nKey> = {
  source_fixed_parent_baseline_failed: "companion.decisions.variant_source_fixed_parent_baseline_failed",
  source_candidate_evaluation_failed: "companion.decisions.variant_source_candidate_evaluation_failed",
  source_targeted_tests_required: "companion.decisions.variant_source_targeted_tests_required",
  source_evaluation_sandbox_unavailable: "companion.decisions.variant_source_evaluation_sandbox_unavailable",
  source_execution_control_changed: "companion.decisions.variant_source_execution_control_changed",
};
const VARIANT_STATUS_KEYS: Record<string, I18nKey> = {
  preparing: "companion.decisions.variant_status_preparing", evaluating: "companion.decisions.variant_status_evaluating",
  validated: "companion.decisions.variant_status_validated", failed: "companion.decisions.variant_status_failed",
  interrupted: "companion.decisions.variant_status_interrupted", applied: "companion.decisions.variant_status_applied",
  rolled_back: "companion.decisions.variant_status_rolled_back",
};

function statusLabel(t: TFunction, status: string): string {
  const key = STATUS_KEYS[status];
  return key ? t(key) : status;
}

function changePreview(d: CompanionGoalDecision): { labelKey: I18nKey; before: string; after: string } | null {
  const args = d.action.args;
  if (d.action.tool !== "edit_file" && d.action.tool !== "write_file") return null;
  const value = (key: string) => typeof args[key] === "string" ? args[key] as string : "";
  const mode = value("mode") || "str_replace";
  if (d.action.tool === "edit_file" && mode === "str_replace") {
    return { labelKey: "companion.decisions.change_replace", before: value("old_str"), after: value("new_str") };
  }
  return { labelKey: d.action.tool === "write_file" ? "companion.decisions.change_write"
    : mode === "insert" ? "companion.decisions.change_insert" : "companion.decisions.change_update",
    before: "", after: value("content") };
}
export function CompanionDecisionInbox({ decisions, goals, query, busy, onDecide }: {
  decisions: CompanionGoalDecision[]; goals: CompanionGoal[]; query: string; busy: boolean;
  onDecide: (payload: CompanionGoalMutation) => Promise<void>;
}) {
  const t = useT();
  const planRequestText = t("companion.decisions.plan_request");
  const [all, setAll] = useState(false);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const visible = decisions.filter((d) => (all || ["draft", "pending", "plan_accepted", "approved", "executing", "deferred"].includes(d.status)) &&
    [d.reason, d.benefit, d.action.tool, d.goal_statement, goals.find((g) => g.goal_id === d.goal_id)?.statement].join(" ").toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  return <section aria-label={t("companion.decisions.section_aria")} className="companion-decisions">
    <div className="companion-goals__toolbar"><h3>{t("companion.decisions.header")}<span>{t("companion.decisions.pending_count", { count: decisions.filter((d) => d.status === "pending").length })}</span></h3>
      <label><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />{t("companion.decisions.show_all")}</label></div>
    <p className="companion-decisions__intro">{t("companion.decisions.intro")}</p>
    {visible.length === 0 && <div className="companion-goals__empty"><Inbox size={28} /><h3>{query ? t("companion.decisions.empty_no_match") : t("companion.decisions.empty_none")}</h3><p>{t("companion.decisions.empty_body")}</p></div>}
    <div className="companion-decisions__list">{visible.map((d) => {
      const goal = goals.find((g) => g.goal_id === d.goal_id);
      const autoArchived = d.history?.some((entry) => entry.action === "routine_tool_gate_removed");
      const preview = changePreview(d);
      const variant = d.source_variant;
      const file = (d.action.path || String(d.action.args.path || "")).split(/[\\/]/).pop();
      const title = d.action.class === "source_variant"
        ? t("companion.decisions.title_variant", { title: d.proposal?.title || file || t("companion.decisions.title_source_change") })
        : d.proposal?.title || (preview ? `${t(preview.labelKey)}${file ? `：${file}` : ""}` : t("companion.decisions.title_tool_action", { tool: d.action.tool }));
      const goalStatement = d.goal_statement || goal?.statement || t("companion.decisions.goal_history");
      const benefit = d.benefit && d.benefit !== goalStatement ? d.benefit : t("companion.decisions.benefit_missing");
      const verification = d.verification && d.verification !== goal?.success_signal ? d.verification : t("companion.decisions.verify_missing");
      const note = notes[d.decision_id] ?? "";
      const decide = (action: string) => void onDecide({ operation: "decision", decision_id: d.decision_id, version: d.version, action, note });
      const requestPlan = () => void onDecide({ operation: "decision", decision_id: d.decision_id, version: d.version,
        action: "adjust", note: planRequestText + (note.trim() ? "\n" + t("companion.decisions.plan_request_user", { note: note.trim() }) : "") });
      return <article key={d.decision_id} aria-label={t("companion.decisions.item_aria", { tool: d.action.tool })}>
        <header><div><h3>{title}</h3><p>{t("companion.decisions.goal_line", { goal: goalStatement })}</p></div><span className="companion-goals__status" data-status={d.status}>{autoArchived ? t("companion.decisions.status_auto_archived") : !d.proposal_complete && d.status === "pending" ? t("companion.decisions.status_incomplete") : statusLabel(t, d.status)}</span></header>
        {!d.action.supported && !autoArchived && <p className="companion-decisions__notice">{d.action.preparation?.available === false ? t("companion.decisions.unsupported_prepare_missing") : t("companion.decisions.unsupported_other")}</p>}
        {!d.action.supported && d.action.preparation && <p role="status">{d.action.preparation.available ? t("companion.decisions.prep_available", { detail: d.action.preparation.detail }) : t("companion.decisions.prep_unavailable", { detail: d.action.preparation.detail })}</p>}
        {d.proposal && <section aria-label={t("companion.decisions.brief_aria")} className="companion-decisions__brief"><h4>{t("companion.decisions.brief_problem")}</h4><p>{d.proposal.problem}</p><h4>{t("companion.decisions.brief_change")}</h4><p>{d.proposal.change}</p></section>}
        {d.status === "draft" && <p role="status">{t("companion.decisions.draft_note")}</p>}
        <dl><dt>{variant ? t("companion.decisions.label_condition") : t("companion.decisions.label_limit")}</dt><dd>{d.reason}</dd><dt>{t("companion.decisions.label_benefit")}</dt><dd>{benefit}</dd><dt>{t("companion.decisions.label_scope")}</dt><dd>{d.action.path ?? d.action.project_id ?? t("companion.decisions.scope_params")}</dd><dt>{t("companion.decisions.label_verify")}</dt><dd>{verification}</dd><dt>{t("companion.decisions.label_rollback")}</dt><dd>{d.proposal_complete ? d.rollback : t("companion.decisions.rollback_missing")}</dd></dl>
        {preview && <section aria-label={t("companion.decisions.preview_aria")} className="companion-decisions__preview"><h4>{t("companion.decisions.preview_title")}</h4>
          {preview.before && <><p>{t("companion.decisions.preview_before")}</p><pre>{preview.before}</pre></>}
          <p>{t("companion.decisions.preview_after")}</p><pre>{preview.after || t("companion.decisions.preview_after_missing")}</pre>
        </section>}
        {variant && <section aria-label={t("companion.decisions.variant_aria")}><h4>{t("companion.decisions.variant_title")}</h4>
          <p>{t("companion.decisions.variant_status", { status: (() => { const key = VARIANT_STATUS_KEYS[variant.status]; return key ? t(key) : variant.status; })() })}</p>
          <p>{t("companion.decisions.variant_ids", { generation: variant.generation_id, parent: variant.parent.slice(0, 12) })}</p>
          {variant.error && <><p role="status">{(() => { const key = VARIANT_ERROR_KEYS[variant.error.split(":")[0]]; return t(key ?? "companion.decisions.variant_error_fallback"); })()}</p>
            <details><summary>{t("companion.decisions.variant_error_details")}</summary><pre>{variant.error}</pre></details></>}
          {(["baseline", "candidate"] as const).map((kind) => <div key={kind}>
            {variant.evaluations?.[kind]?.map((evaluation, i) => <details key={i}>
              <summary>{kind === "baseline" ? t("companion.decisions.variant_lane_baseline") : t("companion.decisions.variant_lane_candidate")} · {(() => { const key = EVALUATION_KEYS[evaluation.name]; return key ? t(key) : evaluation.name; })()} · {evaluation.ok ? t("companion.decisions.variant_eval_pass") : t("companion.decisions.variant_eval_fail")}</summary>
              <pre>{evaluation.output}</pre></details>)}
          </div>)}
          {variant.diff && <details><summary>{t("companion.decisions.variant_diff")}</summary><pre>{variant.diff}</pre></details>}
          <p>{t("companion.decisions.variant_note")}</p>
        </section>}
        <details><summary>{t("companion.decisions.details_summary")}</summary><pre>{JSON.stringify(d.action.args, null, 2)}</pre>
          <p>{t("companion.decisions.details_phase", { phase: d.phase_id, version: d.policy_version })}</p>{d.action.base_hash && <code>{t("companion.decisions.details_base_hash", { hash: d.action.base_hash })}</code>}
          {d.evidence.length > 0 ? d.evidence.map((ref) => <code key={ref}>{ref}</code>) : <p>{t("companion.decisions.details_no_evidence")}</p>}
          {d.execution_receipt?.rollback_point && <code>{t("companion.decisions.details_rollback_point", { path: d.execution_receipt.rollback_point })}</code>}
          <p>{t("companion.decisions.details_expires", { time: new Date(d.expires_at * 1000).toLocaleString() })}</p>
          {d.history?.map((entry, i) => <p key={i}>{new Date(entry.created_at * 1000).toLocaleString()} · {entry.actor === "human_host" ? t("companion.decisions.details_actor_user") : t("companion.decisions.details_actor_system")} · {entry.action === "routine_tool_gate_removed" ? t("companion.decisions.details_auto_archived") : statusLabel(t, entry.action)}</p>)}
        </details>
        {d.note && <p>{t("companion.decisions.note_line", { note: d.note })}</p>}
        {["pending", "deferred", "plan_accepted"].includes(d.status) && <label className="companion-decisions__note">{t("companion.decisions.note_label")}<textarea value={note} rows={2} maxLength={d.action.supported ? 4000 : 4000 - planRequestText.length - 8} disabled={busy} onChange={(e) => setNotes({ ...notes, [d.decision_id]: e.target.value })} /></label>}
        <div className="companion-goals__actions">
          {d.status === "pending" && <>{d.proposal_complete
            ? <button type="button" className="companion-goals__primary" disabled={busy} onClick={() => decide(d.action.supported ? "approve" : "accept_plan")}>{d.action.class === "source_variant" ? t("companion.decisions.approve_variant") : d.action.supported ? t("companion.decisions.approve_exec") : t("companion.decisions.accept_plan")}</button>
            : <button type="button" className="companion-goals__primary" disabled={busy} onClick={requestPlan}>{t("companion.decisions.request_plan")}</button>}
            <button type="button" disabled={busy} onClick={() => decide("defer")}>{t("companion.decisions.defer")}</button></>}
          {["pending", "deferred", "plan_accepted"].includes(d.status) && <><button type="button" disabled={busy || !note.trim()} onClick={() => decide("adjust")}>{t("companion.decisions.adjust")}</button><button type="button" disabled={busy} onClick={() => decide("reject")}>{t("companion.decisions.reject")}</button></>}
          {["plan_accepted", "approved", "executing"].includes(d.status) && <button type="button" disabled={busy} onClick={() => decide("revoke")}>{t("companion.decisions.revoke")}</button>}
          {["deferred", "rejected", "failed"].includes(d.status) && <button type="button" disabled={busy} onClick={() => decide("reconsider")}>{t("companion.decisions.reconsider")}</button>}
        </div>
      </article>;
    })}</div>
  </section>;
}
