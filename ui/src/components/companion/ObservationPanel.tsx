import { useCallback, useEffect, useRef, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { Camera, Monitor, ScanEye, Square, AppWindow } from "lucide-react";
import { useT } from "../../i18n";
import { startSource, type LocalKind, type Frame } from "../../lib/observation/source";

const SOURCES = [["window", AppWindow], ["display", Monitor], ["camera", Camera]] as const;
const LIFETIME = 30 * 60_000;

export function ObservationPanel({ visible, onActive }: {
  visible: boolean; onActive: (active: boolean) => void;
}) {
  const t = useT();
  const [kind, setKind] = useState<LocalKind>("window");
  const [frame, setFrame] = useState<Frame>();
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<"ended" | "unsupported">();
  const release = useRef<() => void>();
  const stop = useCallback(() => {
    release.current?.();
    release.current = undefined;
    setFrame(undefined);
    setRunning(false);
    onActive(false);
  }, [onActive]);

  useEffect(() => {
    if (!running) return;
    const hidden = () => { if (document.hidden) stop(); };
    const off = listen<string>("voice-window-hidden", e => {
      if (e.payload === "companion-control") stop();
    }).catch(() => undefined);
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("pagehide", stop);
    const expiry = window.setTimeout(stop, LIFETIME);
    return () => {
      void off.then(remove => remove?.());
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("pagehide", stop);
      window.clearTimeout(expiry);
      stop();
    };
  }, [running, stop]);

  const start = () => {
    if (release.current || document.hidden) return;
    setError(undefined);
    setRunning(true);
    onActive(true);
    release.current = startSource({ kind }, setFrame, reason => {
      setError(reason);
      stop();
    });
  };

  return (
    <section hidden={!visible} aria-label={t("companion.observation.title")}
      className="h-full overflow-y-auto bg-surface text-on-surface">
      <div className="mx-auto flex h-full max-w-6xl flex-col gap-4 p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-1 rounded-xl bg-surface-container p-1"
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
          <button type="button" onClick={running ? stop : start}
            className="flex items-center gap-2 rounded-xl bg-primary px-4 py-2 text-sm font-medium text-on-primary">
            {running ? <Square size={14} fill="currentColor" /> : <ScanEye size={16} />}
            {t(running ? "companion.observation.stop" : "companion.observation.start")}
          </button>
        </div>
        <div className="relative flex min-h-48 flex-1 items-center justify-center overflow-hidden rounded-2xl border border-outline-variant/40 bg-surface-container">
          {frame && visible ? (
            <img className="absolute inset-0 h-full w-full object-contain" alt={t("companion.observation.preview")}
              src={frame.jpeg} draggable={false} />
          ) : (
            <div className="flex flex-col items-center gap-3 text-sm text-on-surface-variant" role="status">
              <ScanEye size={36} strokeWidth={1.4} />
              {error ? t(`companion.observation.${error}`) : t(running ? "companion.observation.starting" : "companion.observation.preview")}
            </div>
          )}
        </div>
        <div className="flex flex-wrap justify-between gap-2 pb-3 text-xs text-on-surface-variant">
          <span>{t("companion.observation.local")}</span>
          <span>{t("companion.observation.timeout")}</span>
        </div>
      </div>
    </section>
  );
}
