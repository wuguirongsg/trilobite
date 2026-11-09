import { useEffect, useRef, useState } from "react";
import { resolveSidecarPort, sidecarUrl } from "../../lib/sidecar";

const VOICE_CHANNEL = "trilobite:companion-voice-activity";
const REFRESH_MS = 2_000;
const VOICE_EXPIRY_MS = 6_000;

interface ActivityRun {
  lane_kind?: string;
  conversation_id?: string;
  status: string;
  cancel_requested?: boolean;
}

/** Publish presentation state only; this channel cannot start voice or tasks. */
export function useCompanionVoiceActivity(active: boolean) {
  const latest = useRef(active);
  latest.current = active;
  const channelRef = useRef<BroadcastChannel | null>(null);

  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") return;
    const channel = new BroadcastChannel(VOICE_CHANNEL);
    channelRef.current = channel;
    const publish = () => channel.postMessage({ type: "voice", active: latest.current });
    channel.onmessage = ({ data }) => { if (data?.type === "query") publish(); };
    publish();
    return () => {
      channel.postMessage({ type: "voice", active: false });
      channel.close();
      channelRef.current = null;
    };
  }, []);

  useEffect(() => {
    channelRef.current?.postMessage({ type: "voice", active });
  }, [active]);
}

/** Observe existing B/A runs and the robot's window-owned voice session. */
export function useCompanionActivity(): boolean {
  const [running, setRunning] = useState(false);
  const [voiceActive, setVoiceActive] = useState(false);
  const [visible, setVisible] = useState(() => !document.hidden);

  useEffect(() => {
    let disposed = false;
    let interval: number | undefined;
    let voiceExpiry: number | undefined;
    let request: AbortController | null = null;
    const channel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(VOICE_CHANNEL);

    if (channel) channel.onmessage = ({ data }) => {
      if (disposed || document.hidden || data?.type !== "voice" || typeof data.active !== "boolean") return;
      window.clearTimeout(voiceExpiry);
      setVoiceActive(data.active);
      // A closed/crashed/reloaded robot must not leave a stale active icon.
      if (data.active) voiceExpiry = window.setTimeout(() => setVoiceActive(false), VOICE_EXPIRY_MS);
    };

    const refresh = async () => {
      if (request || disposed || document.hidden) return;
      const controller = new AbortController();
      request = controller;
      const timeout = window.setTimeout(() => {
        controller.abort();
        if (!disposed && request === controller) {
          request = null;
          setRunning(false);
        }
      }, 3_000);
      try {
        const port = await resolveSidecarPort();
        if (controller.signal.aborted) return;
        const response = await fetch(sidecarUrl(port, "/chat/runs"), { signal: controller.signal });
        if (!response.ok) throw new Error("Run status unavailable");
        const data = await response.json() as { runs: ActivityRun[] };
        if (!disposed && !controller.signal.aborted && !document.hidden) {
          setRunning(data.runs.some((run) => run.status === "running" && !run.cancel_requested
            && (run.lane_kind === "companion_a" || run.lane_kind === "companion_b"
              || run.conversation_id?.startsWith("companion:"))));
        }
      } catch {
        if (!disposed && request === controller) setRunning(false);
      } finally {
        window.clearTimeout(timeout);
        if (request === controller) request = null;
      }
    };

    const tick = () => {
      channel?.postMessage({ type: "query" });
      void refresh();
    };
    const onVisibility = () => {
      window.clearInterval(interval);
      window.clearTimeout(voiceExpiry);
      request?.abort();
      request = null;
      setVisible(!document.hidden);
      setRunning(false);
      setVoiceActive(false);
      if (!document.hidden) {
        tick();
        interval = window.setInterval(tick, REFRESH_MS);
      }
    };

    onVisibility();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      disposed = true;
      window.clearInterval(interval);
      window.clearTimeout(voiceExpiry);
      request?.abort();
      channel?.close();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return visible && (running || voiceActive);
}
