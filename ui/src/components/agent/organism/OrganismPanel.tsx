import {
  Activity,
  Compass,
  FlaskConical,
  Lightbulb,
  Pause,
  Play,
  Radar,
  RefreshCw,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useT, type I18nKey } from "../../../i18n";
import type {
  OrganismLabRun,
  OrganismLifecycle,
  OrganismSnapshot,
} from "../../../lib/organism";
import { useOrganismStore } from "../../../stores/organismStore";

const LIFECYCLE_KEYS: Record<OrganismLifecycle, I18nKey> = {
  disabled: "autonomy.organism.lifecycle.disabled",
  starting: "autonomy.organism.lifecycle.starting",
  observing: "autonomy.organism.lifecycle.observing",
  deciding: "autonomy.organism.lifecycle.deciding",
  probing: "autonomy.organism.lifecycle.probing",
  evaluating: "autonomy.organism.lifecycle.evaluating",
  learning: "autonomy.organism.lifecycle.learning",
  paused: "autonomy.organism.lifecycle.paused",
  budget_wait: "autonomy.organism.lifecycle.budget_wait",
  unavailable: "autonomy.organism.lifecycle.unavailable",
  faulted: "autonomy.organism.lifecycle.faulted",
};

const TIMELINE_KEYS: Record<string, I18nKey> = {
  selected: "autonomy.organism.timeline.selected",
  observed: "autonomy.organism.timeline.observed",
  wait: "autonomy.organism.timeline.wait",
  no_objects: "autonomy.organism.timeline.no_objects",
  paused: "autonomy.organism.timeline.paused",
  resumed: "autonomy.organism.timeline.resumed",
  enabled: "autonomy.organism.timeline.enabled",
  disabled: "autonomy.organism.timeline.disabled",
  timeout: "autonomy.organism.timeline.timeout",
  failed: "autonomy.organism.timeline.failed",
  cancelled: "autonomy.organism.timeline.cancelled",
  inconclusive: "autonomy.organism.timeline.inconclusive",
  discovery: "autonomy.organism.timeline.discovery",
  learning: "autonomy.organism.timeline.learning",
};

const DISCOVERY_STATUS_KEYS: Record<string, I18nKey> = {
  pending: "autonomy.organism.discovery_status.pending",
  verified: "autonomy.organism.discovery_status.verified",
  refuted: "autonomy.organism.discovery_status.refuted",
};

function formatTime(timestamp: number | null | undefined, empty: string): string {
  if (!timestamp) return empty;
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date(timestamp * 1000));
}

export interface OrganismViewProps {
  snapshot: OrganismSnapshot | null;
  loading: boolean;
  busy: boolean;
  error: string | null;
  lastLabRun: OrganismLabRun | null;
  onRefresh: () => void;
  onToggleEnabled: (enabled: boolean) => void;
  onPause: () => void;
  onResume: () => void;
  onRunLab: (seed: number) => void;
}

export function OrganismView({
  snapshot,
  loading,
  busy,
  error,
  lastLabRun,
  onRefresh,
  onToggleEnabled,
  onPause,
  onResume,
  onRunLab,
}: OrganismViewProps) {
  const t = useT();
  const [labSeed, setLabSeed] = useState(7);
  const enabled = snapshot?.available ?? false;
  const lifecycle = snapshot?.lifecycle ?? "disabled";

  return (
    <div className="space-y-4 pb-3">
      <section className="rounded-xl border border-primary/20 bg-primary/5 p-3.5">
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-2.5">
            <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <Compass size={16} />
            </div>
            <div className="min-w-0">
              <div className="text-xs font-semibold text-on-surface">
                {t("autonomy.organism.title")}
              </div>
              <p className="mt-0.5 text-2xs leading-relaxed text-on-surface-variant/60">
                {t("autonomy.organism.desc")}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            title={t("autonomy.organism.refresh")}
            className="rounded-md p-1.5 text-on-surface-variant/45 hover:bg-surface hover:text-primary disabled:opacity-40"
          >
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          </button>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="rounded-full bg-surface/80 px-2.5 py-1 text-[10px] font-mono uppercase text-on-surface-variant/70">
            {t(LIFECYCLE_KEYS[lifecycle])}
          </span>
          <span className="rounded-full bg-surface/80 px-2.5 py-1 text-[10px] text-on-surface-variant/60">
            {snapshot?.adapter === "organism-workspace"
              ? t("autonomy.organism.adapter_workspace")
              : t("autonomy.organism.adapter_lab")}
          </span>
          <span className="rounded-full bg-surface/80 px-2.5 py-1 text-[10px] text-on-surface-variant/60">
            {snapshot?.budget_enforced
              ? t("autonomy.organism.budget_enforced")
              : t("autonomy.organism.budget_unlimited")}
          </span>
        </div>

        <div className="mt-3 flex flex-wrap gap-1.5">
          <button
            type="button"
            disabled={busy || !snapshot}
            onClick={() => onToggleEnabled(!enabled)}
            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[10px] disabled:opacity-40 ${
              enabled
                ? "text-error hover:bg-error/10"
                : "bg-primary/10 text-primary hover:bg-primary/15"
            }`}
          >
            {enabled ? t("autonomy.organism.disable") : t("autonomy.organism.enable")}
          </button>
          {enabled &&
            (snapshot?.paused ? (
              <button
                type="button"
                disabled={busy}
                onClick={onResume}
                className="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[10px] text-primary hover:bg-primary/10 disabled:opacity-40"
              >
                <Play size={10} /> {t("autonomy.organism.resume")}
              </button>
            ) : (
              <button
                type="button"
                disabled={busy}
                onClick={onPause}
                className="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[10px] text-on-surface-variant hover:bg-surface-container disabled:opacity-40"
              >
                <Pause size={10} /> {t("autonomy.organism.pause")}
              </button>
            ))}
        </div>

        {snapshot && (
          <div className="mt-3 grid grid-cols-2 gap-2 text-2xs sm:grid-cols-4">
            <div className="rounded-lg bg-surface/80 px-2.5 py-2">
              <div className="text-on-surface-variant/45">{t("autonomy.organism.decisions")}</div>
              <div className="mt-0.5 font-mono text-sm font-semibold text-on-surface">
                {snapshot.decisions}
              </div>
            </div>
            <div className="rounded-lg bg-surface/80 px-2.5 py-2">
              <div className="text-on-surface-variant/45">{t("autonomy.organism.completed")}</div>
              <div className="mt-0.5 font-mono text-sm font-semibold text-on-surface">
                {snapshot.episodes.completed}/{snapshot.episodes.total}
              </div>
            </div>
            <div className="rounded-lg bg-surface/80 px-2.5 py-2">
              <div className="text-on-surface-variant/45">{t("autonomy.organism.objects")}</div>
              <div className="mt-0.5 font-mono text-sm font-semibold text-on-surface">
                {snapshot.frontiers.length}
              </div>
            </div>
            <div className="rounded-lg bg-surface/80 px-2.5 py-2">
              <div className="text-on-surface-variant/45">{t("autonomy.organism.next_decision")}</div>
              <div className="mt-0.5 font-mono text-xs font-semibold text-on-surface">
                {formatTime(snapshot.next_decision_at, t("autonomy.organism.not_scheduled"))}
              </div>
            </div>
          </div>
        )}
        <p className="mt-2 text-[10px] leading-relaxed text-on-surface-variant/45">
          {t("autonomy.organism.policy", { version: snapshot?.policy_version ?? "-" })}
        </p>
      </section>

      {error && (
        <div className="rounded-lg border border-error/20 bg-error/5 px-3 py-2 text-2xs text-error">
          {error}
        </div>
      )}

      <section className="rounded-xl border border-outline-variant/20 bg-surface p-3">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Radar size={13} /> {t("autonomy.organism.focus")}
        </div>
        {(snapshot?.frontiers.length ?? 0) === 0 ? (
          <div className="rounded-lg border border-dashed border-outline-variant/30 px-3 py-4 text-center text-[11px] text-on-surface-variant/45">
            {t("autonomy.organism.no_objects")}
          </div>
        ) : (
          <div className="space-y-1.5">
            {snapshot!.frontiers.map((frontier) => (
              <div
                key={frontier.id}
                className="flex items-center justify-between gap-2 rounded-lg bg-surface-container-low px-2.5 py-1.5 text-[10px]"
              >
                <span
                  className="truncate font-mono text-on-surface-variant/75"
                  title={frontier.source_ref}
                >
                  {frontier.source_ref || frontier.id}
                </span>
                <span className="shrink-0 text-on-surface-variant/45">
                  {t("autonomy.organism.slot", { slot: frontier.slot_epoch })}
                </span>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-xl border border-outline-variant/20 bg-surface p-3">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Activity size={13} /> {t("autonomy.organism.timeline_title")}
        </div>
        {(snapshot?.timeline.length ?? 0) === 0 ? (
          <div className="rounded-lg border border-dashed border-outline-variant/30 px-3 py-4 text-center text-[11px] text-on-surface-variant/45">
            {t("autonomy.organism.no_timeline")}
          </div>
        ) : (
          <ol className="space-y-1.5">
            {snapshot!.timeline.map((entry, index) => (
              <li
                key={`${entry.at}-${index}`}
                className="flex items-start gap-2 rounded-lg bg-surface-container-low px-2.5 py-1.5"
              >
                <span className="mt-0.5 shrink-0 font-mono text-[9px] text-on-surface-variant/40">
                  {formatTime(entry.at, "-")}
                </span>
                <div className="min-w-0">
                  <div className="text-[10px] font-medium text-on-surface-variant/80">
                    {TIMELINE_KEYS[entry.kind] ? t(TIMELINE_KEYS[entry.kind]) : entry.kind}
                  </div>
                  <div
                    className="truncate text-[10px] text-on-surface-variant/55"
                    title={entry.summary}
                  >
                    {entry.summary}
                  </div>
                </div>
              </li>
            ))}
          </ol>
        )}
      </section>

      <section className="rounded-xl border border-outline-variant/20 bg-surface p-3">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Lightbulb size={13} /> {t("autonomy.organism.interest")}
        </div>
        <div className="rounded-lg border border-dashed border-outline-variant/30 px-3 py-4 text-center text-[11px] text-on-surface-variant/45">
          {t("autonomy.organism.insufficient")}
        </div>
      </section>

      <section className="rounded-xl border border-outline-variant/20 bg-surface p-3">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Lightbulb size={13} /> {t("autonomy.organism.discoveries")}
        </div>
        {(snapshot?.discoveries?.length ?? 0) === 0 ? (
          <div className="rounded-lg border border-dashed border-outline-variant/30 px-3 py-4 text-center text-[11px] text-on-surface-variant/45">
            {t("autonomy.organism.no_discoveries")}
          </div>
        ) : (
          <div className="space-y-2">
            {snapshot!.discoveries!.map((discovery) => (
              <article
                key={discovery.id}
                className="rounded-lg border border-outline-variant/20 bg-surface-container-low px-2.5 py-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <p className="text-[11px] leading-snug text-on-surface-variant/85">
                    {discovery.question}
                  </p>
                  <span className="shrink-0 rounded bg-secondary/10 px-1.5 py-0.5 text-[9px] uppercase text-secondary">
                    {t(
                      DISCOVERY_STATUS_KEYS[discovery.status] ??
                        "autonomy.organism.discovery_status.pending",
                    )}
                  </span>
                </div>
                {discovery.theme && (
                  <div className="mt-0.5 text-[9px] text-primary/70">
                    {t("autonomy.organism.discovery_theme", { theme: discovery.theme })}
                  </div>
                )}
                <div className="mt-1 text-[9px] text-on-surface-variant/45">
                  {t("autonomy.organism.discovery_evidence", {
                    evidence: discovery.evidence_refs.length,
                    counter: discovery.counterevidence_refs.length,
                  })}
                </div>
                {discovery.evidence_refs[0] && (
                  <div
                    className="mt-0.5 truncate font-mono text-[9px] text-on-surface-variant/35"
                    title={discovery.evidence_refs.join(", ")}
                  >
                    {discovery.evidence_refs[0]}
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-xl border border-outline-variant/20 bg-surface p-3">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Activity size={13} /> {t("autonomy.organism.learning")}
        </div>
        {snapshot?.learning?.last_measurement ? (
          <div className="space-y-1.5">
            <div className="rounded-lg bg-surface-container-low px-2.5 py-2 text-[10px] text-on-surface-variant/70">
              {t("autonomy.organism.learning_last", {
                reward: snapshot.learning.last_measurement.reward,
                lp: snapshot.learning.last_measurement.lp,
                v: snapshot.learning.last_measurement.v,
              })}
            </div>
            <div className="text-[10px] text-on-surface-variant/50">
              {t("autonomy.organism.learning_avail", {
                state: snapshot.learning.last_measurement.availability,
                updates: snapshot.learning.updates,
                baseline: snapshot.learning.baseline,
              })}
            </div>
          </div>
        ) : (
          <div className="rounded-lg border border-dashed border-outline-variant/30 px-3 py-4 text-center text-[11px] text-on-surface-variant/45">
            {t("autonomy.organism.insufficient")}
          </div>
        )}
        <p className="mt-2 text-[10px] leading-relaxed text-on-surface-variant/40">
          {t("autonomy.organism.learning_note")}
        </p>
      </section>

      <section className="rounded-xl border border-outline-variant/20 bg-surface p-3">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <FlaskConical size={13} /> {t("autonomy.organism.lab")}
        </div>
        <p className="text-[10px] leading-relaxed text-on-surface-variant/50">
          {t("autonomy.organism.lab_hint")}
        </p>
        <div className="mt-2 flex items-center gap-2">
          <label className="text-[10px] text-on-surface-variant/55">
            {t("autonomy.organism.lab_seed")}
          </label>
          <input
            type="number"
            value={labSeed}
            onChange={(event) => setLabSeed(Number(event.target.value) || 0)}
            className="w-20 rounded-md border border-outline-variant/30 bg-background px-2 py-1 text-[10px] text-on-surface"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => onRunLab(labSeed)}
            className="rounded-md bg-primary/10 px-2.5 py-1 text-[10px] text-primary hover:bg-primary/15 disabled:opacity-40"
          >
            {t("autonomy.organism.lab_run")}
          </button>
        </div>
        {lastLabRun && (
          <div className="mt-2 rounded-lg bg-surface-container-low px-2.5 py-2 text-[10px] text-on-surface-variant/65">
            {t("autonomy.organism.lab_result", {
              seed: lastLabRun.seed,
              probes: lastLabRun.probes.length,
              objects: lastLabRun.object_count,
            })}
          </div>
        )}
      </section>
    </div>
  );
}

export function OrganismPanel() {
  const {
    snapshot,
    loading,
    busy,
    error,
    lastLabRun,
    refresh,
    setEnabled,
    pause,
    resume,
    runLab,
  } = useOrganismStore();

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 1_000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  return (
    <OrganismView
      snapshot={snapshot}
      loading={loading}
      busy={busy}
      error={error}
      lastLabRun={lastLabRun}
      onRefresh={() => void refresh()}
      onToggleEnabled={(value) => void setEnabled(value)}
      onPause={() => void pause()}
      onResume={() => void resume()}
      onRunLab={(seed) => void runLab(seed, 20)}
    />
  );
}
