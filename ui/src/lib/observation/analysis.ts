import { voiceConnection, voiceFetch } from "../voice/client";
import type { Change } from "./changes";

export type Target = { id: string; name: string; engine?: "jev" | "vision" };
export type Finding = { state: "match" | "clear" | "unknown"; summary: string };
export type Outcome = Finding | "failed" | "skipped" | "pending" | "cancelled";
export type Review = (event: Change, outcome: Outcome) => void;

async function request<T>(path: string, body: unknown, signal: AbortSignal): Promise<T> {
  const controller = new AbortController();
  const cancel = () => controller.abort();
  signal.addEventListener("abort", cancel, { once: true });
  const timer = window.setTimeout(cancel, 25_000);
  try {
    const context = await voiceConnection();
    if (signal.aborted || controller.signal.aborted || document.hidden ||
        !context.allowed || !context.window_visible || !["companion-control", "observation-preview"].includes(context.window_id)) {
      throw new Error("unavailable");
    }
    const response = await voiceFetch(context, path, body, controller.signal);
    return await response.json();
  } finally {
    window.clearTimeout(timer);
    signal.removeEventListener("abort", cancel);
  }
}

export async function targetModel(signal: AbortSignal): Promise<Target> {
  return request("/observation/model", undefined, signal);
}

async function compare(event: Change, target: Target, condition: string, signal: AbortSignal): Promise<Finding> {
  return request("/observation/compare", {
    ...(target.engine === "jev" ? {} : { before: event.before.jpeg }),
    after: event.after.jpeg, target: target.id, condition,
  }, signal);
}

// One inference plus one replaceable pending pair per authorized source. Count
// attempts (including errors), never retry implicitly or send frames after stop.
export function analyzeChanges(target: Target, condition: string, limit: number, review: Review,
  onCount: (count: number) => void, run = compare) {
  const controller = new AbortController();
  let current: Change | undefined;
  let pending: Change | undefined;
  let count = 0;
  let paused = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let lastStarted = -Infinity;
  function pump() {
    if (current || timer || !pending || paused || controller.signal.aborted) return;
    const wait = Math.max(0, lastStarted + (target.engine ? 3000 : 0) - Date.now());
    if (wait) {
      timer = setTimeout(() => { timer = undefined; pump(); }, wait);
      return;
    }
    const next = pending;
    pending = undefined;
    if (count >= limit) { review(next, "skipped"); return; }
    void dispatch(next);
  }
  async function dispatch(event: Change) {
    current = event;
    lastStarted = Date.now();
    onCount(++count);
    try {
      const result = await run(event, target, condition, controller.signal);
      if (!controller.signal.aborted) review(event, result);
    } catch {
      if (!controller.signal.aborted) {
        paused = true;
        review(event, "failed");
        if (pending) review(pending, "skipped");
        pending = undefined;
      }
    } finally {
      current = undefined;
      pump();
    }
  }
  return {
    push(event: Change) {
      if (controller.signal.aborted) return;
      if (paused || count >= limit) { review(event, "skipped"); return; }
      review(event, "pending");
      if (pending) review(pending, "skipped");
      pending = event;
      pump();
    },
    stop() {
      if (controller.signal.aborted) return;
      controller.abort();
      clearTimeout(timer);
      timer = undefined;
      if (current) review(current, "cancelled");
      if (pending) review(pending, "cancelled");
      pending = undefined;
    },
  };
}


// 画面命中只上报一次（token 由命中的那一帧生成）：sidecar 写进语音通知队列，
// 由语音循环 /b/notifications 取走朗读。失败不打断观察。
export async function reportAlert(token: string, text: string): Promise<void> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 8_000);
  try {
    const context = await voiceConnection();
    if (!context.allowed || controller.signal.aborted) return;
    await voiceFetch(context, "/observation/alert", { token, text }, controller.signal);
  } catch {
    // 播报是增强链路，失败下一条变化仍会继续判断。
  } finally {
    window.clearTimeout(timer);
  }
}
