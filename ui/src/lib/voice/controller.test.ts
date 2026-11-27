// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAgentStore } from "../../stores/agentStore";

const mocks = vi.hoisted(() => ({
  connection: vi.fn(), fetch: vi.fn(), claim: vi.fn(), callbacks: new Map<string, (event: { payload: string }) => void>(),
  instances: [] as { cancel: ReturnType<typeof vi.fn>; start: ReturnType<typeof vi.fn> }[],
  audios: [] as { pause: ReturnType<typeof vi.fn>; onended: (() => void) | null }[],
}));
vi.mock("./client", () => ({
  voiceConnection: mocks.connection, voiceFetch: mocks.fetch, claimVoice: mocks.claim,
  requestIdentity: (_conn: unknown, id: string) => ({ request_id: id, window_id: "main" }),
  voiceConfigPending: () => false,
  VoiceServiceError: class extends Error {},
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn(async (name, callback) => { mocks.callbacks.set(name, callback); return () => undefined; }) }));
vi.mock("./capture", () => ({ VoiceCapture: class {
  cancel = vi.fn(); start = vi.fn(async () => this.recording()); finish = vi.fn();
  constructor(_text: unknown, _error: unknown, private recording: () => void) { mocks.instances.push(this); }
} }));
import { beginCapture, initializeVoice, narrateRun, setVoiceMuted, setRealtimeVoiceActive, speakAgentText, stopRunSpeech, stopVoice, testVoiceOutput, useVoiceStore } from "./controller";
import type { AppAction } from "../appControl";
const config = { enabled: true, narration_enabled: true };
const status = { enabled: true, narration_enabled: true, key_loaded: true, busy: false };
async function settle() { for (let i = 0; i < 20; i++) await Promise.resolve(); }
class FakeAudio {
  onended: (() => void) | null = null;
  onerror: (() => void) | null = null;
  play = vi.fn(async () => undefined);
  pause = vi.fn(); removeAttribute = vi.fn(); load = vi.fn();
  constructor() { mocks.audios.push(this); }
}
function enableAudioResponses() {
  mocks.fetch.mockImplementation(async (_connection, path) => path === "/status" ? { json: async () => status }
    : { status: 200, json: async () => ({ speech_text: "哦，我再核对一下配置。", tone: "疑问", audio: { data_base64: "AA==" } }) });
}
function narrationSeqs() { return mocks.fetch.mock.calls.filter((call) => call[1] === "/narration").map((call) => call[2].source_seq); }
beforeEach(() => {
  stopVoice(); vi.clearAllMocks(); mocks.instances.length = 0;
  mocks.audios.length = 0;
  vi.stubGlobal("Audio", FakeAudio);
  Object.defineProperty(URL, "createObjectURL", { configurable: true, value: vi.fn(() => "blob:voice-test") });
  Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: vi.fn() });
  useVoiceStore.setState({ muted: false, realtimeActive: false });
  useAgentStore.setState({ selectedConversationId: "c1" });
  useAgentStore.setState({ runsById: {}, activeRunByConversation: {} });
  useAgentStore.getState().setMessages("c1", []);
  mocks.connection.mockResolvedValue({ token: "token", window_id: "main", allowed: true, window_visible: true, port: 1234, config });
  mocks.fetch.mockImplementation(async (_connection, path) => path === "/status" ? { json: async () => status } : { status: 204 });
});
afterEach(() => { stopVoice(); vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

function speechAction(runId: string): AppAction {
  useAgentStore.getState().startRun({ runId, conversationId: "c1", targetMessageId: "m", status: "running" });
  return { schemaVersion: 1, id: `action-${runId}`, actionType: "voice.speak_text",
    args: { text: "这里是工作区，用来查看和编辑文件。", tone: "自然" },
    origin: "user_delegated", visibility: "foreground", reason: "用户要求界面演示", runId, sessionId: "c1",
    idempotencyKey: runId, createdAt: new Date().toISOString(), expiresAt: new Date(Date.now() + 120000).toISOString() };
}
function explicitAudioResponses() {
  mocks.fetch.mockImplementation(async (_connection, path) => path === "/status" ? { json: async () => status }
    : path === "/tts" ? { arrayBuffer: async () => new Uint8Array([1, 2, 3]).buffer } : {});
}
describe("explicit main-agent speech", () => {
  it("continues explicit speech when another application covers the visible host", async () => {
    explicitAudioResponses();
    vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    const pending = speakAgentText(speechAction("speech-covered"));
    await settle();
    expect(mocks.audios).toHaveLength(1);
    document.dispatchEvent(new Event("visibilitychange"));
    await settle();
    expect(mocks.audios[0].pause).not.toHaveBeenCalled();
    mocks.audios[0].onended?.();
    expect((await pending).playback_completed).toBe(true);
  });
  it("refuses explicit speech if the host window is actually hidden", async () => {
    explicitAudioResponses();
    vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    mocks.connection.mockResolvedValue({ token: "token", window_id: "main", allowed: true, window_visible: false, port: 1234, config });
    const result = await speakAgentText(speechAction("speech-hidden"));
    expect(result.status).toBe("needs_user");
    expect(mocks.audios).toHaveLength(0);
  });
  it("stops active explicit speech if the host window is hidden", async () => {
    explicitAudioResponses();
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(false);
    const pending = speakAgentText(speechAction("speech-hide-during-playback"));
    await settle();
    expect(mocks.audios).toHaveLength(1);
    mocks.connection.mockResolvedValue({ token: "token", window_id: "main", allowed: true, window_visible: false, port: 1234, config });
    hidden.mockReturnValue(true);
    document.dispatchEvent(new Event("visibilitychange"));
    expect((await pending).status).toBe("interrupted");
    expect(mocks.audios[0].pause).toHaveBeenCalled();
  });
  it("waits for ended, then permits the next page; synthesis alone never completes", async () => {
    explicitAudioResponses();
    const action = speechAction("speech-ended");
    const pending = speakAgentText(action);
    const duplicate = speakAgentText(action);
    let settled = false;
    void pending.then(() => { settled = true; });
    await settle();
    expect(mocks.audios).toHaveLength(1);
    expect(settled).toBe(false);
    expect(useVoiceStore.getState().phase).toBe("playing");
    await narrateRun(action.runId!, "c1", 4, "done");
    expect(mocks.fetch.mock.calls.filter((c) => c[1] === "/narration")).toHaveLength(0);
    mocks.audios[0].onended?.();
    expect((await pending).playback_completed).toBe(true);
    expect((await duplicate).playback_completed).toBe(true);
    expect((await speakAgentText(action)).playback_completed).toBe(true);
    expect(mocks.audios).toHaveLength(1);
    await narrateRun(action.runId!, "c1", 5, "done");
    expect(mocks.fetch.mock.calls.filter((c) => c[1] === "/narration")).toHaveLength(0);
  });
  it.each(["stop", "mute", "run", "conversation", "context"])("returns interrupted on %s and stops the audio", async (cause) => {
    explicitAudioResponses();
    const action = speechAction(`speech-interrupt-${cause}`);
    const controller = new AbortController();
    const pending = speakAgentText(action, controller.signal);
    await settle();
    expect(mocks.audios).toHaveLength(1);
    if (cause === "stop") stopVoice();
    if (cause === "mute") setVoiceMuted(true);
    if (cause === "run") useAgentStore.getState().finishRun(action.runId!);
    if (cause === "conversation") useAgentStore.getState().selectConversation("other");
    if (cause === "context") controller.abort();
    expect((await pending).status).toBe("interrupted");
    expect(mocks.audios[0].pause).toHaveBeenCalled();
  });
  it("never plays a TTS result that arrives after interruption", async () => {
    let deliver!: (value: unknown) => void;
    mocks.fetch.mockImplementation(async (_c, path) => path === "/status" ? { json: async () => status }
      : path === "/tts" ? new Promise((resolve) => { deliver = resolve; }) : {});
    const pending = speakAgentText(speechAction("speech-late"));
    await settle();
    stopVoice();
    expect((await pending).playback_completed).toBe(false);
    deliver({ blob: async () => new Blob(["late wav"]) });
    await settle();
    expect(mocks.audios).toHaveLength(0);
  });
  it("does not take over an active capture and does not auto-enable output", async () => {
    mocks.fetch.mockResolvedValue({ json: async () => ({ ...status, capturing: true }) });
    const result = await speakAgentText(speechAction("speech-capture"));
    expect(result.status).toBe("needs_user");
    expect(mocks.claim).not.toHaveBeenCalled();
    expect(mocks.audios).toHaveLength(0);
  });
  it("rejects a delayed speech event as soon as the run is cancelled", async () => {
    explicitAudioResponses();
    const action = speechAction("speech-cancel-race");
    stopRunSpeech(action.runId!);
    expect(useAgentStore.getState().runsById[action.runId!].status).toBe("running");
    expect((await speakAgentText(action)).playback_completed).toBe(false);
    expect(mocks.fetch).not.toHaveBeenCalled();
  });
  it("reports expiry without a completed playback receipt", async () => {
    vi.useFakeTimers();
    explicitAudioResponses();
    const action = speechAction("speech-expire");
    action.expiresAt = new Date(Date.now() + 1000).toISOString();
    const pending = speakAgentText(action);
    await settle();
    await vi.advanceTimersByTimeAsync(1001);
    expect((await pending).status).toBe("expired");
    expect(mocks.audios[0].pause).toHaveBeenCalled();
  });
});

describe("voice lifecycle", () => {
  it("does not let task narration interrupt a foreground dialogue", async () => {
    setRealtimeVoiceActive(true);
    await narrateRun("background-run", "c1", 4, "done");
    expect(mocks.fetch).not.toHaveBeenCalled();
    expect(mocks.claim).not.toHaveBeenCalled();
    setRealtimeVoiceActive(false);
  });
  it("updates only the matching run and source caption with the exact playback script", async () => {
    enableAudioResponses();
    useAgentStore.getState().setMessages("c1", [
      { role: "assistant", content: "", runId: "script", blocks: [
        { type: "commentary", text: "读取配置 ID", sourceSeq: 2, expressionPending: true },
        { type: "commentary", text: "另一个进展", sourceSeq: 3, expressionPending: true },
      ] },
      { role: "assistant", content: "", runId: "other", blocks: [
        { type: "commentary", text: "其他任务", sourceSeq: 2, expressionPending: true },
      ] },
    ]);
    await narrateRun("script", "c1", 2, "commentary", Date.now());
    const messages = useAgentStore.getState().conversationsById.c1.messages;
    expect(messages[0].blocks![0]).toEqual({ type: "commentary", text: "读取配置 ID", sourceSeq: 2,
      expressionPending: true, spokenText: "哦，我再核对一下配置。", tone: "疑问" });
    expect(messages[0].blocks![1]).not.toHaveProperty("spokenText");
    expect(messages[1].blocks![0]).not.toHaveProperty("spokenText");
    expect(useVoiceStore.getState().speechText).toBe("哦，我再核对一下配置。");
    expect(mocks.audios).toHaveLength(1);
  });
  it("auditions the same text in different tones and stops the previous sample", async () => {
    mocks.fetch.mockImplementation(async (_connection, path) => path === "/status" ? { json: async () => status }
      : { blob: async () => new Blob(["wav"]) });
    await testVoiceOutput();
    await testVoiceOutput("惊喜");
    const requests = mocks.fetch.mock.calls.filter((call) => call[1] === "/tts").map((call) => call[2]);
    expect(requests).toHaveLength(2);
    expect(requests[0].text).toBe(requests[1].text);
    expect(requests.map((request) => request.tone)).toEqual(["自然", "惊喜"]);
    expect(requests[0].request_id).not.toBe(requests[1].request_id);
    expect(requests.every((request) => request.window_id === "main" && !("token" in request))).toBe(true);
    expect(mocks.audios).toHaveLength(2);
    expect(mocks.audios[0].pause).toHaveBeenCalled();
  });
  it("does not play an audition that finishes after the user stops it", async () => {
    let deliver!: (response: unknown) => void;
    mocks.fetch.mockImplementation(async (_connection, path) => path === "/status" ? { json: async () => status }
      : path === "/tts" ? new Promise((resolve) => { deliver = resolve; }) : {});
    const pending = testVoiceOutput("疑问");
    await settle(); stopVoice();
    deliver({ blob: async () => new Blob(["wav"]) });
    await pending;
    expect(mocks.audios).toHaveLength(0);
    expect(useVoiceStore.getState().phase).toBe("idle");
  });
  it("keeps muted runs and an active recording silent", async () => {
    setVoiceMuted(true); await narrateRun("muted", "c1", 2, "done");
    expect(mocks.connection).not.toHaveBeenCalled();
    setVoiceMuted(false); useVoiceStore.setState({ phase: "recording", conversationId: "c1" });
    await narrateRun("recording", "c1", 2, "done");
    expect(mocks.connection).not.toHaveBeenCalled();
  });
  it("deduplicates run event narration", async () => {
    await narrateRun("dedupe", "c1", 2, "done");
    await narrateRun("dedupe", "c1", 2, "done");
    expect(mocks.fetch.mock.calls.filter((call) => call[1] === "/narration")).toHaveLength(1);
  });
  it("discarding a conversation cancels pending audio and ignores a late response", async () => {
    let deliver!: (response: unknown) => void;
    mocks.fetch.mockImplementation(async (_connection, path) => path === "/status" ? { json: async () => status }
      : path === "/narration" ? new Promise((resolve) => { deliver = resolve; }) : {});
    const pending = narrateRun("late", "c1", 2, "done");
    await settle(); expect(useVoiceStore.getState().phase).toBe("generating");
    stopVoice("c1");
    deliver({ status: 200, json: async () => { throw new Error("late response must not be decoded"); } });
    await pending;
    expect(useVoiceStore.getState().phase).toBe("idle");
    expect(mocks.fetch.mock.calls.some((call) => call[1] === "/cancel")).toBe(true);
  });
  it("another window's voice claim releases this window's capture", async () => {
    await initializeVoice(); await beginCapture("c1", vi.fn());
    expect(useVoiceStore.getState().phase).toBe("recording");
    mocks.callbacks.get("voice-owner-changed")!({ payload: "companion-control" });
    expect(mocks.instances[0].cancel).toHaveBeenCalled();
    expect(useVoiceStore.getState().phase).toBe("idle");
  });
  it("cancellation during setup never opens the microphone", async () => {
    let deliver!: (value: unknown) => void;
    mocks.fetch.mockImplementation(async () => ({ json: () => new Promise((resolve) => { deliver = resolve; }) }));
    const pending = beginCapture("c1", vi.fn()); await settle(); stopVoice("c1"); deliver(status); await pending;
    expect(mocks.instances).toHaveLength(0);
  });

  it("finishes the current sentence and keeps only the latest pending commentary with rate limiting", async () => {
    vi.useFakeTimers(); vi.setSystemTime(new Date("2026-09-29T02:00:00Z")); enableAudioResponses();
    const now = Date.now();
    await narrateRun("queue", "c1", 1, "commentary", now);
    await narrateRun("queue", "c1", 2, "commentary", now);
    await narrateRun("queue", "c1", 3, "commentary", now);
    expect(narrationSeqs()).toEqual([1]);
    expect(mocks.audios[0].pause).not.toHaveBeenCalled();
    mocks.audios[0].onended!();
    await vi.advanceTimersByTimeAsync(7_999);
    expect(narrationSeqs()).toEqual([1]);
    await vi.advanceTimersByTimeAsync(1);
    expect(narrationSeqs()).toEqual([1, 3]);
    expect(useVoiceStore.getState().phase).toBe("playing");
  });

  it("drops expired pending commentary after a long sentence", async () => {
    vi.useFakeTimers(); vi.setSystemTime(new Date("2026-09-29T02:00:00Z")); enableAudioResponses();
    await narrateRun("expired-queue", "c1", 1, "commentary", Date.now());
    await narrateRun("expired-queue", "c1", 2, "commentary", Date.now());
    await vi.advanceTimersByTimeAsync(11_000);
    mocks.audios[0].onended!(); await settle();
    expect(narrationSeqs()).toEqual([1]);
    expect(useVoiceStore.getState().phase).toBe("idle");
  });

  it("muting while idle clears a scheduled sentence but still permits microphone input", async () => {
    vi.useFakeTimers(); vi.setSystemTime(new Date("2026-09-29T02:00:00Z")); enableAudioResponses();
    await narrateRun("mute-queue", "c1", 1, "commentary", Date.now());
    await narrateRun("mute-queue", "c1", 2, "commentary", Date.now());
    mocks.audios[0].onended!();
    setVoiceMuted(true);
    await vi.advanceTimersByTimeAsync(9_000);
    expect(narrationSeqs()).toEqual([1]);
    await beginCapture("c1", vi.fn());
    expect(useVoiceStore.getState().phase).toBe("recording");
  });

  it("terminal narration replaces pending progress and interrupts the obsolete audio", async () => {
    enableAudioResponses();
    await narrateRun("terminal-queue", "c1", 1, "commentary", Date.now());
    await narrateRun("terminal-queue", "c1", 2, "commentary", Date.now());
    await narrateRun("terminal-queue", "c1", 3, "done");
    expect(narrationSeqs()).toEqual([1, 3]);
    expect(mocks.audios[0].pause).toHaveBeenCalled();
    mocks.audios[1].onended!(); await settle();
    expect(narrationSeqs()).toEqual([1, 3]);
  });

  it("recording clears pending narration and prevents it from resuming later", async () => {
    enableAudioResponses();
    await narrateRun("capture-queue", "c1", 1, "commentary", Date.now());
    await narrateRun("capture-queue", "c1", 2, "commentary", Date.now());
    await beginCapture("c1", vi.fn());
    expect(mocks.audios[0].pause).toHaveBeenCalled();
    expect(useVoiceStore.getState().phase).toBe("recording");
    expect(narrationSeqs()).toEqual([1]);
  });

  it("discards audio when cloud synthesis finishes after commentary has expired", async () => {
    vi.useFakeTimers(); vi.setSystemTime(new Date("2026-09-29T02:00:00Z"));
    useAgentStore.getState().setMessages("c1", [{ role: "assistant", content: "", runId: "slow-cloud", blocks: [
      { type: "commentary", text: "准备检查内容", sourceSeq: 1, expressionPending: true },
    ] }]);
    let deliver!: (response: unknown) => void;
    mocks.fetch.mockImplementation(async (_connection, path) => path === "/status" ? { json: async () => status }
      : new Promise((resolve) => { deliver = resolve; }));
    const pending = narrateRun("slow-cloud", "c1", 1, "commentary", Date.now());
    await settle(); await vi.advanceTimersByTimeAsync(11_000);
    deliver({ status: 200, json: async () => ({ speech_text: "旧进度", audio: { data_base64: "AA==" } }) });
    await pending;
    expect(mocks.audios).toHaveLength(0);
    expect(useAgentStore.getState().conversationsById.c1.messages[0].blocks![0]).not.toHaveProperty("spokenText");
    expect(useVoiceStore.getState().phase).toBe("idle");
  });

  it("another window's claim cancels playback and all queued narration", async () => {
    vi.useFakeTimers(); vi.setSystemTime(new Date("2026-09-29T02:00:00Z")); enableAudioResponses();
    await narrateRun("other-window-queue", "c1", 1, "commentary", Date.now());
    await narrateRun("other-window-queue", "c1", 2, "commentary", Date.now());
    mocks.callbacks.get("voice-owner-changed")!({ payload: "companion-control" });
    await vi.advanceTimersByTimeAsync(9_000);
    expect(mocks.audios[0].pause).toHaveBeenCalled();
    expect(narrationSeqs()).toEqual([1]);
    expect(useVoiceStore.getState().phase).toBe("idle");
  });
});
