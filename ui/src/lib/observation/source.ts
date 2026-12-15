import { invoke } from "@tauri-apps/api/core";

export type LocalKind = "window" | "display" | "camera";
export type ObservationSource = { kind: LocalKind } | { kind: "stream"; sourceId: string };
export interface Frame {
  session: string;
  sequence: number;
  capturedAt: number;
  jpeg: string;
}

type Sample = Pick<Frame, "capturedAt" | "jpeg">;
export interface Reader {
  next(): Promise<Sample | null>;
  close(): Promise<void>;
}

// A future network decoder resolves a registered source ID in the Host. No URL,
// password or network-specific logic belongs in a frame or the observation UI.
export type OpenSource = (source: ObservationSource, session: string, signal: AbortSignal) => Promise<Reader>;

async function browserReader(kind: LocalKind, signal: AbortSignal): Promise<Reader> {
  const media = navigator.mediaDevices;
  if (!media || !(kind === "camera" ? media.getUserMedia : media.getDisplayMedia))
    throw new Error("unsupported");
  const stream = kind === "camera"
    ? await media.getUserMedia({ video: true, audio: false })
    : await media.getDisplayMedia({ video: true, audio: false });
  const track = stream.getVideoTracks()[0];
  const video = document.createElement("video");
  let closed = false;
  const close = async () => {
    if (closed) return;
    closed = true;
    signal.removeEventListener("abort", close);
    stream.getTracks().forEach(t => t.stop());
    video.srcObject = null;
  };
  // Never silently substitute a whole monitor for a window.
  if (signal.aborted || !track || stream.getAudioTracks().length || (kind !== "camera" &&
      track.getSettings().displaySurface !== (kind === "display" ? "monitor" : "window"))) {
    await close();
    throw new Error("ended");
  }
  signal.addEventListener("abort", close, { once: true });
  video.muted = true;
  video.playsInline = true;
  video.srcObject = stream;
  try { await video.play(); } catch (e) { await close(); throw e; }
  const canvas = document.createElement("canvas");
  return {
    async next() {
      if (track.readyState !== "live" || track.muted) throw new Error("ended");
      if (!video.videoWidth || video.readyState < 2) return null;
      const scale = Math.min(1, 1440 / Math.max(video.videoWidth, video.videoHeight));
      canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
      canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("unsupported");
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      return { capturedAt: Date.now(), jpeg: canvas.toDataURL("image/jpeg", 0.83) };
    },
    close,
  };
}

export const openLocal: OpenSource = async ({ kind }, session, signal) => {
  if (kind === "stream") throw new Error("unsupported");
  if (!("__TAURI_INTERNALS__" in window)) return browserReader(kind, signal);
  const send = (action: string) => invoke<string>("observation_source", { session, action });
  const started = await send(kind);
  if (started === "unsupported" && !signal.aborted) return browserReader(kind, signal);
  if (started !== "pending") throw new Error(started);
  return {
    async next() {
      const payload = await send("poll");
      if (payload === "pending") return null;
      const split = payload.indexOf(":");
      if (split < 1) throw new Error("ended");
      return { capturedAt: Number(payload.slice(0, split)), jpeg: "data:image/jpeg;base64," + payload.slice(split + 1) };
    },
    async close() { await send("stop"); },
  };
};

// One in-flight read. Late opens, frames and errors cannot revive a stopped session.
export function startSource(source: ObservationSource, onFrame: (frame: Frame) => void,
  onEnd: (reason: "unsupported" | "ended") => void, open: OpenSource = openLocal) {
  const session = crypto.randomUUID();
  const controller = new AbortController();
  const signal = controller.signal;
  let reader: Reader | undefined;
  let timer: number | undefined;
  let sequence = 0;
  let readDeadline: number | undefined;
  const firstFrame = window.setTimeout(() => fail(new Error("ended")), 120_000);
  function stop() {
    if (signal.aborted) return;
    controller.abort();
    window.clearTimeout(timer);
    window.clearTimeout(firstFrame);
    window.clearTimeout(readDeadline);
    void reader?.close().catch(() => {});
  }
  function fail(error: unknown) {
    if (signal.aborted) return;
    stop();
    onEnd(error instanceof Error && error.message === "unsupported" ? "unsupported" : "ended");
  }
  async function poll() {
    if (signal.aborted || !reader) return;
    try {
      // A successful poll can return no image on a stationary desktop. A hung
      // reader is a different failure and must not keep stale frames alive.
      readDeadline = window.setTimeout(() => fail(new Error("ended")), 10_000);
      const sample = await reader.next();
      window.clearTimeout(readDeadline);
      if (signal.aborted) return;
      if (sample) {
        window.clearTimeout(firstFrame);
        onFrame({ ...sample, session, sequence: ++sequence });
      }
      if (!signal.aborted) timer = window.setTimeout(poll, 250);
    } catch (error) { fail(error); }
  }
  void open(source, session, signal).then(async value => {
    if (signal.aborted) { await value.close(); return; }
    reader = value;
    await poll();
  }).catch(fail);
  return stop;
}
