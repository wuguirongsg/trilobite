import { listen } from "@tauri-apps/api/event";
import { useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";
import { resultRequest, type VoiceResult } from "../../lib/voice/results";

interface Lease { lease_id: string; url: string; html: string; initial_state: unknown; checkpoint: { state: unknown } | null }
interface Message { type: string; id?: string; ok?: boolean; error?: string; state?: unknown; state_seq?: number }

/** Generated code runs only in the opaque-origin frame, never in this document. */
export function InteractiveResult({ result, onReady }: { result: VoiceResult; onReady?: () => void }) {
  const t = useT();
  const frame = useRef<HTMLIFrameElement>(null);
  const [lease, setLease] = useState<Lease | null>(null);
  const [frameSource, setFrameSource] = useState<string>();
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [paused, setPaused] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const restore = useRef<(state: unknown) => void>(() => {});
  const readyCallback = useRef(onReady);
  readyCallback.current = onReady;
  useEffect(() => {
    let cleanup: (() => void)[] = [], active = true;
    void Promise.all([listen("voice-result-hidden", () => setPaused(true)),
      listen("voice-result-selected", () => setPaused(false))]).then(values => {
      if (active) cleanup = values; else values.forEach(fn => fn());
    }).catch(() => {});
    return () => { active = false; cleanup.forEach(fn => fn()); };
  }, []);
  useEffect(() => {
    if (paused) return;
    let active = true, current: Lease | null = null, port: MessagePort | null = null, blobUrl: string | undefined;
    let pollTimer: ReturnType<typeof setTimeout> | undefined, readyTimer: ReturnType<typeof setTimeout> | undefined;
    let stateTimer: ReturnType<typeof setTimeout> | undefined;
    let queuedState: Message | null = null;
    let themeObserver: MutationObserver | undefined;
    const pending = new Map<string, (value: Message) => void>();
    const report = (message: Message) => current && resultRequest("presentation_report", { lease_id: current.lease_id, message });
    setLease(null); setReady(false); setError("");
    setFrameSource(undefined);
    // CSP remains active for this document's lifetime. All later instances also
    // use blob URLs, so removing/replacing a resource lease cannot widen it.
    if (!window.document.head.querySelector("meta[data-presentation-frame-policy]")) {
      const policy = window.document.createElement("meta");
      policy.httpEquiv = "Content-Security-Policy"; policy.content = "frame-src blob:";
      policy.dataset.presentationFramePolicy = "1"; window.document.head.append(policy);
    }
    const fail = (cause: unknown) => { if (active) setError(cause instanceof Error ? cause.message : String(cause)); };
    const poll = async () => {
      if (!active || !current) return;
      try {
        const value = await resultRequest<{ commands: unknown[] }>("presentation_poll", { lease_id: current.lease_id });
        if (active) for (const command of value.commands) port?.postMessage(command);
      } catch (cause) { fail(cause); return; }
      if (active) pollTimer = setTimeout(() => void poll(), 500);
    };
    const load = () => {
      if (!active || !current || !frame.current?.contentWindow) return;
      port?.close();
      const channel = new MessageChannel(); port = channel.port1;
      port.onmessage = ({ data }: MessageEvent<Message>) => {
        if (!active || !data || !["ready", "state", "receipt", "interaction"].includes(data.type)) return;
        try { if (JSON.stringify(data).length > 131072) throw Error("presentation_message_too_large"); }
        catch (cause) { fail(cause); return; }
        if (data.type === "ready") {
          void report(data)?.then(() => {
            if (active) { clearTimeout(readyTimer); setReady(true); readyCallback.current?.(); }
          }).catch(fail);
          void poll();
        } else if (data.type === "state") {
          clearTimeout(stateTimer);
          queuedState = data;
          stateTimer = setTimeout(() => { queuedState = null; void report(data)?.catch(fail); }, 200);
        } else if (data.type === "receipt") {
          if (data.id) { pending.get(data.id)?.(data); pending.delete(data.id); }
          void report(data)?.catch(fail);
        }
      };
      frame.current.contentWindow.postMessage({ type: "presentation-bootstrap", initial_state: current.initial_state }, "*", [channel.port2]);
      const syncTheme = () => {
        const style = getComputedStyle(window.document.documentElement);
        const keys = { background: "--ink-background", foreground: "--ink-on-surface", muted: "--ink-on-surface-variant",
          surface: "--ink-surface-container-low", border: "--ink-outline-variant", primary: "--ink-primary", error: "--ink-error" };
        port?.postMessage({ id: crypto.randomUUID(), action: "theme", args: Object.fromEntries(Object.entries(keys)
          .map(([name, token]) => [name, style.getPropertyValue(token).trim()]).filter(([, value]) => value)) });
      };
      syncTheme(); themeObserver?.disconnect(); themeObserver = new MutationObserver(syncTheme);
      themeObserver.observe(window.document.documentElement, { attributes: true, attributeFilter: ["class", "style", "data-theme"] });
      restore.current = state => {
        const id = crypto.randomUUID();
        pending.set(id, message => { if (!message.ok) fail(message.error || "state_restore_failed"); });
        port?.postMessage({ id, action: "restore", args: state });
      };
    };
    const element = frame.current;
    element?.addEventListener("load", load);
    void resultRequest<Lease>("presentation_lease", { result_id: result.result_id, revision: result.revision }).then(value => {
      current = value;
      if (!active) { void resultRequest("presentation_close", { lease_id: value.lease_id }); return; }
      setLease(value);
      blobUrl = URL.createObjectURL(new Blob([value.html], { type: "text/html" }));
      setFrameSource(blobUrl);
      readyTimer = setTimeout(() => fail(t("companion.presentation.timeout")), 15000);
    }).catch(fail);
    return () => {
      active = false; clearTimeout(pollTimer); clearTimeout(readyTimer); clearTimeout(stateTimer);
      themeObserver?.disconnect();
      element?.removeEventListener("load", load);
      port?.postMessage({ id: crypto.randomUUID(), action: "dispose", args: {} }); port?.close();
      restore.current = () => {};
      if (blobUrl) URL.revokeObjectURL(blobUrl);
      if (current) {
        const closing = current;
        // Preserve the last drag even when the window is hidden before debounce.
        void Promise.resolve(queuedState ? report(queuedState) : undefined).catch(() => {}).then(() =>
          resultRequest("presentation_close", { lease_id: closing.lease_id })).catch(() => {});
      }
    };
  }, [result.result_id, result.revision, paused, attempt, t]);
  return <section className="voice-interactive-result">
    <div className="voice-interactive-status" role="status">
      <span>{error ? t("companion.presentation.failed") : ready ? t("companion.presentation.ready") : t("companion.presentation.loading")}</span>
      {ready && lease?.checkpoint && <button type="button" onClick={() => restore.current(lease.checkpoint!.state)}>{t("companion.presentation.restore")}</button>}
      {ready && <button type="button" onClick={() => restore.current(lease?.initial_state)}>{t("companion.presentation.reset")}</button>}
      {error && <button type="button" onClick={() => setAttempt(value => value + 1)}>{t("companion.presentation.retry")}</button>}
    </div>
    {error && <p role="alert" className="voice-interactive-error">{error}</p>}
    <iframe ref={frame} title={result.title} sandbox="allow-scripts" referrerPolicy="no-referrer"
      allow="camera 'none'; microphone 'none'; geolocation 'none'; payment 'none'; clipboard-read 'none'; clipboard-write 'none'"
      src={!paused ? frameSource : undefined} className="voice-interactive-frame" />
  </section>;
}
