import { create } from "zustand";
import { listen } from "@tauri-apps/api/event";
import { useAgentStore } from "../../stores/agentStore";
import type { AppAction } from "../appControl";
import { VoiceCapture } from "./capture";
import { claimVoice, requestIdentity, voiceConfigPending, voiceConnection, voiceFetch, VoiceServiceError, type VoiceConnection } from "./client";
import { speak } from "./speaker";

type Phase = "idle" | "connecting" | "recording" | "transcribing" | "generating" | "playing" | "ready";
interface VoiceState { phase: Phase; conversationId: string | null; error: string; speechText: string; muted: boolean; realtimeActive: boolean }
export const useVoiceStore = create<VoiceState>(() => ({ phase: "idle", conversationId: null, error: "", speechText: "", muted: false, realtimeActive: false }));
let epoch = 0;
let capture: VoiceCapture | undefined;
let job: { connection: VoiceConnection; id: string; controller: AbortController } | undefined;
let audio: HTMLAudioElement | undefined;
let audioUrl: string | undefined;
let currentWindow: string | undefined;
let unlisteners: (() => void)[] = [];
let initialization: Promise<void> | undefined;
let cancellation: Promise<unknown> = Promise.resolve();
let disposed = false;
let explicitSpeech: { actionId: string; runId: string; done: Promise<SpeechPlaybackResult>; cancel: () => void } | undefined;
const explicitSpeechResults = new Map<string, SpeechPlaybackResult>();
const explicitSpeechRuns = new Set<string>();
const cancelledSpeechRuns = new Set<string>();
const heard = new Set<string>();
export type NarrationKind = "commentary" | "start" | "done" | "error" | "auth_required";
export type VoiceTone = "自然" | "疑问" | "惊喜" | "轻松" | "认真" | "不悦" | "低落" | "兴奋";
interface NarrationItem { runId: string; conversationId: string; sourceSeq: number; kind: NarrationKind; createdAtMs: number; owner: NarrationOwner }
/** agent：主对话窗口；companion：伙伴窗口。两者各有自己的当前会话，不能互相代判。 */
type NarrationOwner = "agent" | "companion";
const COMMENTARY_INTERVAL_MS = 8_000;
const COMMENTARY_MAX_AGE_MS = 10_000;
const lastCommentaryAt = new Map<string, number>();
let activeNarration: NarrationItem | undefined;
let pendingNarration: NarrationItem | undefined;
let narrationTimer: ReturnType<typeof setTimeout> | undefined;

function releaseAudio() {
  if (audio) { audio.onended = null; audio.onerror = null; audio.pause(); audio.removeAttribute("src"); audio.load(); audio = undefined; }
  if (audioUrl) { URL.revokeObjectURL(audioUrl); audioUrl = undefined; }
}

function clearNarrationQueue() {
  pendingNarration = undefined;
  activeNarration = undefined;
  if (narrationTimer) clearTimeout(narrationTimer);
  narrationTimer = undefined;
}

/**
 * 用户开口时让出频道：只停播报，不结束会话。
 *
 * 和 stopVoice 的区别是它不清理 conversationId，也不释放会话归属——
 * 语音会话还在继续，只是「你先别说，听我说」。说话打断如果走 stopVoice，
 * 会把整条会话一起关掉，用户说完话就再也没人听了。
 */
export function interruptVoicePlayback() {
  explicitSpeech?.cancel();
  if (!audio && !activeNarration && !pendingNarration) return;
  clearNarrationQueue();
  releaseAudio();
  epoch++;
  useVoiceStore.setState({ phase: "idle", speechText: "", error: "" });
}

export function stopVoice(conversationId?: string) {
  if (conversationId && useVoiceStore.getState().conversationId !== conversationId) return;
  explicitSpeech?.cancel();
  epoch++;
  clearNarrationQueue();
  capture?.cancel(); capture = undefined;
  if (job) {
    const pending = job; job = undefined;
    pending.controller.abort();
    cancellation = voiceFetch(pending.connection, "/cancel", requestIdentity(pending.connection, pending.id)).catch(() => undefined);
  }
  releaseAudio();
  useVoiceStore.setState({ phase: "idle", conversationId: null, speechText: "", error: "" });
}
/** Close the output race before the cancelled run disappears from the stream store. */
export function stopRunSpeech(runId: string) {
  cancelledSpeechRuns.add(runId);
  if (cancelledSpeechRuns.size > 256) cancelledSpeechRuns.delete(cancelledSpeechRuns.values().next().value!);
  if (explicitSpeech?.runId === runId) stopVoice();
}
/** Foreground conversation owns the output; task narration must not interleave. */
export function setRealtimeVoiceActive(active: boolean) {
  if (active) stopVoice();
  useVoiceStore.setState({ realtimeActive: active });
}
export function setVoiceMuted(muted: boolean) {
  if (muted && (pendingNarration || activeNarration || ["generating", "playing", "ready"].includes(useVoiceStore.getState().phase))) stopVoice();
  useVoiceStore.setState({ muted });
}
export async function initializeVoice() {
  if (initialization) return initialization;
  initialization = (async () => {
    const connection = await voiceConnection();
    if (disposed) return;
    currentWindow = connection.window_id;
    unlisteners.push(await listen<string>("voice-owner-changed", ({ payload }) => { if (payload !== currentWindow) stopVoice(); }));
    unlisteners.push(await listen("voice-config-changed", () => stopVoice()));
    unlisteners.push(await listen<string>("voice-window-hidden", ({ payload }) => { if (payload === currentWindow) stopVoice(); }));
  })().catch(() => { initialization = undefined; });
  return initialization;
}
export async function beginCapture(conversationId: string, onText: (text: string) => void) {
  stopVoice();
  const version = epoch;
  useVoiceStore.setState({ phase: "connecting", conversationId, error: "" });
  try {
    await initializeVoice();
    const connection = await voiceConnection();
    if (version !== epoch) return;
    const status = await (await voiceFetch(connection, "/status")).json();
    if (version !== epoch) return;
    if (!connection.allowed || !status.enabled || !status.key_loaded || voiceConfigPending(connection.config, status)) throw new Error("请先在语音设置中启用并应用豆包配置");
    await claimVoice();
    if (version !== epoch) return;
    const instance = new VoiceCapture(
      (text) => { if (version === epoch) { stopVoice(); onText(text); } },
      (error) => { if (version === epoch) { stopVoice(); useVoiceStore.setState({ error, conversationId }); } },
      () => { if (version === epoch) useVoiceStore.setState({ phase: "recording" }); },
      () => { if (version === epoch) useVoiceStore.setState({ phase: "transcribing" }); }, conversationId,
    );
    capture = instance;
    await instance.start(connection);
  } catch (error) {
    if (version === epoch) { stopVoice(); useVoiceStore.setState({ error: safeError(error), conversationId }); }
  }
}
export function finishCapture() { void capture?.finish(); }
function safeError(error: unknown) { return error instanceof Error ? error.message : "语音失败，请检查设置与网络"; }

async function play(blob: Blob, version: number, speechText: string, finished?: (error?: string) => void) {
  if (version !== epoch) return;
  audioUrl = URL.createObjectURL(blob);
  audio = new Audio(audioUrl);
  audio.onended = () => { finishAudio(version); finished?.(); };
  audio.onerror = () => { finishAudio(version, "音频播放失败，请重新试听"); finished?.("音频播放失败"); };
  useVoiceStore.setState({ phase: "playing", speechText });
  try { await audio.play(); }
  catch { if (version === epoch) {
    useVoiceStore.setState({ phase: "ready", error: "浏览器需要点击才能播放语音" });
    finished?.("浏览器阻止了自动播放，请先由用户启用播放");
  } }
}

export interface SpeechPlaybackResult {
  status: "completed" | "interrupted" | "failed" | "needs_user" | "expired";
  playback_completed: boolean;
  message: string;
}

/** 日程提醒播报：不要求前台对话，也不要求窗口可见——提醒恰恰发生在用户不看窗口时。 */
export async function announceText(text: string, tone = "自然"): Promise<SpeechPlaybackResult> {
  const result = (status: SpeechPlaybackResult["status"], message: string): SpeechPlaybackResult =>
    ({ status, playback_completed: status === "completed", message });
  if (!text.trim() || [...text].length > 200) return result("failed", "播报文字无效");
  if (useVoiceStore.getState().muted) return result("needs_user", "语音已静音，未播报");
  if (useVoiceStore.getState().realtimeActive) return result("needs_user", "实时语音正在占用播放器，未播报");
  if (explicitSpeech) return result("needs_user", "另一段语音正在播放，未播报");
  try {
    await initializeVoice();
    const connection = await voiceConnection();
    const status = await (await voiceFetch(connection, "/status")).json();
    if (!connection.allowed || !status.enabled || voiceConfigPending(connection.config, status)
        || status.busy || status.capturing) {
      return result("needs_user", "语音输出未启用或正忙");
    }
    await claimVoice();
    const version = epoch;
    const id = crypto.randomUUID();
    const controller = new AbortController();
    job = { connection, id, controller };
    let blob: Blob;
    try {
      const response = await voiceFetch(connection, "/tts",
        { ...requestIdentity(connection, id), text, tone }, controller.signal);
      blob = await response.blob();
    } finally {
      job = undefined;
    }
    if (version !== epoch) return result("interrupted", "播报被打断");
    return await new Promise<SpeechPlaybackResult>((resolve) => {
      // play() 在 epoch 变化时直接返回且不回调，必须有超时兜底，否则这里会永远挂起。
      const timer = setTimeout(() => resolve(result("expired", "等待播放结束超时")), 60_000);
      void play(blob, version, text, (error) => {
        clearTimeout(timer);
        resolve(error ? result("failed", error) : result("completed", "播报完成"));
      });
    });
  } catch (error) {
    return result("failed", safeError(error));
  }
}

/** Explicit main-agent output. Resolve only on playback, interruption or failure. */
export async function speakAgentText(action: AppAction, signal?: AbortSignal): Promise<SpeechPlaybackResult> {
  const runId = action.runId, conversationId = action.sessionId;
  const text = action.args.text, tone = action.args.tone;
  const result = (status: SpeechPlaybackResult["status"], message: string): SpeechPlaybackResult =>
    ({ status, playback_completed: status === "completed", message });
  if (typeof text !== "string" || !text.trim() || [...text].length > 2000
      || !["自然", "疑问", "惊喜", "轻松", "认真"].includes(String(tone))) {
    return result("failed", "讲解文字或语气无效");
  }
  const previous = explicitSpeechResults.get(action.id);
  if (previous) return previous;
  if (explicitSpeech?.actionId === action.id) return explicitSpeech.done;
  const live = () => Boolean(runId && !cancelledSpeechRuns.has(runId) && conversationId && useAgentStore.getState().selectedConversationId === conversationId
    && useAgentStore.getState().runsById[runId]?.conversationId === conversationId
    && useAgentStore.getState().runsById[runId]?.status === "running");
  if (!live()) return result("needs_user", "原主Agent运行或当前会话已变化，未播放");
  if (signal?.aborted) return result("interrupted", "讲解已被打断，未播放");
  if (explicitSpeech) return result("needs_user", "另一段讲解正在播放，未播放");
  if (useVoiceStore.getState().muted) return result("needs_user", "语音已静音，未播放");
  if (useVoiceStore.getState().realtimeActive) return result("needs_user", "实时语音正在占用播放器，未播放");
  const remaining = Date.parse(action.expiresAt) - Date.now();
  if (!Number.isFinite(remaining) || remaining <= 0) return result("expired", "讲解请求已过期");

  stopVoice();
  const version = epoch;
  let settled = false;
  let complete!: (value: SpeechPlaybackResult) => void;
  const completion = new Promise<SpeechPlaybackResult>((resolve) => { complete = resolve; });
  const finish = (status: SpeechPlaybackResult["status"], message: string) => {
    if (settled) return;
    settled = true;
    const receipt = result(status, message);
    explicitSpeechResults.set(action.id, receipt);
    if (explicitSpeechResults.size > 256) explicitSpeechResults.delete(explicitSpeechResults.keys().next().value!);
    complete(receipt);
  };
  const owner = { actionId: action.id, runId: runId!, done: completion, cancel: () => finish("interrupted", "讲解被打断，尚未确认完整播完") };
  explicitSpeech = owner;
  explicitSpeechRuns.add(runId!);
  if (explicitSpeechRuns.size > 128) explicitSpeechRuns.delete(explicitSpeechRuns.values().next().value!);
  const check = () => {
    if (!live()) stopVoice();
  };
  const unsubscribe = useAgentStore.subscribe(check);
  const abort = () => stopVoice();
  signal?.addEventListener("abort", abort, { once: true });
  const timer = setTimeout(() => { finish("expired", "等待播放结束超时，未确认播完"); stopVoice(); }, remaining);
  useVoiceStore.setState({ phase: "generating", conversationId: conversationId!, speechText: text, error: "" });
  const valid = () => !settled && version === epoch && live();
  void (async () => {
    await initializeVoice();
    await cancellation;
    const connection = await voiceConnection();
    if (!valid()) return;
    if (connection.window_visible === false
        || (typeof document !== "undefined" && document.hidden && connection.window_visible !== true)) {
      finish("needs_user", "播放器窗口已隐藏或不可用，未播放");
      return;
    }
    const status = await (await voiceFetch(connection, "/status")).json();
    if (!valid()) return;
    if (connection.window_id !== "main" || !connection.allowed || !status.enabled
        || voiceConfigPending(connection.config, status) || status.busy || status.capturing) {
      finish("needs_user", "请启用并应用语音输出，或先结束正在进行的语音会话");
      return;
    }
    await claimVoice();
    if (!valid()) return;
    // 句级预取：首句合成完就开播，后一句并行合成，句与句之间不再等一次往返。
    // 一次 action 装整段文本，所以长文朗读只在开头付一次首包延迟。
    const fetchSentence = async (sentence: string, speechTone: string, speechSignal: AbortSignal) => {
      const id = crypto.randomUUID(), controller = new AbortController();
      job = { connection, id, controller };
      speechSignal.addEventListener("abort", () => controller.abort(), { once: true });
      const response = await voiceFetch(connection, "/tts",
        { ...requestIdentity(connection, id), text: sentence, tone: speechTone }, controller.signal);
      const buffer = await response.arrayBuffer();
      if (job?.controller === controller) job = undefined;
      return buffer;
    };
    const playSentence = (buffer: ArrayBuffer, speechSignal: AbortSignal) => new Promise<void>((resolve) => {
      if (!valid() || speechSignal.aborted) { resolve(); return; }
      releaseAudio();
      audioUrl = URL.createObjectURL(new Blob([buffer], { type: "audio/mpeg" }));
      const element = new Audio(audioUrl);
      audio = element;
      useVoiceStore.setState({ phase: "playing", conversationId: conversationId!, speechText: text, error: "" });
      let done = false;
      const settle = () => {
        if (done) return;
        done = true;
        element.onended = null;
        element.onerror = null;
        resolve();
      };
      element.onended = settle;
      element.onerror = settle;
      speechSignal.addEventListener("abort", () => { element.pause(); settle(); }, { once: true });
      void element.play().catch(() => settle());
    });
    let speechError = "";
    const speech = speak(text, String(tone), { fetchAudio: fetchSentence, play: playSentence },
      (error) => { speechError = safeError(error); });
    // 会话失效或被外部打断时立刻收口，丢弃尚未播放的句子。
    const guard = setInterval(() => { if (!valid() || signal?.aborted) speech.stop(); }, 200);
    try {
      await speech.done;
    } finally {
      clearInterval(guard);
      job = undefined;
    }
    if (!valid()) return;
    if (speech.interrupted()) { finish("interrupted", "讲解被打断，尚未确认完整播完"); return; }
    finish(speechError ? "failed" : "completed", speechError || "播放器已确认整段播放结束");
  })().catch((error) => finish("failed", safeError(error)));
  try {
    return await completion;
  } finally {
    clearTimeout(timer);
    unsubscribe();
    signal?.removeEventListener("abort", abort);
    if (explicitSpeech === owner) explicitSpeech = undefined;
    if (version === epoch) stopVoice();
  }
}
function finishAudio(version: number, error = "", speechText = "") {
  if (version !== epoch) return;
  releaseAudio();
  epoch++;
  activeNarration = undefined;
  const conversationId = pendingNarration?.conversationId ?? (error ? useVoiceStore.getState().conversationId : null);
  useVoiceStore.setState({ phase: "idle", conversationId, error, speechText });
  void pumpNarration();
}
export function resumeVoice() {
  if (!audio) return;
  if (activeNarration && expired(activeNarration)) { finishAudio(epoch); return; }
  const version = epoch;
  useVoiceStore.setState({ phase: "playing", error: "" });
  void audio.play().catch(() => { if (version === epoch) useVoiceStore.setState({ phase: "ready", error: "无法播放语音，请检查系统音频设置" }); });
}
/**
 * 试听当前音色。text 由设置页按音色语种挑（lib/voice/preview.ts）：音色读不了中文时
 * 用中文台词试听会被后端换成备用音色，听到的就不是用户选的这个声音。
 */
export async function testVoiceOutput(tone: VoiceTone = "自然",
                                       text = "原来是这样，我再核对一下。详细结果会放在文字里。") {
  stopVoice();
  const version = epoch;
  useVoiceStore.setState({ phase: "generating", conversationId: "voice-settings-test" });
  try {
    await initializeVoice();
    const connection = await voiceConnection();
    if (version !== epoch) return;
    await claimVoice();
    if (version !== epoch) return;
    const id = crypto.randomUUID(), controller = new AbortController();
    job = { connection, id, controller };
    const response = await voiceFetch(connection, "/tts", { ...requestIdentity(connection, id), text, tone, preview: true }, controller.signal);
    const blob = await response.blob();
    if (version !== epoch) return;
    job = undefined;
    await play(blob, version, text);
  } catch (error) { if (version === epoch) { stopVoice(); useVoiceStore.setState({ error: safeError(error) }); } }
}

function canNarrate(conversationId: string, owner: NarrationOwner = "agent") {
  const owned = owner === "companion" || useAgentStore.getState().selectedConversationId === conversationId;
  return !explicitSpeech && owned && !useVoiceStore.getState().muted && !useVoiceStore.getState().realtimeActive
    && (typeof document === "undefined" || !document.hidden);
}
function expired(item: NarrationItem) {
  return item.kind === "commentary" && (Date.now() - item.createdAtMs > COMMENTARY_MAX_AGE_MS || item.createdAtMs > Date.now() + 1_000);
}

/** 主对话的 fresh /chat 消费者与伙伴窗口的运行轨迹都会调用它。Keep at most one active and one latest pending item. */
export async function narrateRun(runId: string, conversationId: string, sourceSeq: number,
  kind: NarrationKind, createdAtMs = Date.now(), owner: NarrationOwner = "agent") {
  if (explicitSpeechRuns.has(runId) || !canNarrate(conversationId, owner) || !["idle", "generating", "playing", "ready"].includes(useVoiceStore.getState().phase)) return;
  const item = { runId, conversationId, sourceSeq, kind, createdAtMs, owner };
  if (expired(item)) return;
  // Settings playback has its own owner; background narration must not interrupt it.
  if (!activeNarration && ["generating", "playing", "ready"].includes(useVoiceStore.getState().phase)) return;
  if (kind === "commentary" && activeNarration && activeNarration.kind !== "commentary") return;
  const key = `${runId}:${sourceSeq}:${kind}`;
  if (heard.has(key)) return;
  heard.add(key);
  if (heard.size > 512) heard.delete(heard.values().next().value!);
  // Terminal/attention events supersede stale progress, including pending synthesis.
  if (kind !== "commentary") stopVoice();
  pendingNarration = item;
  if (!activeNarration) useVoiceStore.setState({ conversationId });
  await pumpNarration();
}

async function pumpNarration() {
  if (activeNarration || !pendingNarration || narrationTimer) return;
  const item = pendingNarration;
  if (!canNarrate(item.conversationId, item.owner) || expired(item)) {
    pendingNarration = undefined;
    if (useVoiceStore.getState().phase === "idle") useVoiceStore.setState({ conversationId: null });
    return;
  }
  const wait = item.kind === "commentary" ? Math.max(0, (lastCommentaryAt.get(item.runId) ?? 0) + COMMENTARY_INTERVAL_MS - Date.now()) : 0;
  if (wait > 0) {
    narrationTimer = setTimeout(() => { narrationTimer = undefined; void pumpNarration(); }, wait);
    return;
  }
  pendingNarration = undefined;
  activeNarration = item;
  const version = epoch;
  const { runId, conversationId, sourceSeq, kind, owner } = item;
  const valid = () => version === epoch && canNarrate(conversationId, owner) && !expired(item);
  useVoiceStore.setState({ phase: "generating", conversationId, speechText: "", error: "" });
  try {
    await initializeVoice();
    await cancellation;
    const connection = await voiceConnection();
    if (!valid()) { finishAudio(version); return; }
    const status = await (await voiceFetch(connection, "/status")).json();
    if (!valid() || !connection.allowed || !status.enabled || !status.narration_enabled || voiceConfigPending(connection.config, status)) { finishAudio(version); return; }
    // Background runs in the other window must not take over a user's active capture.
    if (status.busy || status.capturing) { finishAudio(version); return; }
    await claimVoice();
    if (!valid()) { finishAudio(version); return; }
    if (kind === "commentary") {
      lastCommentaryAt.set(runId, Date.now());
      if (lastCommentaryAt.size > 128) lastCommentaryAt.delete(lastCommentaryAt.keys().next().value!);
    }
    const id = crypto.randomUUID(), controller = new AbortController();
    job = { connection, id, controller };
    useVoiceStore.setState({ phase: "generating", conversationId });
    const response = await voiceFetch(connection, "/narration", { ...requestIdentity(connection, id),
      run_id: runId, conversation_id: conversationId, source_seq: sourceSeq, kind }, controller.signal);
    if (version !== epoch) return;
    if (response.status === 204) { job = undefined; finishAudio(version); return; }
    const result = await response.json();
    if (version !== epoch) return;
    job = undefined;
    if (!valid()) { finishAudio(version); return; }
    if (kind === "commentary") {
      useAgentStore.getState().setMessages(conversationId, (messages) => messages.map((message) =>
        message.runId !== runId ? message : { ...message, blocks: message.blocks?.map((block) =>
          block.type === "commentary" && block.sourceSeq === sourceSeq
            ? { ...block, spokenText: result.speech_text, tone: result.tone } : block) }));
    }
    const bytes = Uint8Array.from(atob(result.audio.data_base64), (char) => char.charCodeAt(0));
    await play(new Blob([bytes], { type: "audio/wav" }), version, result.speech_text);
  } catch (error) { if (version === epoch) {
    job = undefined;
    finishAudio(version, safeError(error), error instanceof VoiceServiceError ? error.speechText ?? "" : "");
  } }
}
const onPageHide = () => stopVoice();
const onVisibility = () => {
  if (!document.hidden) return;
  if (!explicitSpeech) { stopVoice(); return; }
  // A different application's full-screen space can hide the document without
  // the user hiding our host window. Check the host before stopping playback.
  const actionId = explicitSpeech.actionId;
  void voiceConnection().then((connection) => {
    if (explicitSpeech?.actionId === actionId && connection.window_visible !== true) stopVoice();
  }).catch(() => { if (explicitSpeech?.actionId === actionId) stopVoice(); });
};
if (typeof window !== "undefined") window.addEventListener("pagehide", onPageHide);
if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);
if (import.meta.hot) import.meta.hot.dispose(() => {
  disposed = true; stopVoice(); unlisteners.forEach((unlisten) => unlisten()); unlisteners = [];
  if (typeof window !== "undefined") window.removeEventListener("pagehide", onPageHide);
  if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
});
