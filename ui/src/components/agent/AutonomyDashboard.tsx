import {
  AlertTriangle,
  BrainCircuit,
  ChevronRight,
  Clock3,
  Globe,
  Pause,
  Play,
  RefreshCw,
  Sparkles,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useLocale, useT, type I18nKey } from "../../i18n";
import {
  agendaGoals,
  isInvestigableDedupe,
  strongestDrives,
  visibleSituationFacts,
  type AutonomyDrive,
  type AutonomyGoal,
  type AutonomyGoalStatus,
  type AutonomyObservation,
  type SituationChannel,
  type SituationCoverage,
  type SituationDisposition,
  type SituationFact,
  type SituationFreshness,
  type WebWorldTopic,
} from "../../lib/autonomy";
import { useAutonomyStore } from "../../stores/autonomyStore";
import { useUiStore } from "../../stores/uiStore";
import { OrganismPanel } from "./organism/OrganismPanel";

const COVERAGE_LABEL_KEYS: Record<SituationCoverage, I18nKey> = {
  active: "autonomy.coverage.active",
  quiet: "autonomy.coverage.quiet",
  unplugged: "autonomy.coverage.unplugged",
};

const CHANNEL_LABEL_KEYS: Record<string, I18nKey> = {
  user: "autonomy.channel.user",
  tool: "autonomy.channel.tool",
  process: "autonomy.channel.process",
  self: "autonomy.channel.self",
  web: "autonomy.channel.web",
  filesystem: "autonomy.channel.filesystem",
  physical: "autonomy.channel.physical",
};

const FRESHNESS_LABEL_KEYS: Record<SituationFreshness, I18nKey> = {
  fresh: "autonomy.freshness.fresh",
  aging: "autonomy.freshness.aging",
  stale: "autonomy.freshness.stale",
};

const DISPOSITION_LABEL_KEYS: Record<SituationDisposition, I18nKey> = {
  recorded: "autonomy.disposition.recorded",
  investigable: "autonomy.disposition.investigable",
};

function channelLabel(
  source: string,
  t: (key: I18nKey) => string,
): string {
  const key = CHANNEL_LABEL_KEYS[source];
  return key ? t(key) : source;
}

function ChannelPills({
  channels,
  t,
}: {
  channels: SituationChannel[];
  t: (key: I18nKey) => string;
}) {
  return (
    <div className="mt-3 flex flex-wrap gap-1.5">
      {channels.map((channel) => {
        const active = channel.coverage === "active";
        const unplugged = channel.coverage === "unplugged";
        return (
          <span
            key={channel.source}
            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] ${
              active
                ? "bg-primary/10 text-primary"
                : unplugged
                  ? "border border-dashed border-outline-variant/40 text-on-surface-variant/45"
                  : "bg-surface/80 text-on-surface-variant/55"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                active ? "bg-primary" : unplugged ? "bg-on-surface-variant/25" : "bg-on-surface-variant/40"
              }`}
            />
            {channelLabel(channel.source, t)}
            <span className="text-[9px] opacity-70">{t(COVERAGE_LABEL_KEYS[channel.coverage])}</span>
          </span>
        );
      })}
    </div>
  );
}

function InterestChips({
  catalog,
  busy,
  onToggle,
  t,
}: {
  catalog: WebWorldTopic[];
  busy: boolean;
  onToggle: (topicId: string) => void;
  t: (key: I18nKey, vars?: Record<string, string | number>) => string;
}) {
  const locale = useLocale();
  if (catalog.length === 0) return null;
  const selected = catalog.filter((topic) => topic.selected);
  const sourceNames = [...new Set(selected.flatMap((topic) => topic.source_names))];
  return (
    <div className="mt-3">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-on-surface-variant/55">
        {t("autonomy.interests")}
      </div>
      <p className="mt-1 text-[10px] leading-relaxed text-on-surface-variant/45">
        {t("autonomy.interests_hint")}
      </p>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {catalog.map((topic) => {
          const label = locale.startsWith("zh") ? topic.label_zh : topic.label_en;
          return (
            <button
              key={topic.id}
              type="button"
              disabled={busy}
              aria-pressed={topic.selected}
              onClick={() => onToggle(topic.id)}
              className={`rounded-full px-2.5 py-1 text-[10px] ${
                topic.selected
                  ? "bg-primary/15 text-primary ring-1 ring-primary/30"
                  : "bg-surface/80 text-on-surface-variant hover:bg-primary/10"
              } disabled:opacity-40`}
            >
              {label}
            </button>
          );
        })}
      </div>
      {sourceNames.length > 0 && (
        <div className="mt-1.5 text-[10px] text-on-surface-variant/45">
          {t("autonomy.watching_sources", { sources: sourceNames.join(" · ") })}
        </div>
      )}
    </div>
  );
}

function SituationFacts({
  facts,
  t,
}: {
  facts: SituationFact[];
  t: (key: I18nKey, vars?: Record<string, string | number>) => string;
}) {
  if (facts.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-outline-variant/30 px-4 py-5 text-center text-xs text-on-surface-variant/45">
        {t("autonomy.no_situation")}
      </div>
    );
  }
  return (
    <div className="rounded-xl border border-outline-variant/20 bg-surface px-3">
      {facts.slice(0, 12).map((fact, index) => (
        <div key={fact.id} className={`py-2.5 ${index ? "border-t border-outline-variant/15" : ""}`}>
          <div className="flex items-center justify-between gap-2 text-[10px] text-on-surface-variant/45">
            <span className="font-mono uppercase">
              {channelLabel(fact.channel, t)} · {fact.kind}
            </span>
            <span className="flex shrink-0 items-center gap-1">
              <Clock3 size={10} />
              {formatTime(fact.observed_at, t("autonomy.never_active"))}
            </span>
          </div>
          <p className="mt-1 line-clamp-2 text-2xs leading-relaxed text-on-surface-variant/75">
            {fact.summary}
          </p>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[9px]">
            <span className={`rounded px-1.5 py-0.5 ${
              fact.disposition === "investigable"
                ? "bg-primary/10 text-primary"
                : "bg-surface-container text-on-surface-variant/55"
            }`}>
              {t(DISPOSITION_LABEL_KEYS[fact.disposition])}
            </span>
            <span className="text-on-surface-variant/40">
              {t(FRESHNESS_LABEL_KEYS[fact.freshness])}
            </span>
            {fact.occurrences > 1 && (
              <span className="text-on-surface-variant/40">
                {t("autonomy.occurrences", { count: fact.occurrences })}
              </span>
            )}
            {fact.evidence_ref && (
              <span className="truncate font-mono text-on-surface-variant/35" title={fact.evidence_ref}>
                {fact.evidence_ref}
              </span>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

const DRIVE_LABEL_KEYS: Record<AutonomyDrive, I18nKey> = {
  uncertainty: "autonomy.drive.uncertainty",
  contradiction: "autonomy.drive.contradiction",
  staleness: "autonomy.drive.staleness",
  unfinished: "autonomy.drive.unfinished",
  failure: "autonomy.drive.failure",
  opportunity: "autonomy.drive.opportunity",
};

const WAIT_REASON_KEYS = {
  paused: "autonomy.wait_reason.paused",
  scheduled: "autonomy.wait_reason.scheduled",
  concurrency: "autonomy.wait_reason.concurrency",
} as const;

const GOAL_STATUS_LABEL_KEYS: Record<AutonomyGoalStatus, I18nKey> = {
  proposed: "autonomy.goal_status.proposed",
  queued: "autonomy.goal_status.queued",
  active: "autonomy.goal_status.active",
  waiting: "autonomy.goal_status.waiting",
  paused: "autonomy.goal_status.paused",
  completed: "autonomy.goal_status.completed",
  dismissed: "autonomy.goal_status.dismissed",
};

const STEP_LABEL_KEYS: Record<string, I18nKey> = {
  read_log: "autonomy.step.read_log",
  read_diff: "autonomy.step.read_diff",
  run_whitelist_test: "autonomy.step.run_whitelist_test",
};

const STOP_REASON_KEYS: Record<string, I18nKey> = {
  completed: "autonomy.stop_reason.completed",
  budget_exhausted: "autonomy.stop_reason.budget_exhausted",
  cancelled: "autonomy.stop_reason.cancelled",
  tool_error: "autonomy.stop_reason.tool_error",
  stop_condition: "autonomy.stop_reason.stop_condition",
  loop_detected: "autonomy.stop_reason.completed",
};

const OUTCOME_RESULT_KEYS = {
  useful: "autonomy.outcome_result.useful",
  inconclusive: "autonomy.outcome_result.inconclusive",
  blocked: "autonomy.outcome_result.blocked",
  failed: "autonomy.outcome_result.failed",
} as const;

function latestObservation(
  observations: AutonomyObservation[] | undefined,
  goalId: string,
): AutonomyObservation | undefined {
  return (observations ?? []).find((item) => item.goal_id === goalId);
}

function ObservationTrace({
  goal,
  observation,
  t,
}: {
  goal: AutonomyGoal;
  observation?: AutonomyObservation;
  t: (key: I18nKey, vars?: Record<string, string | number>) => string;
}) {
  if (!observation) return null;
  const stepKey = observation.current_step && STEP_LABEL_KEYS[observation.current_step];
  const stopKey = observation.stop_reason && STOP_REASON_KEYS[observation.stop_reason];
  return (
    <div className="mt-2 space-y-1 rounded-lg bg-surface-container-low px-2.5 py-2 text-[10px] leading-relaxed text-on-surface-variant/60">
      {stepKey && <div>{t("autonomy.observation_step", { step: t(stepKey) })}</div>}
      <div>
        {t("autonomy.observation_budget_used", {
          used: observation.usage.tool_calls,
          max: observation.budget?.max_tool_calls ?? goal.budget.max_tool_calls,
        })}
      </div>
      {stopKey && <div>{t("autonomy.observation_stop", { reason: t(stopKey) })}</div>}
    </div>
  );
}

function formatTime(timestamp: number, emptyLabel: string): string {
  if (!timestamp) return emptyLabel;
  return new Intl.DateTimeFormat(undefined, {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(timestamp * 1000));
}

export function AutonomyDashboard() {
  const t = useT();
  const { snapshot, loading, error, goalActionId, refresh, transitionGoal, feedbackAttention, setInterests } = useAutonomyStore();
  const openObservations = useUiStore((state) => state.openObservations);
  const [tab, setTab] = useState<"world" | "organism">("world");

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 15_000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  if (!snapshot) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 px-8 text-center">
        <div className="flex h-11 w-11 items-center justify-center rounded-full bg-surface-container text-on-surface-variant/45">
          {loading ? <RefreshCw size={19} className="animate-spin" /> : <AlertTriangle size={19} />}
        </div>
        <div>
          <div className="text-sm font-medium text-on-surface">{t("autonomy.unavailable")}</div>
          <p className="mt-1 text-xs leading-relaxed text-on-surface-variant/55">
            {error ? t("autonomy.unavailable_desc") : t("autonomy.loading")}
          </p>
        </div>
        {!loading && (
          <button type="button" onClick={() => void refresh()} className="rounded-lg border border-outline-variant/30 px-3 py-1.5 text-xs text-primary hover:bg-primary/5">
            {t("autonomy.reconnect")}
          </button>
        )}
      </div>
    );
  }

  const drives = strongestDrives(snapshot.drives);
  const situation = snapshot.situation;
  const visibleFacts = visibleSituationFacts(snapshot);
  const proposedCandidates = snapshot.candidates.filter(
    (candidate) => candidate.status === "proposed" && isInvestigableDedupe(candidate.dedupe_key),
  );
  const visibleGoals = agendaGoals(snapshot).filter(
    (goal) => goal.status !== "dismissed" && goal.status !== "completed",
  );

  return (
    <div className="absolute inset-0 flex flex-col bg-background">
      <div className="flex shrink-0 items-center gap-1 border-b border-outline-variant/20 px-3 pt-3">
        {(["world", "organism"] as const).map((key) => (
          <button
            key={key}
            type="button"
            aria-pressed={tab === key}
            onClick={() => setTab(key)}
            className={`rounded-t-md px-3 py-1.5 text-2xs font-medium ${
              tab === key
                ? "border-b-2 border-primary text-primary"
                : "text-on-surface-variant/55 hover:text-on-surface"
            }`}
          >
            {key === "world" ? t("autonomy.tab_world") : t("autonomy.tab_explore")}
          </button>
        ))}
      </div>
      {tab === "organism" ? (
        <div className="flex-1 overflow-y-auto p-4 cyber-scrollbar">
          <OrganismPanel />
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto p-4 cyber-scrollbar">
      <section className="rounded-xl border border-primary/20 bg-primary/5 p-3.5">
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-2.5">
            <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <Globe size={16} />
            </div>
            <div className="min-w-0">
              <div className="text-xs font-semibold text-on-surface">{t("autonomy.observe_mode")}</div>
              <p className="mt-0.5 text-2xs leading-relaxed text-on-surface-variant/60">
                {t("autonomy.observe_mode_desc")}
              </p>
            </div>
          </div>
          <button type="button" onClick={() => void refresh()} disabled={loading} title={t("autonomy.refresh")} className="rounded-md p-1.5 text-on-surface-variant/45 hover:bg-surface hover:text-primary disabled:opacity-40">
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          </button>
        </div>
        <div className="mt-3 grid grid-cols-2 gap-2 text-2xs">
          <div className="rounded-lg bg-surface/80 px-2.5 py-2">
            <div className="text-on-surface-variant/45">{t("autonomy.recorded_count")}</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-on-surface">
              {visibleFacts.length}
            </div>
          </div>
          <div className="rounded-lg bg-surface/80 px-2.5 py-2">
            <div className="text-on-surface-variant/45">{t("autonomy.gap_count")}</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-on-surface">
              {situation?.gap_count ?? 0}
            </div>
          </div>
        </div>
        {situation?.channels && <ChannelPills channels={situation.channels} t={t} />}
        <InterestChips
          catalog={snapshot.web_world?.catalog ?? []}
          busy={loading}
          t={t}
          onToggle={(topicId) => {
            const selected = new Set(snapshot.web_world?.selected_topics ?? []);
            if (selected.has(topicId)) selected.delete(topicId);
            else selected.add(topicId);
            void setInterests([...selected]);
          }}
        />
        <p className="mt-2 text-[10px] leading-relaxed text-on-surface-variant/45">
          {t("autonomy.gaps_hint")}
        </p>
        <div className="mt-2 rounded-lg bg-surface/80 px-2.5 py-2 text-2xs">
          <div className="flex items-center gap-1.5 text-on-surface-variant/45">
            <Clock3 size={11} /> {t("autonomy.next_wake")}
          </div>
          <div className="mt-0.5 font-mono text-sm font-semibold text-on-surface">
            {snapshot.next_wake_at ? formatTime(snapshot.next_wake_at, t("autonomy.no_wake")) : t("autonomy.no_wake")}
          </div>
          {snapshot.wait_reason && (
            <div className="mt-0.5 text-[10px] text-on-surface-variant/55">
              {t(WAIT_REASON_KEYS[snapshot.wait_reason])}
            </div>
          )}
        </div>
      </section>

      {error && (
        <div className="mt-3 rounded-lg border border-error/20 bg-error/5 px-3 py-2 text-2xs text-error">
          {error}
        </div>
      )}

      <section className="mt-4">
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
            <Globe size={13} /> {t("autonomy.situation")}
          </div>
          <button
            type="button"
            onClick={openObservations}
            className="inline-flex items-center gap-0.5 text-[10px] text-primary hover:underline"
          >
            {t("autonomy.situation_window")}
            <ChevronRight size={11} />
          </button>
        </div>
        <SituationFacts facts={visibleFacts} t={t} />
      </section>

      <section className="mt-4">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <AlertTriangle size={13} /> {t("autonomy.attention")}
        </div>
        {(snapshot.attention_items ?? []).filter((item) => item.status === "pending").length === 0 ? (
          <div className="rounded-xl border border-dashed border-outline-variant/30 px-4 py-5 text-center text-xs text-on-surface-variant/45">
            {t("autonomy.no_attention")}
          </div>
        ) : (
          <div className="space-y-2">
            {(snapshot.attention_items ?? []).filter((item) => item.status === "pending").map((item) => {
              const busy = goalActionId === item.id;
              return (
                <article key={item.id} className="rounded-xl border border-secondary/25 bg-surface p-3">
                  <div className="text-xs font-medium leading-snug text-on-surface">{item.title}</div>
                  <p className="mt-1 text-2xs leading-relaxed text-on-surface-variant/70">{item.summary}</p>
                  <div className="mt-2 flex justify-end gap-1.5">
                    <button type="button" disabled={busy} onClick={() => void feedbackAttention(item.id, "adopt")} className="rounded-md px-2 py-1 text-[10px] text-primary hover:bg-primary/10 disabled:opacity-40">
                      {t("autonomy.adopt")}
                    </button>
                    <button type="button" disabled={busy} onClick={() => void feedbackAttention(item.id, "ignore")} className="rounded-md px-2 py-1 text-[10px] text-on-surface-variant hover:bg-surface-container disabled:opacity-40">
                      {t("autonomy.ignore")}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      <section className="mt-4">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Sparkles size={13} /> {t("autonomy.outcomes")}
        </div>
        {(snapshot.outcomes ?? []).length === 0 ? (
          <div className="rounded-xl border border-dashed border-outline-variant/30 px-4 py-5 text-center text-xs text-on-surface-variant/45">
            {t("autonomy.no_outcomes")}
          </div>
        ) : (
          <div className="space-y-2">
            {(snapshot.outcomes ?? []).slice(0, 5).map((outcome) => (
              <article key={outcome.id} className="rounded-xl border border-outline-variant/25 bg-surface p-3">
                <div className="flex items-start justify-between gap-2">
                  <p className="text-2xs leading-relaxed text-on-surface-variant/75">{outcome.summary}</p>
                  <span className="shrink-0 rounded bg-secondary/10 px-1.5 py-0.5 text-[9px] font-mono uppercase text-secondary">
                    {t(OUTCOME_RESULT_KEYS[outcome.result])}
                  </span>
                </div>
                <div className="mt-2 text-[10px] text-on-surface-variant/50">
                  {t("autonomy.uncertainty_delta", {
                    before: Math.round(outcome.uncertainty_before * 100),
                    after: Math.round(outcome.uncertainty_after * 100),
                  })}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="mt-4">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Sparkles size={13} /> {t("autonomy.goals")}
        </div>
        {visibleGoals.length === 0 ? (
          <div className="rounded-xl border border-dashed border-outline-variant/30 px-4 py-5 text-center text-xs text-on-surface-variant/45">
            {t("autonomy.no_goals")}
          </div>
        ) : (
          <div className="space-y-2">
            {visibleGoals.map((goal) => {
              const busy = goalActionId === goal.id;
              return (
                <article key={goal.id} className="rounded-xl border border-primary/20 bg-surface p-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-xs font-medium leading-snug text-on-surface">{goal.title}</div>
                    <span className="shrink-0 rounded bg-primary/10 px-1.5 py-0.5 text-[9px] font-mono uppercase text-primary">
                      {t(GOAL_STATUS_LABEL_KEYS[goal.status])}
                    </span>
                  </div>
                  <p className="mt-2 text-2xs leading-relaxed text-on-surface-variant/70">{goal.observation_intent}</p>
                  <div className="mt-2 grid grid-cols-3 gap-1.5 text-[10px] text-on-surface-variant/50">
                    <span>{t("autonomy.expected_value", { value: Math.round(goal.expected_value * 100) })}</span>
                    <span>{t("autonomy.urgency", { value: Math.round(goal.urgency * 100) })}</span>
                    <span>{t("autonomy.evidence_count", { count: goal.evidence_refs.length })}</span>
                  </div>
                  <div className="mt-2 rounded-lg bg-surface-container-low px-2.5 py-2 text-[10px] leading-relaxed text-on-surface-variant/60">
                    {t("autonomy.goal_budget", {
                      tools: goal.budget.max_tool_calls,
                      tokens: goal.budget.max_tokens,
                    })}
                    {goal.stop_conditions[0] && (
                      <div className="mt-1">{t("autonomy.stop_when", { condition: goal.stop_conditions[0] })}</div>
                    )}
                  </div>
                  <ObservationTrace
                    goal={goal}
                    observation={latestObservation(snapshot.observations, goal.id)}
                    t={t}
                  />
                  <div className="mt-2 flex justify-end gap-1.5 border-t border-outline-variant/15 pt-2">
                    {goal.status === "paused" ? (
                      <button type="button" disabled={busy} onClick={() => void transitionGoal(goal.id, "resume")} className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[10px] text-primary hover:bg-primary/10 disabled:opacity-40">
                        <Play size={10} /> {t("autonomy.resume_goal")}
                      </button>
                    ) : (
                      <button type="button" disabled={busy} onClick={() => void transitionGoal(goal.id, "pause")} className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[10px] text-on-surface-variant hover:bg-surface-container disabled:opacity-40">
                        <Pause size={10} /> {t("autonomy.pause_goal")}
                      </button>
                    )}
                    <button type="button" disabled={busy} onClick={() => void transitionGoal(goal.id, "dismiss")} className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[10px] text-error hover:bg-error/10 disabled:opacity-40">
                      <X size={10} /> {t("autonomy.dismiss_goal")}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      <section className="mt-4 pb-3">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <BrainCircuit size={13} /> {t("autonomy.drives")}
        </div>
        <div className="space-y-2 rounded-xl border border-outline-variant/20 bg-surface p-3">
          {drives.map(([drive, value]) => (
            <div key={drive}>
              <div className="mb-1 flex items-center justify-between text-2xs">
                <span className="text-on-surface-variant">{t(DRIVE_LABEL_KEYS[drive])}</span>
                <span className="font-mono text-on-surface-variant/60">{Math.round(value * 100)}%</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-surface-container">
                <div className="h-full rounded-full bg-primary/70 transition-all" style={{ width: `${Math.max(2, value * 100)}%` }} />
              </div>
            </div>
          ))}
        </div>
      </section>

      {proposedCandidates.length > 0 && (
      <section className="mt-4">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Sparkles size={13} /> {t("autonomy.candidates")}
        </div>
        <div className="space-y-2">
          {proposedCandidates.map((candidate) => (
            <article key={candidate.id} className="rounded-xl border border-outline-variant/25 bg-surface p-3">
              <div className="flex items-start justify-between gap-2">
                <div className="text-xs font-medium leading-snug text-on-surface">{candidate.title}</div>
                <span className="shrink-0 rounded bg-secondary/10 px-1.5 py-0.5 text-[9px] font-mono uppercase text-secondary">{t(DRIVE_LABEL_KEYS[candidate.drive])}</span>
              </div>
              <p className="mt-2 text-2xs leading-relaxed text-on-surface-variant/65">{candidate.observation_intent}</p>
              <div className="mt-2 flex items-center justify-between border-t border-outline-variant/15 pt-2 text-[10px] text-on-surface-variant/45">
                <span>{t("autonomy.activation", { value: Math.round(candidate.activation * 100) })}</span>
                <span>{t("autonomy.information_gain", { value: Math.round(candidate.expected_information_gain * 100) })}</span>
              </div>
            </article>
          ))}
        </div>
      </section>
      )}
        </div>
      )}
    </div>
  );
}

export function AutonomyChatNotices() {
  const t = useT();
  const snapshot = useAutonomyStore((state) => state.snapshot);
  const notices = (snapshot?.attention_items ?? []).filter(
    (item) => item.status === "pending" && item.enter_chat,
  );
  if (notices.length === 0) return null;
  return (
    <div className="space-y-2">
      {notices.map((item) => (
        <article key={item.id} className="rounded-xl border border-secondary/25 bg-secondary/5 p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-secondary">
            {t("autonomy.chat_notice")}
          </div>
          <div className="mt-1 text-xs font-medium text-on-surface">{item.title}</div>
          <p className="mt-1 text-2xs leading-relaxed text-on-surface-variant/70">{item.summary}</p>
        </article>
      ))}
    </div>
  );
}
