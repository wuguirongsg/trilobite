import { beforeEach, describe, expect, it, vi } from "vitest";
import { useAgentStore } from "../../stores/agentStore";

const mocks = vi.hoisted(() => ({
  connection: vi.fn(), fetch: vi.fn(), claim: vi.fn(), callbacks: new Map<string, (event: { payload: string }) => void>(),
  instances: [] as { cancel: ReturnType<typeof vi.fn>; start: ReturnType<typeof vi.fn> }[],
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
import { beginCapture, initializeVoice, narrateRun, setVoiceMuted, stopVoice, useVoiceStore } from "./controller";
const config = { enabled: true, narration_enabled: true };
const status = { enabled: true, narration_enabled: true, key_loaded: true, busy: false };
async function settle() { for (let i = 0; i < 20; i++) await Promise.resolve(); }
beforeEach(() => {
  stopVoice(); vi.clearAllMocks(); mocks.instances.length = 0;
  useVoiceStore.setState({ muted: false });
  useAgentStore.setState({ selectedConversationId: "c1" });
  mocks.connection.mockResolvedValue({ token: "token", window_id: "main", allowed: true, port: 1234, config });
  mocks.fetch.mockImplementation(async (_connection, path) => path === "/status" ? { json: async () => status } : { status: 204 });
});
describe("voice lifecycle", () => {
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
});
