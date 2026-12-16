import { useCallback, useEffect, useRef, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { Bell, Camera, Monitor, ScanEye, Square, AppWindow, X } from "lucide-react";
import { useT } from "../../i18n";
import { startSource, type LocalKind, type Frame } from "../../lib/observation/source";
import { observeChanges, HISTORY_LIMIT, type Change } from "../../lib/observation/changes";
import { ObservationAnalysis, type Analysis } from "./ObservationAnalysis";
import { ObservationPreview } from "./ObservationPreview";
import { reportAlert, type Outcome, type Review } from "../../lib/observation/analysis";
import { CONTROL_EVENT, CONTROL_READY, visualStatus, type ObservationCommand } from "../../lib/observation/control";

const SOURCES = [["window", AppWindow], ["display", Monitor], ["camera", Camera]] as const;

export function ObservationPanel({ visible, onActive, command, automatic = false, compact = false }: {
  visible: boolean; onActive: (active: boolean) => void;
  command?: ObservationCommand;
  automatic?: boolean;
  compact?: boolean;
}) {
  const t = useT();
  const [kind, setKind] = useState<LocalKind>("window");
  const [frame, setFrame] = useState<Frame>();
  const [changes, setChanges] = useState<(Change & { result?: Outcome })[]>([]);
  const analysis = useRef<Analysis>();
  const [analyzing, setAnalyzing] = useState(false);
  const [alert, setAlert] = useState<{ time: number; summary: string }>();
  const matched = useRef(false);
  const resetBaseline = useRef<() => void>();
  const changeAnalysis = useCallback((enabled: boolean) => {
    matched.current = false;
    setAlert(undefined);
    if (enabled) resetBaseline.current?.();
    setAnalyzing(enabled);
    visualStatus.analyzing = enabled;
  }, []);
  const review: Review = (event, result) => {
    if (typeof result !== "string") visualStatus.changes = [
      { ...result, captured_at_ms: event.after.capturedAt }, ...visualStatus.changes,
    ].slice(0, HISTORY_LIMIT);
    setChanges(history => history.map(item => item.after === event.after ? { ...item, result } : item));
    if (typeof result === "string" || result.state === "unknown") return;
    if (result.state === "match" && !matched.current) {
      setAlert({ time: event.after.capturedAt, summary: result.summary });
      // 一次命中只播一次；杯子一直在手里不重复响，先 clear 过才会再提醒。
      void reportAlert(`vision:${event.after.session}:${event.after.capturedAt}`, result.summary);
    }
    // Dismissing an alert and gaps in coverage don't prove the condition cleared.
    matched.current = result.state === "match";
  };
  const [minutes, setMinutes] = useState(30);
  const [expiresAt, setExpiresAt] = useState(0);
  const running = expiresAt > 0;
  const [error, setError] = useState<"ended" | "unsupported">();
  const release = useRef<() => void>();
  const [autoRequest, setAutoRequest] = useState("");
  const startedRequest = useRef("");
  const stop = useCallback(() => {
    analysis.current?.stop();
    analysis.current = undefined;
    setAnalyzing(false);
    setAlert(undefined);
    release.current?.();
    release.current = undefined;
    resetBaseline.current = undefined;
    setFrame(undefined);
    setChanges([]);
    setExpiresAt(0);
    onActive(false);
    visualStatus.state = "stopped";
    visualStatus.changes = [];
    visualStatus.source = null;
    visualStatus.condition = "";
    visualStatus.analyzing = false;
  }, [onActive]);

  useEffect(() => {
    const apply = (event: Event) => {
      const requested = (event as CustomEvent<ObservationCommand>).detail;
      stop();
      if (requested.action === "start") {
        setKind(requested.source ?? "window");
        setMinutes(requested.minutes ?? 30);
        if (automatic) setAutoRequest(requested.id);
      }
      window.dispatchEvent(new CustomEvent("observation-applied", { detail: requested.id }));
    };
    window.addEventListener(CONTROL_EVENT, apply);
    if (command?.action === "start") {
      setKind(command.source ?? "window");
      setMinutes(command.minutes ?? 30);
      if (automatic) setAutoRequest(command.id);
    }
    window.dispatchEvent(new Event(CONTROL_READY));
    return () => window.removeEventListener(CONTROL_EVENT, apply);
  }, [stop, command, automatic]);

  useEffect(() => {
    if (!running) return;
    const hidden = () => { if (document.hidden) stop(); };
    const off = listen<string>("voice-window-hidden", e => {
      if (e.payload === "companion-control" && !compact) stop();
    }).catch(() => undefined);
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("pagehide", stop);
    const expiry = window.setTimeout(stop, Math.max(0, expiresAt - Date.now()));
    return () => {
      void off.then(remove => remove?.());
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("pagehide", stop);
      window.clearTimeout(expiry);
      stop();
    };
  }, [running, expiresAt, stop, compact]);

  const start = () => {
    if (release.current || document.hidden) return;
    setError(undefined);
    const deadline = Date.now() + minutes * 60_000;
    setExpiresAt(deadline);
    visualStatus.state = "starting";
    visualStatus.source = kind;
    visualStatus.condition = command?.condition ?? "";
    onActive(true);
    const makeDetector = () => observeChanges(change => {
      if (Date.now() >= deadline || document.hidden) { stop(); return; }
      setChanges(history => [change, ...history].slice(0, HISTORY_LIMIT));
      analysis.current?.push(change);
    }, () => { setError("ended"); stop(); }, kind === "camera");
    let detector = makeDetector();
    let latest: Frame | undefined;
    resetBaseline.current = () => {
      // Consent covers the current preview and future changes only. Drop any
      // unsettled change and its older anchor, including in-flight decodes.
      detector.stop();
      detector = makeDetector();
      if (latest) {
        detector.push(latest);
        const initial = { before: latest, after: latest };
        setChanges([initial]);
        analysis.current?.push(initial);
      }
    };
    const stopSource = startSource({ kind }, sample => {
      if (Date.now() >= deadline || document.hidden) { stop(); return; }
      latest = sample;
      visualStatus.state = "observing";
      setFrame(sample);
      detector.push(sample);
    }, reason => {
      setError(reason);
      stop();
    });
    release.current = () => { detector.stop(); stopSource(); };
  };

  useEffect(() => {
    if (!automatic || !autoRequest || startedRequest.current === autoRequest) return;
    startedRequest.current = autoRequest;
    start();
  });

  return (
    <>
    {alert && !compact && <div role="alert" key={alert.time}
      className="fixed bottom-6 right-6 z-50 flex max-w-sm items-start gap-3 rounded-xl border border-outline-variant bg-surface p-4 text-sm text-on-surface shadow-lg">
      <Bell size={18} className="shrink-0 text-primary" />
      <div className="min-w-0">
        <strong>{t("companion.observation.alert")} · {new Date(alert.time).toLocaleTimeString()}</strong>
        <p className="mt-1 max-h-32 overflow-y-auto break-words">{alert.summary}</p>
      </div>
      <button type="button" className="shrink-0" onClick={() => setAlert(undefined)}
        aria-label={t("companion.observation.dismiss")}><X size={16} /></button>
    </div>}
    <section hidden={!visible} aria-label={t("companion.observation.title")}
      className="min-h-0 flex-1 overflow-y-auto bg-surface text-on-surface">
      <div className={compact ? "flex h-full flex-col gap-2 p-3" : "mx-auto flex h-full max-w-6xl flex-col gap-4 p-6"}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          {compact && alert && <span role="status" className="text-xs text-primary">{t("companion.observation.match")}</span>}
          <div style={compact ? { display: "none" } : undefined} className="flex items-center gap-1 rounded-xl bg-surface-container p-1"
            role="group" aria-label={t("companion.observation.source")}>
            {SOURCES.map(([source, Icon]) => (
              <button key={source} type="button" disabled={running} aria-pressed={source === kind}
                onClick={() => { setKind(source); setError(undefined); }}
                className={`flex items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors ${source === kind
                  ? "bg-surface text-primary shadow-sm" : "text-on-surface-variant enabled:hover:text-on-surface disabled:opacity-50"}`}>
                <Icon size={16} />{t(`companion.observation.${source}`)}
              </button>
            ))}
          </div>
          {running ? (
            <span className="text-xs tabular-nums text-on-surface-variant">
              {t("companion.observation.until")} {new Date(expiresAt).toLocaleTimeString()}
            </span>
          ) : !compact && (
            <select value={minutes} onChange={e => setMinutes(Number(e.target.value))}
              className="rounded-lg bg-surface-container p-2 text-sm" aria-label={t("companion.observation.until")}>
              {[5, 30, 120].map(n => <option value={n} key={n}>{t("companion.observation.timeout", { minutes: n })}</option>)}
            </select>
          )}
          <button type="button" onClick={running ? stop : start}
            className="flex items-center gap-2 rounded-xl bg-primary px-4 py-2 text-sm font-medium text-on-primary">
            {running ? <Square size={14} fill="currentColor" /> : <ScanEye size={16} />}
            {t(running ? "companion.observation.stop" : "companion.observation.start")}
          </button>
        </div>
        {kind === "display" && <p className="text-xs text-on-surface-variant">{t("companion.observation.screenNote")}</p>}
        {command?.condition && !frame && <p className="text-sm">{command.condition}</p>}
        {frame && <ObservationAnalysis analysis={analysis} onReview={review} onEnabled={changeAnalysis}
          initialCondition={command?.condition} automatic={automatic} compact={compact}
          maxAnalyses={automatic ? minutes * 20 + 1 : 20} />}
        <div className={compact ? "flex min-h-24 flex-1" : "flex min-h-56 flex-1 gap-4"}>
        <div style={compact ? { minHeight: 90 } : undefined}
          className="relative flex min-h-48 flex-1 items-center justify-center overflow-hidden rounded-2xl border border-outline-variant/40 bg-surface-container">
          {frame && visible ? (
            <ObservationPreview frame={frame} label={t("companion.observation.preview")} />
          ) : (
            <div className="flex flex-col items-center gap-3 text-sm text-on-surface-variant" role="status">
              <ScanEye size={36} strokeWidth={1.4} />
              {error ? t(`companion.observation.${error}`) : t(running ? "companion.observation.starting" : "companion.observation.preview")}
            </div>
          )}
        </div>
        {!compact && <aside className="flex w-72 flex-col gap-3">
          <h2 className="text-sm font-medium">{t("companion.observation.recent")} · {changes.length}/{HISTORY_LIMIT}</h2>
          {changes.length === 0 && <p className="text-xs text-on-surface-variant">{t("companion.observation.empty")}</p>}
          <ol className="min-h-0 overflow-y-auto">
            {visible && changes.map(({ before, after, result }) => (
              <li key={after.sequence} className="mb-3 border-b border-outline-variant/30 pb-3">
                <time className="text-xs tabular-nums text-on-surface-variant">{new Date(after.capturedAt).toLocaleTimeString()}</time>
                <div className="mt-1 grid grid-cols-2 gap-2">
                  {[before, after].map((item, i) => (
                    <div key={i} className="text-xs text-on-surface-variant">
                      <img className="mb-1 aspect-video w-full rounded-md bg-surface-container object-contain" alt="" draggable={false} src={item.jpeg} />
                      {t(i ? "companion.observation.after" : "companion.observation.before")}
                    </div>
                  ))}
                </div>
                {result && <p className="mt-2 break-words text-xs">
                  {typeof result === "string" ? t(`companion.observation.${result}`)
                    : <><strong>{t(`companion.observation.${result.state}`)}</strong> · {result.summary}</>}
                </p>}
              </li>
            ))}
          </ol>
        </aside>}
        </div>
        {!compact && <div className="flex flex-wrap justify-between gap-2 pb-3 text-xs text-on-surface-variant">
          <span>{!analyzing && t("companion.observation.local")}</span>
        </div>}
      </div>
    </section>
    </>
  );
}
