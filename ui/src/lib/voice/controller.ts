import { create } from "zustand";
import { listen } from "@tauri-apps/api/event";
import { useAgentStore } from "../../stores/agentStore";
import { VoiceCapture } from "./capture";
import { claimVoice, requestIdentity, voiceConfigPending, voiceConnection, voiceFetch, VoiceServiceError, type VoiceConnection } from "./client";

type Phase = "idle" | "connecting" | "recording" | "transcribing" | "generating" | "playing" | "ready";
interface VoiceState { phase: Phase; conversationId: string | null; error: string; speechText: string; muted: boolean }
export const useVoiceStore = create<VoiceState>(() => ({ phase: "idle", conversationId: null, error: "", speechText: "", muted: false }));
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
const heard = new Set<string>();

export function stopVoice(conversationId?: string) {
  if (conversationId && useVoiceStore.getState().conversationId !== conversationId) return;
  epoch++;
  capture?.cancel(); capture = undefined;
  if (job) {
    const pending = job; job = undefined;
    pending.controller.abort();
    cancellation = voiceFetch(pending.connection, "/cancel", requestIdentity(pending.connection, pending.id)).catch(() => undefined);
  }
  if (audio) { audio.pause(); audio.removeAttribute("src"); audio.load(); audio = undefined; }
  if (audioUrl) { URL.revokeObjectURL(audioUrl); audioUrl = undefined; }
  useVoiceStore.setState({ phase: "idle", conversationId: null, speechText: "", error: "" });
}
export function setVoiceMuted(muted: boolean) {
  if (muted && ["generating", "playing", "ready"].includes(useVoiceStore.getState().phase)) stopVoice();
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

async function play(blob: Blob, version: number, speechText: string) {
  if (version !== epoch) return;
  audioUrl = URL.createObjectURL(blob);
  audio = new Audio(audioUrl);
  audio.onended = () => { if (version === epoch) stopVoice(); };
  audio.onerror = () => { if (version === epoch) { stopVoice(); useVoiceStore.setState({ error: "音频播放失败，请重新试听" }); } };
  useVoiceStore.setState({ phase: "playing", speechText });
  try { await audio.play(); }
  catch { if (version === epoch) useVoiceStore.setState({ phase: "ready", error: "浏览器需要点击才能播放语音" }); }
}
export function resumeVoice() {
  if (!audio) return;
  useVoiceStore.setState({ phase: "playing", error: "" });
  void audio.play().catch(() => useVoiceStore.setState({ phase: "ready", error: "无法播放语音，请检查系统音频设置" }));
}
export async function testVoiceOutput() {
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
    const text = "你好，我是小 T。我会简短说明任务进展，详细结果请看文字。";
    const response = await voiceFetch(connection, "/tts", { ...requestIdentity(connection, id), text }, controller.signal);
    const blob = await response.blob();
    if (version !== epoch) return;
    job = undefined;
    await play(blob, version, text);
  } catch (error) { if (version === epoch) { stopVoice(); useVoiceStore.setState({ error: safeError(error) }); } }
}

/** Only the fresh /chat consumer invokes this. Restored run streams have no audio effects. */
export async function narrateRun(runId: string, conversationId: string, sourceSeq: number,
  kind: "start" | "done" | "error" | "auth_required") {
  const selected = () => useAgentStore.getState().selectedConversationId === conversationId;
  if (!selected() || useVoiceStore.getState().muted || !["idle", "generating", "playing", "ready"].includes(useVoiceStore.getState().phase)) return;
  const key = `${runId}:${sourceSeq}:${kind}`;
  if (heard.has(key)) return;
  heard.add(key);
  if (heard.size > 512) heard.delete(heard.values().next().value!);
  stopVoice();
  const version = epoch;
  useVoiceStore.setState({ conversationId });
  try {
    await initializeVoice();
    await cancellation;
    const connection = await voiceConnection();
    if (version !== epoch || !selected() || useVoiceStore.getState().muted) return;
    const status = await (await voiceFetch(connection, "/status")).json();
    if (version !== epoch || !selected() || useVoiceStore.getState().muted || !status.enabled || !status.narration_enabled || voiceConfigPending(connection.config, status)) return;
    // Background runs in the other window must not take over a user's active capture.
    if (status.busy) return;
    await claimVoice();
    if (version !== epoch || !selected()) return;
    const id = crypto.randomUUID(), controller = new AbortController();
    job = { connection, id, controller };
    useVoiceStore.setState({ phase: "generating", conversationId });
    const response = await voiceFetch(connection, "/narration", { ...requestIdentity(connection, id),
      run_id: runId, conversation_id: conversationId, source_seq: sourceSeq, kind }, controller.signal);
    if (version !== epoch) return;
    job = undefined;
    if (response.status === 204) { stopVoice(); return; }
    const result = await response.json();
    if (version !== epoch || !selected()) return;
    const bytes = Uint8Array.from(atob(result.audio.data_base64), (char) => char.charCodeAt(0));
    await play(new Blob([bytes], { type: "audio/wav" }), version, result.speech_text);
  } catch (error) { if (version === epoch) { stopVoice(); useVoiceStore.setState({ error: safeError(error), conversationId,
    speechText: error instanceof VoiceServiceError ? error.speechText ?? "" : "" }); } }
}
const onPageHide = () => stopVoice();
const onVisibility = () => { if (document.hidden) stopVoice(); };
if (typeof window !== "undefined") window.addEventListener("pagehide", onPageHide);
if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);
if (import.meta.hot) import.meta.hot.dispose(() => {
  disposed = true; stopVoice(); unlisteners.forEach((unlisten) => unlisten()); unlisteners = [];
  if (typeof window !== "undefined") window.removeEventListener("pagehide", onPageHide);
  if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
});
