import { useEffect, useRef, useState } from "react";
import { voiceConnection, voiceFetch } from "../voice/client";
import type { Finding } from "./analysis";
import type { LocalKind } from "./source";

export type ObservationCommand = {
  id: string; action: "start" | "stop"; source?: LocalKind; minutes?: number; condition?: string;
};
export const CONTROL_EVENT = "observation-command";
export const CONTROL_READY = "observation-ready";
export const visualStatus: {
  state: "stopped" | "starting" | "observing" | "error"; source: LocalKind | null;
  changes: (Finding & { captured_at_ms: number })[];
  condition: string;
  analyzing: boolean;
} = { state: "stopped", source: null, changes: [], condition: "", analyzing: false };

export function useObservationControl(open: () => Promise<void>,
  mode: "legacy" | "companion" | "preview" = "legacy", onNotice?: () => Promise<void>) {
  const openRef = useRef(open);
  openRef.current = open;
  const noticeRef = useRef(onNotice);
  noticeRef.current = onNotice;
  const [observing, setObserving] = useState(false);
  const [notice, setNotice] = useState<{ notification_id: string; text: string }>();
  const [command, setCommand] = useState<ObservationCommand>();
  useEffect(() => {
    let stopped = false, busy = false, pending: ObservationCommand | undefined;
    let accepted = "";
    let displayed = "";
    const send = () => {
      if (!pending) return;
      if (mode === "companion") return;
      if (pending.action === "stop" && visualStatus.state === "stopped") {
        accepted = pending.id; pending = undefined;
        return;
      }
      window.dispatchEvent(new CustomEvent(CONTROL_EVENT, { detail: pending }));
    };
    const ready = () => send();
    const applied = (event: Event) => {
      const id = (event as CustomEvent<string>).detail;
      if (id === pending?.id) { accepted = id; pending = undefined; }
    };
    window.addEventListener(CONTROL_READY, ready);
    window.addEventListener("observation-applied", applied);
    let request: AbortController | undefined;
    async function poll() {
      if (busy || stopped) return;
      busy = true;
      request = new AbortController();
      const timeout = window.setTimeout(() => request?.abort(), 5000);
      try {
        const connection = await voiceConnection();
        if (!connection.allowed || stopped || request.signal.aborted) return;
        const response = await voiceFetch(connection, "/observation/control", undefined, request.signal);
        const data = await response.json();
        if (stopped) return;
        setObserving(data.visual?.state === "observing" || data.visual?.state === "starting");
        const nextNotice = mode === "legacy" ? data.notices?.[0]
          : mode === "companion" ? data.notices?.find((n: { state: string }) => n.state !== "matched") : undefined;
        setNotice(nextNotice);
        if (nextNotice && nextNotice.notification_id !== displayed) {
          displayed = nextNotice.notification_id;
          if (mode === "legacy") await openRef.current();
          else await noticeRef.current?.();
        }
        if (data.command && data.command.id !== accepted && data.command.id !== pending?.id) {
          pending = data.command;
          if (pending?.action === "start" || mode === "companion") {
            setCommand(pending);
            await openRef.current();
          }
          send();
        }
        await voiceFetch(connection, "/observation/control", {
          ...(mode === "companion" ? { surface: "companion" } : visualStatus), command_id: accepted,
        }, request.signal);
      } catch { /* The next poll refreshes state. Never repeat a completed command. */ }
      finally { window.clearTimeout(timeout); busy = false; }
    }
    const timer = window.setInterval(() => void poll(), 2000);
    return () => {
      stopped = true; request?.abort(); window.clearInterval(timer);
      window.removeEventListener(CONTROL_READY, ready);
      window.removeEventListener("observation-applied", applied);
    };
  }, []);
  const dismiss = async () => {
    if (!notice) return;
    const connection = await voiceConnection();
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 5000);
    try {
      await voiceFetch(connection, "/observation/control", {
        ...(mode === "companion" ? { surface: "companion" } : visualStatus), ack: [notice.notification_id] },
        controller.signal);
    } finally {
      window.clearTimeout(timer);
    }
    setNotice(undefined);
  };
  return { notice, dismiss, command, observing };
}
