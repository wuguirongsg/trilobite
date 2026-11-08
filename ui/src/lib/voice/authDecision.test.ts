import { beforeEach, describe, expect, it, vi } from "vitest";
import type { VoiceConnection } from "./client";

const { fetchVoice, sendDecision, players } = vi.hoisted(() => ({
  fetchVoice: vi.fn(),
  sendDecision: vi.fn(),
  players: [] as {
    append: ReturnType<typeof vi.fn>;
    stop: ReturnType<typeof vi.fn>;
    finish: (() => void)[];
  }[],
}));

vi.mock("./client", () => ({
  voiceFetch: fetchVoice,
  voiceDecideAuth: sendDecision,
  requestIdentity: (_c: unknown, id: string) => ({ request_id: id }),
}));
vi.mock("./pcmPlayer", () => ({
  PcmPlayer: class {
    finish: (() => void)[] = [];
    append = vi.fn(async () => { this.playing(true); });
    stop = vi.fn(() => { this.finish = []; this.playing(false); });
    constructor(_context: unknown, private playing: (value: boolean) => void) { players.push(this); }
    markSentence(complete: () => void) { this.finish.push(complete); }
    async drain() { this.finish.forEach((fn) => fn()); this.finish = []; this.playing(false); }
  },
}));

import { VoiceDialogue } from "./dialogue";

const connection = { port: 123, window_id: "companion-control", token: "voice" } as VoiceConnection;
const callbacks = () => ({ onState: vi.fn(), onPlaying: vi.fn(), onText: vi.fn(), onError: vi.fn() });
const encode = (event: object) => new TextEncoder().encode(JSON.stringify(event) + "\n");

beforeEach(() => { fetchVoice.mockReset(); sendDecision.mockReset(); players.length = 0; });

describe("voice tool authorization (REQ-204)", () => {
  it("surfaces an auth request without breaking the sentence stream", async () => {
    fetchVoice.mockImplementation(async (
      _connection: unknown, path: string, body: { request_id: string; turn_revision: number },
    ) => {
      if (path !== "/dialogue") return new Response("{}");
      const identity = { request_id: body.request_id, session_id: "session", turn_revision: body.turn_revision };
      return new Response(new ReadableStream({
        start(controller) {
          for (const event of [
            { type: "sentence", text: "我需要跑一下测试。", segment: 1 },
            {
              type: "auth_required", auth_id: "vauth-1", tool: "shell_exec",
              summary: "npm test", reason: "安装依赖", expires_in_ms: 60000,
            },
            { type: "audio", pcm: "AQACAA==", sample_rate: 24000, segment: 1 },
            { type: "sentence_end", segment: 1 },
            { type: "done" },
          ]) controller.enqueue(encode({ ...event, ...identity }));
          controller.close();
        },
      }));
    });
    const handlers = { ...callbacks(), onAuthRequest: vi.fn() };
    const dialogue = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, handlers);

    await dialogue.reply("跑一下测试");

    // 授权事件是旁路信息：既不能变成一句空朗读，也不能让整轮失败。
    expect(handlers.onAuthRequest).toHaveBeenCalledWith({
      authId: "vauth-1", tool: "shell_exec", summary: "npm test",
      reason: "安装依赖", expiresInMs: 60000,
    });
    expect(handlers.onError).not.toHaveBeenCalled();
    dialogue.stop();
  });

  it("forwards the decision with the request's own auth id", async () => {
    sendDecision.mockResolvedValue(undefined);
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, callbacks());

    await dialogue.decideAuth("vauth-9", true);

    expect(sendDecision).toHaveBeenCalledWith(connection, "vauth-9", "vauth-9", true);
  });
});
