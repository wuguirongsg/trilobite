import { useCallback, useEffect, useRef, useState } from "react";
import { Pause, Play, RefreshCw, Undo2 } from "lucide-react";
import { useT, type I18nKey } from "../../i18n";
import { fetchSnnStatus, rollbackSnn, setSnnLearning, setSnnEnabled, type SnnStatus } from "../../lib/snn";
import { ConfirmDialog } from "../ConfirmDialog";

const stateKeys: Record<string, I18nKey> = {
  queued: "settings.snn.queued", training: "settings.snn.training", promoted: "settings.snn.promoted",
  rejected: "settings.snn.rejected", already_known: "settings.snn.known", error: "settings.snn.failed",
  interrupted: "settings.snn.interrupted",
};
const reasonKeys: Record<string, I18nKey> = {
  old_replay_regression: "settings.snn.reason_old", new_trace_not_learned: "settings.snn.reason_new",
  active_model_or_learning_changed: "settings.snn.reason_changed", process_restarted: "settings.snn.reason_restart",
  new_trace_learned_old_replay_retained: "settings.snn.reason_pass", already_matches_demonstration: "settings.snn.reason_known",
  old_candidate_regression: "settings.snn.reason_options",
  signed_credit_old_replay_retained: "settings.snn.credit_pass",
  credit_not_improved: "settings.snn.credit_no_change",
};
const collectionKeys: Record<string, I18nKey> = {
  snn_already_executed: "settings.snn.collect_snn", unsupported_tool: "settings.snn.collect_tool",
  invariant_rejected: "settings.snn.collect_invariant", candidate_unavailable: "settings.snn.collect_candidate",
  step_budget: "settings.snn.collect_budget", tool_failed: "settings.snn.collect_failed_tool",
  no_tool_demonstration: "settings.snn.collect_empty", not_project_bound: "settings.snn.collect_project",
  browser_mode: "settings.snn.collect_browser", task_failed: "settings.snn.collect_task_failed",
  task_interrupted: "settings.snn.collect_interrupted", task_budget_exhausted: "settings.snn.collect_unfinished",
  invalid_final: "settings.snn.collect_unfinished", learning_paused: "settings.snn.collect_paused",
  payload_too_large: "settings.snn.collect_large", queue_full: "settings.snn.collect_full",
  duplicate: "settings.snn.collect_duplicate", enqueued: "settings.snn.collect_queued",
  collecting: "settings.snn.collect_observing",
  reviewing: "settings.snn.review_running", review_required: "settings.snn.review_required",
  review_rejected: "settings.snn.review_rejected", review_timeout: "settings.snn.review_timeout",
  review_failed: "settings.snn.review_failed", review_interrupted: "settings.snn.review_interrupted",
  learning_changed: "settings.snn.review_changed",
  snn_disabled: "settings.snn.master_off",
};
const reviewKeys: Record<string, I18nKey> = {
  reviewing: "settings.snn.review_running", approved: "settings.snn.review_approved",
  rejected: "settings.snn.review_rejected", interrupted: "settings.snn.review_interrupted",
};
const feedbackKeys: Record<string, I18nKey> = {
  reviewing: "settings.snn.credit_reviewing", queued: "settings.snn.credit_queued", training: "settings.snn.training",
  promoted: "settings.snn.credit_applied", rejected: "settings.snn.credit_rejected", neutral: "settings.snn.credit_neutral",
  stale: "settings.snn.credit_stale", timeout: "settings.snn.review_timeout", invalid: "settings.snn.credit_invalid",
  interrupted: "settings.snn.interrupted", failed: "settings.snn.review_failed", error: "settings.snn.failed",
};
const buttonClass = "inline-flex items-center justify-center gap-1.5 rounded-md border border-solid border-outline-variant px-3 py-2 text-xs text-on-surface hover:bg-surface-container-high focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary disabled:opacity-50";
function time(ts: number) { return new Date(ts * 1000).toLocaleString(); }

export function SnnLearningView({ data, busy = false, onRefresh, onToggle, onRollback, onMasterToggle }: {
  data: SnnStatus; busy?: boolean; onRefresh: () => void; onToggle: () => void; onRollback: () => void; onMasterToggle?: () => void;
}) {
  const t = useT();
  const training = Boolean(data.counts?.training);
  return <div className="space-y-7 text-on-surface">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="text-xl font-semibold">{t("settings.snn.title")}</h2>
        <p className="mt-1 max-w-prose text-sm text-on-surface-variant">{t("settings.snn.description")}</p></div>
      <button type="button" className={buttonClass} disabled={busy} onClick={onRefresh}><RefreshCw size={14} aria-hidden="true" />{t("settings.snn.refresh")}</button>
    </header>
    {!data.available ? <p className="rounded-lg border border-solid border-outline-variant bg-surface p-4 text-sm">{t("settings.snn.unavailable")}</p> : <>
      <section aria-label={t("settings.snn.master_title")} className="space-y-2 border-b border-x-0 border-t-0 border-solid border-outline-variant pb-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-base font-semibold">{t("settings.snn.master_title")}</h3>
          <button type="button" role="switch" aria-label={t("settings.snn.master_title")} aria-checked={data.snn_enabled === true}
            disabled={busy || !onMasterToggle || data.snn_enabled === undefined} onClick={onMasterToggle}
            className={`relative h-6 w-11 shrink-0 rounded-full border border-solid border-outline-variant focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary disabled:opacity-50 ${data.snn_enabled ? "bg-primary" : "bg-surface-container-highest"}`}>
            <span aria-hidden="true" className={`absolute left-0.5 top-0.5 h-5 w-5 rounded-full transition-transform motion-reduce:transition-none ${data.snn_enabled ? "translate-x-5 bg-on-primary" : "translate-x-0 bg-on-surface"}`} />
            <span className="sr-only">{t(data.snn_enabled ? "settings.snn.master_on_action" : "settings.snn.master_off_action")}</span></button>
        </div>
        <p className="max-w-prose text-xs leading-relaxed text-on-surface-variant">{t("settings.snn.master_hint")}</p>
        {data.snn_enabled === undefined && <p className="text-sm text-on-surface-variant">{t("settings.snn.master_restart")}</p>}
      </section>
      <section aria-label={t("settings.snn.overview")} className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <p role="status" className="text-sm font-medium">{data.snn_enabled === false ? t("settings.snn.master_off") : !data.enabled ? t("settings.snn.paused") : !data.trainer_ready ? t("settings.snn.missing_trainer") : training ? t("settings.snn.training") : data.review_counts?.reviewing ? t("settings.snn.review_running") : !data.samples_total && Boolean(data.collection_skipped) ? t("settings.snn.no_eligible") : t("settings.snn.listening")}</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy || data.snn_enabled === false || (!data.trainer_ready && !data.enabled)} onClick={onToggle} className={buttonClass}>
              {data.enabled ? <Pause size={14} aria-hidden="true" /> : <Play size={14} aria-hidden="true" />}{t(data.enabled ? "settings.snn.pause" : "settings.snn.resume")}</button>
            <button type="button" disabled={busy || !data.can_rollback} onClick={onRollback} className={buttonClass}><Undo2 size={14} aria-hidden="true" />{t("settings.snn.rollback")}</button>
          </div>
        </div>
        {!data.trainer_ready && <p className="text-sm text-error">{t("settings.snn.trainer_hint")}</p>}
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 border-y border-x-0 border-solid border-outline-variant py-4 text-sm sm:grid-cols-3">
          {([
            ["settings.snn.neurons", data.neurons], ["settings.snn.generation", data.generation],
            ["settings.snn.attempts", data.training_attempts], ["settings.snn.samples", data.samples_total],
            ["settings.snn.promotions", data.promotions], ["settings.snn.active_habits", data.active_habits],
          ] as [I18nKey, number | undefined][]).map(([key, value]) => <div key={key}>
            <dt className="text-on-surface-variant">{t(key)}</dt><dd className="mt-1 font-semibold tabular-nums">{value ?? "—"}</dd>
          </div>)}
        </dl>
        <p className="text-xs leading-relaxed text-on-surface-variant">{t("settings.snn.base", { count: data.seed_examples ?? 0, features: data.input_features ?? 0 })}</p>
        <p className="text-xs leading-relaxed text-on-surface-variant">{t("settings.snn.growth")}</p>
      </section>
      <section className="space-y-3">
        <h3 className="text-base font-semibold">{t("settings.snn.collection_title")}</h3>
        <p className="text-sm tabular-nums text-on-surface-variant">{t("settings.snn.collection_counts", { attempts: data.collection_attempts ?? 0, skipped: data.collection_skipped ?? 0 })}</p>
        <p className="text-xs leading-relaxed text-on-surface-variant">{t("settings.snn.collection_hint")}</p>
        {!data.collections?.length ? <p className="text-sm text-on-surface-variant">{t("settings.snn.collection_empty")}</p> :
          <ul className="list-none divide-y divide-outline-variant border-y border-x-0 border-solid border-outline-variant">
            {data.collections.map(item => <li key={item.run_id} className="border-0 border-solid space-y-1 py-3 text-sm">
              <p className="break-words">{t(collectionKeys[item.reason] ?? "settings.snn.collect_unknown")}</p>
              <p className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-on-surface-variant">
                <span>{t("settings.snn.collection_run", { id: item.run_id.slice(0, 8) })}</span>
                {item.tool && <code>{item.tool}</code>}
                <time>{time(item.updated)}</time>
              </p>
            </li>)}
          </ul>}
      </section>
      <section className="space-y-3">
        <h3 className="text-base font-semibold">{t("settings.snn.review_title")}</h3>
        <p className="text-sm tabular-nums text-on-surface-variant">{t("settings.snn.review_counts", { approved: data.review_counts?.approved ?? 0, rejected: data.review_counts?.rejected ?? 0 })}</p>
        <p className="text-xs leading-relaxed text-on-surface-variant">{t("settings.snn.review_hint")}</p>
        {!data.reviews?.length ? <p className="text-sm text-on-surface-variant">{t("settings.snn.review_empty")}</p> :
          <ul className="list-none divide-y divide-outline-variant border-y border-x-0 border-solid border-outline-variant">
            {data.reviews.map(item => <li key={item.run_id} className="border-0 border-solid space-y-1 py-3 text-sm">
              <p>{t(reviewKeys[item.status] ?? collectionKeys[item.reason] ?? "settings.snn.review_failed")}</p>
              {item.assessment && <p className="break-words text-xs text-on-surface-variant">{item.assessment.reason}</p>}
              <p className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-on-surface-variant"><span>{t("settings.snn.collection_run", { id: item.run_id.slice(0, 8) })}</span><time>{time(item.created)}</time></p>
            </li>)}
          </ul>}
      </section>
      <section className="space-y-3">
        <h3 className="text-base font-semibold">{t("settings.snn.evidence_title")}</h3>
        <p className="max-w-prose text-xs leading-relaxed text-on-surface-variant">{t("settings.snn.evidence_hint")}</p>
        {!data.evidence_reviews?.length ? <p className="text-sm text-on-surface-variant">{t("settings.snn.evidence_empty")}</p> :
          <ul className="list-none divide-y divide-outline-variant border-y border-x-0 border-solid border-outline-variant">
            {data.evidence_reviews.map(item => <li key={item.run_id} className="border-0 border-solid space-y-1 py-3 text-sm">
              <p>{t(item.status === "evaluated" ? "settings.snn.evidence_counts" : "settings.snn.evidence_unavailable", { kept: item.kept, removed: item.total - item.kept })}</p>
              {item.decisions.map(d => <p key={d.id} className="break-words text-xs text-on-surface-variant">{t(d.useful ? "settings.snn.evidence_keep" : "settings.snn.evidence_remove", { reason: d.reason })}</p>)}
              <p className="text-xs text-on-surface-variant">{t("settings.snn.collection_run", { id: item.run_id.slice(0, 8) })} · {time(item.created)}</p>
            </li>)}
          </ul>}
      </section>
      <section className="space-y-3">
        <h3 className="text-base font-semibold">{t("settings.snn.credit_title")}</h3>
        <p className="max-w-prose text-xs leading-relaxed text-on-surface-variant">{t("settings.snn.credit_hint")}</p>
        <p className="text-sm text-on-surface-variant">{t("settings.snn.credit_holds", { count: data.held_scenarios ?? 0 })}</p>
        {data.feedback_ready === false && <p className="text-sm text-error">{t("settings.snn.credit_worker")}</p>}
        {!data.feedback?.length ? <p className="text-sm text-on-surface-variant">{t("settings.snn.credit_empty")}</p> :
          <ul className="list-none divide-y divide-outline-variant border-y border-x-0 border-solid border-outline-variant">
            {data.feedback.map(item => <li key={item.run_id} className="border-0 border-solid space-y-1 py-3 text-sm">
              <p className="font-medium">{t(item.status === "promoted" && !item.active ? "settings.snn.credit_inactive" : feedbackKeys[item.status] ?? "settings.snn.failed")}</p>
              {item.decisions.map(d => <p key={d.id} className="break-words text-xs text-on-surface-variant">{t(d.reward > 0 ? "settings.snn.credit_positive" : d.reward < 0 ? "settings.snn.credit_negative" : "settings.snn.credit_zero", { reason: d.reason })}</p>)}
              <p className="text-xs text-on-surface-variant">{t("settings.snn.collection_run", { id: item.run_id.slice(0, 8) })} · {time(item.created)}</p>
            </li>)}
          </ul>}
      </section>
      <section className="space-y-3">
        <h3 className="text-base font-semibold">{t("settings.snn.habits")}</h3>
        <p className="text-xs leading-relaxed text-on-surface-variant">{t("settings.snn.habits_hint")}</p>
        {!data.samples?.length ? <p className="py-4 text-sm text-on-surface-variant">{t("settings.snn.empty")}</p> :
          <ul className="list-none divide-y divide-outline-variant border-y border-x-0 border-solid border-outline-variant">
            {data.samples.map(sample => <li key={sample.id} className="border-0 border-solid py-3">
              <details><summary className="cursor-pointer text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
                <span className="break-words">{sample.task}</span>
                <span className={`ml-2 text-xs font-medium ${sample.active ? "text-primary" : "text-on-surface-variant"}`}>
                  {sample.active ? t("settings.snn.active") : sample.status === "promoted" ? t("settings.snn.inactive") : t(stateKeys[sample.status] ?? "settings.snn.failed")}
                </span>
              </summary>
                <ol className="mt-2 list-decimal space-y-1 pl-5 text-xs text-on-surface-variant">
                  {sample.actions.map((action, index) => <li key={index} className="break-words"><code>{action.name}</code>{" · "}{String(action.args.path || action.args.query || "/")}</li>)}
                </ol>
                <p className="mt-2 text-xs text-on-surface-variant">{t("settings.snn.teacher")} · {time(sample.created)}</p>
                {sample.review && <p className="mt-1 break-words text-xs text-on-surface-variant">{t("settings.snn.sample_review", { count: sample.review.steps })} {sample.review.reason}</p>}
              </details>
            </li>)}
          </ul>}
      </section>
      <section className="space-y-3">
        <h3 className="text-base font-semibold">{t("settings.snn.history")}</h3>
        {!data.trainings?.length ? <p className="text-sm text-on-surface-variant">{t("settings.snn.no_training")}</p> :
          <ol className="list-none divide-y divide-outline-variant border-y border-x-0 border-solid border-outline-variant">
            {data.trainings.map(item => <li key={item.id} className="border-0 border-solid space-y-1 py-3 text-sm">
              <div className="flex flex-wrap justify-between gap-2"><span className="font-medium">{t(stateKeys[item.status] ?? "settings.snn.failed")}</span>
                <time className="text-xs text-on-surface-variant">{time(item.created)}</time></div>
              <p className="break-words text-xs text-on-surface-variant">{reasonKeys[item.reason] ? t(reasonKeys[item.reason]) : item.status === "training" ? t("settings.snn.training_hint") : item.status === "queued" ? t("settings.snn.queue_hint") : t("settings.snn.error_hint")}</p>
              {item.metrics.new_total !== undefined && <p className="text-xs tabular-nums text-on-surface-variant">{t("settings.snn.metrics", {
                before: item.metrics.new_before ?? 0, after: item.metrics.new_after ?? 0, total: item.metrics.new_total,
                oldBefore: item.metrics.old_before ?? 0, oldAfter: item.metrics.old_after ?? 0, oldTotal: item.metrics.old_total ?? 0,
              })}</p>}
            </li>)}
          </ol>}
        <p className="text-xs leading-relaxed text-on-surface-variant">{t("settings.snn.validation_limit")}</p>
      </section>
    </>}
  </div>;
}

export function SettingsSnnTab() {
  const t = useT();
  const [data, setData] = useState<SnnStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmRollback, setConfirmRollback] = useState(false);
  const alive = useRef(true);
  const request = useRef(0);
  const acting = useRef(false);
  const load = useCallback(async () => {
    if (acting.current) return;
    const id = ++request.current;
    try { const next = await fetchSnnStatus(); if (alive.current && id === request.current) { setData(next); setError(""); } }
    catch { if (alive.current && id === request.current) setError(t("settings.snn.load_error")); }
  }, [t]);
  useEffect(() => {
    alive.current = true; void load();
    const timer = setInterval(() => { if (!document.hidden) void load(); }, 5000);
    return () => { alive.current = false; request.current++; clearInterval(timer); };
  }, [load]);
  const act = async (operation: "rollback" | "learning" | "master") => {
    if (acting.current) return;
    acting.current = true; request.current++; setBusy(true); setError("");
    try {
      const next = operation === "rollback" ? await rollbackSnn() : operation === "master" ? await setSnnEnabled(!data?.snn_enabled) : await setSnnLearning(!data?.enabled);
      if (alive.current) { setData(next); setConfirmRollback(false); }
    } catch { if (alive.current) setError(t("settings.snn.action_error")); }
    finally { acting.current = false; if (alive.current) setBusy(false); }
  };
  return <>
    {error && <p role="alert" className="mb-4 text-sm text-error">{error}<button type="button" onClick={() => void load()} className="ml-2 underline">{t("settings.snn.refresh")}</button></p>}
    {!data && !error && <p role="status" className="text-sm text-on-surface-variant">{t("common.loading")}</p>}
    {data && <SnnLearningView data={data} busy={busy || Boolean(error)} onRefresh={() => void load()} onMasterToggle={() => void act("master")} onToggle={() => void act("learning")} onRollback={() => setConfirmRollback(true)} />}
    {confirmRollback && <ConfirmDialog title={t("settings.snn.rollback")} message={t("settings.snn.rollback_confirm")} confirmLabel={t("settings.snn.rollback")} cancelLabel={t("common.cancel")} busy={busy} onConfirm={() => void act("rollback")} onCancel={() => { if (!busy) setConfirmRollback(false); }} />}
  </>;
}
