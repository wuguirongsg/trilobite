import {
  Activity,
  AlertTriangle,
  BrainCircuit,
  Clock3,
  Eye,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { useEffect } from "react";
import { useT, type I18nKey } from "../../i18n";
import { strongestDrives, type AutonomyDrive } from "../../lib/autonomy";
import { useAutonomyStore } from "../../stores/autonomyStore";

const DRIVE_LABEL_KEYS: Record<AutonomyDrive, I18nKey> = {
  uncertainty: "autonomy.drive.uncertainty",
  contradiction: "autonomy.drive.contradiction",
  staleness: "autonomy.drive.staleness",
  unfinished: "autonomy.drive.unfinished",
  failure: "autonomy.drive.failure",
  opportunity: "autonomy.drive.opportunity",
};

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
  const { snapshot, loading, error, refresh } = useAutonomyStore();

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
  const proposedCandidates = snapshot.candidates.filter((candidate) => candidate.status === "proposed");

  return (
    <div className="absolute inset-0 overflow-y-auto bg-background p-4 cyber-scrollbar">
      <section className="rounded-xl border border-primary/20 bg-primary/5 p-3.5">
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-2.5">
            <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <Eye size={16} />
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
            <div className="text-on-surface-variant/45">{t("autonomy.candidates")}</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-on-surface">{proposedCandidates.length}</div>
          </div>
          <div className="rounded-lg bg-surface/80 px-2.5 py-2">
            <div className="text-on-surface-variant/45">{t("autonomy.seen_topics")}</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-on-surface">{snapshot.seen_event_keys}</div>
          </div>
        </div>
      </section>

      <section className="mt-4">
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

      <section className="mt-4">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Sparkles size={13} /> {t("autonomy.candidates")}
        </div>
        {proposedCandidates.length === 0 ? (
          <div className="rounded-xl border border-dashed border-outline-variant/30 px-4 py-5 text-center text-xs text-on-surface-variant/45">
            {t("autonomy.no_candidates")}
          </div>
        ) : (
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
        )}
      </section>

      <section className="mt-4 pb-3">
        <div className="mb-2 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-on-surface-variant/55">
          <Activity size={13} /> {t("autonomy.recent_activity")}
        </div>
        {snapshot.recent_events.length === 0 ? (
          <div className="rounded-xl border border-dashed border-outline-variant/30 px-4 py-5 text-center text-xs text-on-surface-variant/45">{t("autonomy.no_activity")}</div>
        ) : (
          <div className="rounded-xl border border-outline-variant/20 bg-surface px-3">
            {snapshot.recent_events.slice(0, 10).map((event, index) => (
              <div key={event.id} className={`py-2.5 ${index ? "border-t border-outline-variant/15" : ""}`}>
                <div className="flex items-center justify-between gap-2 text-[10px] text-on-surface-variant/45">
                  <span className="font-mono uppercase">{event.source} · {event.kind}</span>
                  <span className="flex shrink-0 items-center gap-1"><Clock3 size={10} />{formatTime(event.observed_at, t("autonomy.never_active"))}</span>
                </div>
                <p className="mt-1 line-clamp-2 text-2xs leading-relaxed text-on-surface-variant/75">{event.summary}</p>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
