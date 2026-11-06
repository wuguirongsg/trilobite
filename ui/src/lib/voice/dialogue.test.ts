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
const finishReply = (id: string, text = "你好。", identity: object = {}) => new Response(new ReadableStream({
  start(controller) {
    for (const event of [
      { type: "sentence", text, segment: 1 },
      { type: "audio", pcm: "AQACAA==", sample_rate: 24000, segment: 1 },
      { type: "sentence_end", segment: 1 }, { type: "done" },
    ]) controller.enqueue(encode({ ...event, request_id: id, ...identity }));
    controller.close();
  },
}));

beforeEach(() => { fetchVoice.mockReset(); players.length = 0; });

describe("streaming dialogue", () => {
  it("acknowledges a directly spoken robot result only after playback drains", async () => {
    let finish!: () => void;
    const drained = new Promise<void>((resolve) => { finish = resolve; });
    const scoped = { ...connection, session_id: "session" };
    fetchVoice.mockImplementation(async (_c, path, body) => path === "/dialogue"
      ? finishReply(body.request_id, "实际测试通过。", { session_id: "session", turn_revision: body.turn_revision,
        robot_notice_id: "robot:run:12" }) : new Response("{}"));
    const dialogue = new VoiceDialogue(scoped, {} as AudioContext, callbacks(), { threadId: "history" });
    (players[0] as unknown as { drain: () => Promise<void> }).drain = () => drained;
    const reply = dialogue.reply("开发这个功能");
    await vi.waitFor(() => expect(players[0].append).toHaveBeenCalled());
    expect(fetchVoice.mock.calls.map((call) => call[1])).toEqual(["/dialogue"]);
    finish();
    await reply;
    const ack = fetchVoice.mock.calls[fetchVoice.mock.calls.length - 1];
    expect(ack[1]).toBe("/notifications/ack");
    expect(ack[2]).toMatchObject({ notification_id: "robot:run:12", thread_id: "history" });
    dialogue.stop();
  });

  it("does not acknowledge a robot result whose audio was skipped", async () => {
    fetchVoice.mockImplementation(async (_c, path, body) => path === "/dialogue"
      ? new Response(new ReadableStream({ start(controller) {
        for (const event of [
          { type: "sentence", text: "尚未读出。", segment: 1 },
          { type: "sentence_end", segment: 1, skipped: "speaker_language_mismatch" },
          { type: "done", robot_notice_id: "robot:run:12" },
        ]) controller.enqueue(encode({ ...event, request_id: body.request_id, session_id: "session", turn_revision: body.turn_revision }));
        controller.close();
      } })) : new Response("{}"));
    const dialogue = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, callbacks());
    await dialogue.reply("问进度");
    expect(fetchVoice.mock.calls.map((call) => call[1])).toEqual(["/dialogue"]);
    dialogue.stop();
  });

  it("defers B notifications during user speech and acknowledges only completed playback", async () => {
    vi.useFakeTimers();
    try {
      const scoped = { ...connection, session_id: "session" };
      fetchVoice.mockImplementation(async (_c, path, body) => {
        if (path === "/notifications") return new Response(JSON.stringify({ notifications: [{ notification_id: "notice" }] }));
        if (path === "/dialogue") return finishReply(body.request_id, "B检查完成。", { session_id: "session", turn_revision: body.turn_revision });
        return new Response("{}");
      });
      const dialogue = new VoiceDialogue(scoped, {} as AudioContext, callbacks());
      dialogue.startNotifications();
      dialogue.setUserSpeaking(true);
      await vi.advanceTimersByTimeAsync(4000);
      expect(fetchVoice).not.toHaveBeenCalled();
      dialogue.setUserSpeaking(false);
      await vi.advanceTimersByTimeAsync(2000);
      const paths = fetchVoice.mock.calls.map((c) => c[1]);
      expect(paths).toEqual(["/notifications", "/dialogue", "/notifications/ack"]);
      expect(fetchVoice.mock.calls[1][2]).toMatchObject({ notification_id: "notice" });
      expect(players[0].append).toHaveBeenCalledOnce();
      dialogue.stop();
      const calls = fetchVoice.mock.calls.length;
      await vi.advanceTimersByTimeAsync(6000);
      expect(fetchVoice).toHaveBeenCalledTimes(calls);
    } finally { vi.useRealTimers(); }
  });

  it("barge-in cancels B notification audio without acknowledging or controlling B", async () => {
    const scoped = { ...connection, session_id: "session" };
    let stream: ReadableStreamDefaultController<Uint8Array>;
    fetchVoice.mockImplementation(async (_c, path, body) => path === "/dialogue"
      ? new Response(new ReadableStream({ start(controller) {
        stream = controller;
        controller.enqueue(encode({ type: "sentence", request_id: body.request_id, session_id: "session", turn_revision: body.turn_revision, text: "B结果。", segment: 1 }));
      } })) : new Response("{}"));
    const dialogue = new VoiceDialogue(scoped, {} as AudioContext, callbacks());
    const pending = dialogue.reply("", "notice");
    await vi.waitFor(() => expect(fetchVoice).toHaveBeenCalled());
    dialogue.setUserSpeaking(true);
    dialogue.interrupt();
    stream!.close();
    await pending;
    expect(fetchVoice.mock.calls.map((c) => c[1])).toEqual(["/dialogue", "/interrupt"]);
    dialogue.stop();
  });

  it("lost notification ack is retried without replaying already heard audio", async () => {
    vi.useFakeTimers();
    try {
      let ackCalls = 0;
      fetchVoice.mockImplementation(async (_c, path, body) => {
        if (path === "/notifications/ack" && ++ackCalls === 1) throw new Error("lost ack");
        if (path === "/notifications") return new Response(JSON.stringify({ notifications: ackCalls ? [] : [{ notification_id: "notice" }] }));
        if (path === "/dialogue") return finishReply(body.request_id, "B完成。", { session_id: "session", turn_revision: body.turn_revision });
        return new Response("{}");
      });
      const dialogue = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, callbacks());
      dialogue.startNotifications();
      await vi.advanceTimersByTimeAsync(4000);
      expect(ackCalls).toBe(2);
      expect(players[0].append).toHaveBeenCalledOnce();
      dialogue.stop();
    } finally { vi.useRealTimers(); }
  });

  it("distinguishes query status audio from the first actual answer in timing logs", async () => {
    const debug = vi.spyOn(console, "debug").mockImplementation(() => undefined);
    try {
      fetchVoice.mockImplementation(async (_c, path, body) => path === "/cancel" ? new Response("{}") : new Response(new ReadableStream({
        start(controller) {
          for (const [i, kind] of ["status", "answer"].entries()) {
            controller.enqueue(encode({ type: "sentence", request_id: body.request_id, segment: i + 1, kind, text: kind === "status" ? "我在查询。" : "查到了。" }));
            controller.enqueue(encode({ type: "audio", request_id: body.request_id, segment: i + 1, kind, pcm: "AQACAA==", sample_rate: 24000 }));
            controller.enqueue(encode({ type: "sentence_end", request_id: body.request_id, segment: i + 1 }));
          }
          controller.enqueue(encode({ type: "done", request_id: body.request_id }));
          controller.close();
        },
      })));
      const dialogue = new VoiceDialogue(connection, {} as AudioContext, callbacks());
      await dialogue.reply("查资料");
      expect(debug).toHaveBeenCalledWith("[voice] first_audio", expect.objectContaining({ kind: "status" }));
      expect(debug.mock.calls.filter(([name]) => name === "[voice] first_answer_audio")).toHaveLength(1);
      expect(players[0].append).toHaveBeenCalledTimes(2);
      dialogue.stop();
    } finally { debug.mockRestore(); }
  });

  it("uses response-only interruption for a scoped session, rejects late audio, and closes only on stop", async () => {
    let oldStream: ReadableStreamDefaultController<Uint8Array>;
    let oldSignal: AbortSignal;
    let firstId = "";
    const scoped = { ...connection, session_id: "session" };
    fetchVoice.mockImplementation(async (_c, path, body, signal) => {
      if (path !== "/dialogue") return new Response("{}");
      if (!firstId) {
        firstId = body.request_id;
        oldSignal = signal;
        return new Response(new ReadableStream({ start(controller) { oldStream = controller; } }));
      }
      return finishReply(body.request_id, "新的回答。", { session_id: body.session_id, turn_revision: body.turn_revision });
    });
    const handlers = callbacks();
    const dialogue = new VoiceDialogue(scoped, {} as AudioContext, handlers);
    const oldReply = dialogue.reply("慢查询");
    await vi.waitFor(() => expect(firstId).not.toBe(""));
    dialogue.interrupt();
    expect(oldSignal!.aborted).toBe(true);
    expect(fetchVoice).toHaveBeenCalledWith(scoped, "/interrupt", expect.objectContaining({ session_id: "session", turn_revision: 2 }));
    expect(fetchVoice.mock.calls.some((call) => call[1] === "/queries/cancel" || call[1] === "/session/close")).toBe(false);
    await dialogue.reply("先告诉我现在几点");
    oldStream!.enqueue(encode({ type: "audio", pcm: "AQACAA==", sample_rate: 24000,
      request_id: firstId, session_id: "session", turn_revision: 1 }));
    await oldReply;
    expect(players[0].append).toHaveBeenCalledOnce(); // only the new answer played
    const requests = fetchVoice.mock.calls.filter((call) => call[1] === "/dialogue");
    expect(requests.map((call) => call[2].turn_revision)).toEqual([1, 3]);
    expect(handlers.onError).not.toHaveBeenCalled();
    dialogue.stop(); dialogue.stop();
    expect(fetchVoice.mock.calls.filter((call) => call[1] === "/session/close")).toHaveLength(1);
  });

  it("never plays audio for another session or revision even when request_id matches", async () => {
    fetchVoice.mockImplementation(async (_c, path, body) => path === "/dialogue"
      ? finishReply(body.request_id, "旧轮次。", { session_id: "session", turn_revision: body.turn_revision + 1 })
      : new Response("{}"));
    const handlers = callbacks();
    const dialogue = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, handlers);
    await dialogue.reply("问题");
    expect(players[0].append).not.toHaveBeenCalled();
    expect(handlers.onError).toHaveBeenCalledWith("语音回答轮次已失效");
    dialogue.stop();
  });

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
