import { beforeEach, describe, expect, it, vi } from "vitest";
import type { VoiceConnection } from "./client";

const { fetchVoice, players } = vi.hoisted(() => ({ fetchVoice: vi.fn(), players: [] as {
  append: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn>; finish: (() => void)[];
}[] }));
vi.mock("./client", () => ({ voiceFetch: fetchVoice, requestIdentity: (_c: unknown, id: string) => ({ request_id: id }) }));
vi.mock("./pcmPlayer", () => ({ PcmPlayer: class {
  finish: (() => void)[] = [];
  append = vi.fn(async () => { this.playing(true); });
  stop = vi.fn(() => { this.finish = []; this.playing(false); });
  constructor(_context: unknown, private playing: (value: boolean) => void) { players.push(this); }
  markSentence(complete: () => void) { this.finish.push(complete); }
  async drain() { this.finish.forEach((fn) => fn()); this.finish = []; this.playing(false); }
} }));

import { dialogueEvents, VoiceDialogue } from "./dialogue";

const connection = { port: 123, window_id: "companion-control", token: "voice" } as VoiceConnection;
const callbacks = () => ({ onState: vi.fn(), onPlaying: vi.fn(), onText: vi.fn(), onError: vi.fn() });
const encode = (event: object) => new TextEncoder().encode(JSON.stringify(event) + "\n");
const finishReply = (id: string, text = "你好。") => new Response(new ReadableStream({
  start(controller) {
    for (const event of [
      { type: "sentence", text, segment: 1 },
      { type: "audio", pcm: "AQACAA==", sample_rate: 24000, segment: 1 },
      { type: "sentence_end", segment: 1 }, { type: "done" },
    ]) controller.enqueue(encode({ ...event, request_id: id }));
    controller.close();
  },
}));

beforeEach(() => { fetchVoice.mockReset(); players.length = 0; });

describe("streaming dialogue", () => {
  it("decodes UTF-8 split across arbitrary network chunks", async () => {
    const bytes = encode({ type: "sentence", request_id: "r", text: "你好。" });
    const response = new Response(new ReadableStream({ start(controller) {
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
      controller.close();
    } }));
    const events = [];
    for await (const event of dialogueEvents(response, new AbortController().signal)) events.push(event);
    expect(events[0].text).toBe("你好。");
  });

  it("keeps completed spoken turns in the next request", async () => {
    fetchVoice.mockImplementation(async (_c, _path, body) => finishReply(body.request_id));
    const handlers = callbacks();
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, handlers);
    await dialogue.reply("你好");
    await dialogue.reply("接着聊");
    expect(fetchVoice.mock.calls[1][2].messages).toEqual([
      { role: "user", content: "你好" }, { role: "assistant", content: "你好。" },
      { role: "user", content: "接着聊" },
    ]);
    expect(handlers.onPlaying).toHaveBeenCalledWith(true);
    expect(handlers.onState).toHaveBeenLastCalledWith("listening");
    expect(handlers.onError).not.toHaveBeenCalled();
  });

  it("plays before response completion and aborts stale audio on interruption", async () => {
    let oldStream: ReadableStreamDefaultController<Uint8Array>;
    let oldSignal: AbortSignal;
    let firstId = "";
    fetchVoice.mockImplementation(async (_c, path, body, signal) => {
      if (path === "/cancel") return new Response("{}");
      if (!firstId) {
        firstId = body.request_id;
        oldSignal = signal;
        return new Response(new ReadableStream({ start(controller) { oldStream = controller; } }));
      }
      return finishReply(body.request_id, "新的回答。");
    });
    const handlers = callbacks();
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, handlers);
    const oldReply = dialogue.reply("旧问题");
    await vi.waitFor(() => expect(firstId).not.toBe(""));
    oldStream!.enqueue(encode({ type: "sentence", text: "未说完的旧回答。", segment: 1, request_id: firstId }));
    oldStream!.enqueue(encode({ type: "audio", pcm: "AQACAA==", sample_rate: 24000, segment: 1, request_id: firstId }));
    await vi.waitFor(() => expect(players[0].append).toHaveBeenCalledTimes(1));
    dialogue.interrupt();
    expect(oldSignal!.aborted).toBe(true);
    expect(players[0].stop).toHaveBeenCalled();
    // A late chunk from an aborted HTTP stream must never reach the player.
    oldStream!.enqueue(encode({ type: "audio", pcm: "AQACAA==", sample_rate: 24000, segment: 1, request_id: firstId }));
    await oldReply;
    expect(players[0].append).toHaveBeenCalledTimes(1);
    await dialogue.reply("新问题");
    const body = fetchVoice.mock.calls.find((call) => call[1] === "/dialogue" && call[2].request_id !== firstId)![2];
    expect(body.messages.some((m: { content: string }) => m.content.includes("未说完的旧回答"))).toBe(false);
    expect(body.messages.some((m: { content: string }) => m.content.includes("被打断"))).toBe(true);
    expect(handlers.onError).not.toHaveBeenCalled();
  });

  it("discards buffered audio and reports a truncated response", async () => {
    fetchVoice.mockImplementation(async (_c, path, body) => path === "/cancel" ? new Response("{}") : new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(encode({ type: "sentence", text: "半句。", request_id: body.request_id, segment: 1 }));
        controller.close();
      },
    })));
    const handlers = callbacks();
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, handlers);
    await dialogue.reply("问题");
    expect(handlers.onError).toHaveBeenCalledWith(expect.stringContaining("提前结束"));
    expect(players[0].stop).toHaveBeenCalled();
    dialogue.stop();
    const calls = fetchVoice.mock.calls.length;
    await dialogue.reply("停止后不能再请求");
    expect(fetchVoice.mock.calls).toHaveLength(calls);
  });
});
