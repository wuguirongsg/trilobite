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

it("sends the latest actually played progress after a long interrupted narration", async () => {
  let requests = 0;
  let latest: { role: string; content: string }[] = [];
  fetchVoice.mockImplementation(async (_c: unknown, path: string, body: Record<string, unknown>) => {
    if (path !== "/dialogue") return new Response('{"accepted":true}');
    latest = body.messages as typeof latest;
    if (++requests > 1) return finishReply(String(body.request_id), "继续。考证当前页。", {
      session_id: "s", turn_revision: body.turn_revision });
    return new Response(new ReadableStream({ start(controller) {
      const identity = { request_id: body.request_id, session_id: "s", turn_revision: body.turn_revision };
      for (let segment = 1; segment <= 30; segment++) {
        const text = segment === 30 ? "已讲到第十页，接下来是结束页。" : `第${segment}段${"演讲内容".repeat(20)}。`;
        for (const event of [
          { type: "sentence", text, segment },
          { type: "audio", pcm: "AQACAA==", sample_rate: 24000, segment },
          { type: "sentence_end", segment },
        ]) controller.enqueue(encode({ ...event, ...identity }));
      }
      // Keep the response open until the user interrupts after playback.
    } }));
  });
  const dialogue = new VoiceDialogue({ ...connection, session_id: "s" }, {} as AudioContext, callbacks());
  const first = dialogue.reply("把PPT讲完");
  await vi.waitFor(() => expect(players[0].finish).toHaveLength(30));
  players[0].finish.splice(0).forEach(fn => fn());
  dialogue.interrupt();
  await first;
  await dialogue.reply("继续");
  const prior = latest.find(m => m.role === "assistant")!.content;
  expect(prior).toContain("已讲到第十页");
  expect(prior).toContain("语音被打断");
  expect(prior.length).toBeLessThanOrEqual(2000);
  dialogue.stop();
});

describe("explicit user response wait", () => {
  it("keeps the tool turn alive across microphone speech and routes the answer back without another dialogue", async () => {
    let stream: ReadableStreamDefaultController<Uint8Array>;
    let identity: object;
    const handlers = { ...callbacks(), onProgress: vi.fn(), onRecoverableError: vi.fn() };
    fetchVoice.mockImplementation(async (_c: unknown, path: string, body: Record<string, unknown>) => {
      if (path === "/dialogue") return new Response(new ReadableStream({ start(controller) {
        stream = controller;
        identity = { request_id: body.request_id, session_id: "s", turn_revision: body.turn_revision };
        for (const event of [
          { type: "user_wait", phase: "prompting", wait_id: "w", playback_id: "question" },
          { type: "sentence", text: "这一步懂了吗？", segment: 1 },
          { type: "audio", pcm: "AQACAA==", sample_rate: 24000, segment: 1 },
          { type: "sentence_end", segment: 1, playback_id: "question" },
        ]) controller.enqueue(encode({ ...identity, ...event }));
      } }));
      if (path === "/playback/ack") {
        stream.enqueue(encode({ ...identity, type: "user_wait", phase: "waiting", wait_id: "w", playback_id: "question", remaining_ms: 20000 }));
        return new Response('{"playback_completed":true}');
      }
      if (path === "/response-wait/input" && body.action === "reply") {
        expect(body.text).toBe("没听懂，再讲一次");
        for (const event of [
          { type: "user_wait", phase: "finished", wait_id: "w", playback_id: "question" },
          { type: "sentence", text: "好，再看这个直角。", segment: 2 },
          { type: "audio", pcm: "AQACAA==", sample_rate: 24000, segment: 2 },
          { type: "sentence_end", segment: 2 }, { type: "done" },
        ]) stream.enqueue(encode({ ...identity, ...event }));
        stream.close();
      }
      return new Response('{"accepted":true}');
    });
    const dialogue = new VoiceDialogue({ ...connection, session_id: "s" }, {} as AudioContext, handlers);
    const reply = dialogue.reply("一步步讲");
    await vi.waitFor(() => expect(players[0].finish).toHaveLength(1));
    expect(dialogue.beginUserSpeech()).toBe(false); // The question has not finished playing.
    players[0].finish.splice(0).forEach(fn => fn());
    await vi.waitFor(() => expect(dialogue.responseWaitId).toBe("w"));
    dialogue.setUserSpeaking(true);
    expect(dialogue.beginUserSpeech()).toBe(true);
    dialogue.setUserSpeaking(false);
    await Promise.all([dialogue.respondToWait("没听懂，再讲一次", "w"), dialogue.respondToWait("没听懂，再讲一次", "w")]);
    await reply;
    expect(fetchVoice.mock.calls.filter(c => c[1] === "/dialogue")).toHaveLength(1);
    expect(fetchVoice.mock.calls.filter(c => c[1] === "/response-wait/input").map(c => c[2].action)).toEqual(["speech_start", "reply"]);
    expect(handlers.onText).toHaveBeenLastCalledWith("好，再看这个直角。");
    expect(handlers.onError).not.toHaveBeenCalled();
    expect(handlers.onRecoverableError).not.toHaveBeenCalled();
    expect(dialogue.responseWaitId).toBeUndefined();
    await dialogue.respondToWait("迟到回答", "w");
    expect(fetchVoice.mock.calls.filter(c => c[1] === "/response-wait/input")).toHaveLength(2);
    dialogue.stop();
  });

  it.each(["timed_out", "stop"])("clears held input on %s so late input cannot revive an old wait", async (ending) => {
    let stream: ReadableStreamDefaultController<Uint8Array>;
    let identity: object;
    const handlers = { ...callbacks(), onProgress: vi.fn(), onRecoverableError: vi.fn() };
    fetchVoice.mockImplementation(async (_c: unknown, path: string, body: Record<string, unknown>) => {
      if (path !== "/dialogue") return new Response('{"accepted":true}');
      return new Response(new ReadableStream({ start(controller) {
        stream = controller;
        identity = { request_id: body.request_id, session_id: "s", turn_revision: body.turn_revision };
        for (const phase of ["prompting", "waiting"]) controller.enqueue(encode({ ...identity, type: "user_wait", phase,
          wait_id: "w", playback_id: "p", remaining_ms: 10000 }));
      } }));
    });
    const dialogue = new VoiceDialogue({ ...connection, session_id: "s" }, {} as AudioContext, handlers);
    const reply = dialogue.reply("讲题");
    await vi.waitFor(() => expect(dialogue.responseWaitId).toBe("w"));
    expect(dialogue.beginUserSpeech()).toBe(true);
    if (ending === "stop") await dialogue.respondToWait("停止讲解", "w");
    else {
      stream!.enqueue(encode({ ...identity!, type: "user_wait", phase: "finished", wait_status: "timed_out", wait_id: "w", playback_id: "p" }));
      stream!.enqueue(encode({ ...identity!, type: "done" }));
      stream!.close();
    }
    await reply;
    expect(dialogue.responseWaitId).toBeUndefined();
    await dialogue.respondToWait("迟到回答", "w");
    expect(fetchVoice.mock.calls.filter(c => c[1] === "/response-wait/input" && c[2].action === "reply")).toHaveLength(0);
    expect(handlers.onRecoverableError).not.toHaveBeenCalled();
    dialogue.stop();
  });

  it("keeps synthesis errors recoverable while other reply errors remain fatal", async () => {
    const handlers = { ...callbacks(), onRecoverableError: vi.fn() };
    let recoverable = true;
    fetchVoice.mockImplementation(async (_c: unknown, path: string, body: Record<string, unknown>) => {
      if (path !== "/dialogue") return new Response("{}");
      return new Response(new ReadableStream({ start(controller) {
        controller.enqueue(encode({ type: "error", request_id: body.request_id, recoverable, message: "本段合成超时" }));
        controller.close();
      } }));
    });
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, handlers);
    await dialogue.reply("讲题");
    expect(handlers.onRecoverableError).toHaveBeenCalledWith("本段合成超时");
    expect(handlers.onError).not.toHaveBeenCalled();
    expect(handlers.onState).toHaveBeenLastCalledWith("listening");
    recoverable = false;
    await dialogue.reply("再讲");
    expect(handlers.onError).toHaveBeenCalledOnce();
    dialogue.stop();
  });
});

describe("live tool progress", () => {
  it("delivers stage events without speaking their data and clears them on completion", async () => {
    const handlers = { ...callbacks(), onProgress: vi.fn() };
    fetchVoice.mockImplementation(async (_connection: unknown, path: string, body: Record<string, unknown>) => {
      if (path !== "/dialogue") return new Response("{}");
      return new Response(new ReadableStream({ start(controller) {
        const identity = { request_id: body.request_id, session_id: "s", turn_revision: body.turn_revision };
        controller.enqueue(encode({ ...identity, type: "tool_progress", step_id: "validate", step: 4, tool: "presentation",
          action: "validate", label: "校验交互页面", status: "running", elapsed_ms: 20000 }));
        controller.enqueue(encode({ ...identity, type: "done" }));
        controller.close();
      } }));
    });
    const dialogue = new VoiceDialogue({ ...connection, session_id: "s" }, {} as AudioContext, handlers);
    await dialogue.reply("画图");
    expect(handlers.onProgress).toHaveBeenCalledWith(expect.objectContaining({ label: "校验交互页面", step: 4 }));
    expect(handlers.onProgress).toHaveBeenLastCalledWith(null);
    expect(handlers.onText.mock.calls.flat().join("")).not.toContain("校验");
    expect(players[0].append).not.toHaveBeenCalled();
    dialogue.stop();
  });

  it("clears a running step immediately on interruption", async () => {
    const handlers = { ...callbacks(), onProgress: vi.fn() };
    fetchVoice.mockImplementation(async (_connection: unknown, path: string, body: Record<string, unknown>) => {
      if (path !== "/dialogue") return new Response("{}");
      return new Response(new ReadableStream({ start(controller) {
        controller.enqueue(encode({ type: "tool_progress", request_id: body.request_id, step_id: "screen", step: 1,
          tool: "inspect_screen", label: "识别屏幕", status: "running", elapsed_ms: 0 }));
      } }));
    });
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, handlers);
    const reply = dialogue.reply("看屏幕");
    await vi.waitFor(() => expect(handlers.onProgress).toHaveBeenCalledWith(expect.objectContaining({ tool: "inspect_screen" })));
    dialogue.interrupt();
    expect(handlers.onProgress).toHaveBeenLastCalledWith(null);
    await reply;
    dialogue.stop();
  });
});

describe("saved presentation events", () => {
  it("keeps the voice session alive when a document display acknowledgement cannot be delivered", async () => {
    const handlers = { ...callbacks(), onResult: vi.fn(async () => true) };
    fetchVoice.mockImplementation(async (_connection: unknown, path: string, body: Record<string, unknown>) => {
      if (path === "/results/ack") throw new Error("temporary connection failure");
      return new Response(new ReadableStream({ start(controller) {
        controller.enqueue(encode({ type: "result", request_id: body.request_id, session_id: "s", turn_revision: body.turn_revision,
          display_id: "d".repeat(32), result: { result_id: "a".repeat(32), revision: 1, title: "报告" } }));
        controller.enqueue(encode({ type: "done", request_id: body.request_id, session_id: "s", turn_revision: body.turn_revision }));
        controller.close();
      } }));
    });
    const dialogue = new VoiceDialogue({ ...connection, session_id: "s" }, {} as AudioContext, handlers);
    await dialogue.reply("生成报告");
    expect(handlers.onError).not.toHaveBeenCalled();
    expect(handlers.onState).toHaveBeenLastCalledWith("listening");
    dialogue.stop();
  });
  it("opens a current result and acknowledges it without adding its body to speech", async () => {
    const handlers = { ...callbacks(), onResult: vi.fn(async () => true) };
    const scoped = { ...connection, session_id: "s" };
    fetchVoice.mockImplementation(async (_connection: unknown, path: string, body: Record<string, unknown>) => {
      if (path === "/dialogue") return new Response(new ReadableStream({ start(controller) {
        controller.enqueue(encode({ type: "result", request_id: body.request_id, session_id: "s", turn_revision: body.turn_revision,
          display_id: "d".repeat(32), result: { result_id: "a".repeat(32), revision: 1, title: "完整报告" } }));
        controller.enqueue(encode({ type: "done", request_id: body.request_id, session_id: "s", turn_revision: body.turn_revision }));
        controller.close();
      } }));
      return new Response(JSON.stringify({ shown: true }));
    });
    const dialogue = new VoiceDialogue(scoped, {} as AudioContext, handlers);
    await dialogue.reply("生成报告");
    expect(handlers.onResult).toHaveBeenCalledOnce();
    expect(fetchVoice).toHaveBeenCalledWith(scoped, "/results/ack", expect.objectContaining({ shown: true, result_id: "a".repeat(32), revision: 1 }), expect.any(AbortSignal));
    expect(handlers.onText.mock.calls.flat().join("")).not.toContain("完整报告");
    expect(players[0].append).not.toHaveBeenCalled();
    dialogue.stop();
  });
});

describe("HTTP reading independent of playback", () => {
  it("drains incoming audio while the event consumer is paused, and closes the reader on return", async () => {
    let pulled = 0;
    const cancel = vi.fn();
    const response = new Response(new ReadableStream({
      pull(controller) {
        if (pulled < 8) controller.enqueue(encode({ type: "audio", request_id: "r", segment: ++pulled }));
        // Keep the HTTP reply open, as a server awaiting playback ack does.
      }, cancel,
    }));
    const events = dialogueEvents(response, new AbortController().signal);
    expect((await events.next()).value?.segment).toBe(1);
    await vi.waitFor(() => expect(pulled).toBe(8));
    await events.return(undefined);
    expect(cancel).toHaveBeenCalledOnce();
    expect(response.body!.locked).toBe(false);
  });

  it("parses split UTF-8 and end markers while playback is paused, without surfacing heartbeats", async () => {
    let source!: ReadableStreamDefaultController<Uint8Array>;
    const response = new Response(new ReadableStream<Uint8Array>({ start(c) { source = c; } }));
    const logged = vi.spyOn(console, "debug").mockImplementation(() => {});
    try {
      const events = dialogueEvents(response, new AbortController().signal);
      source.enqueue(encode({ type: "audio", request_id: "r", segment: 1 }));
      expect((await events.next()).value?.type).toBe("audio");
      const bytes = encode({ type: "sentence", request_id: "r", segment: 2, text: "讲解页面" });
      // Split inside a multibyte Chinese character, then split the end event.
      const character = bytes.indexOf(0xe8);
      source.enqueue(bytes.slice(0, character + 1));
      source.enqueue(bytes.slice(character + 1));
      const ending = encode({ type: "sentence_end", request_id: "r", segment: 2, playback_id: "p" });
      source.enqueue(ending.slice(0, 23));
      source.enqueue(ending.slice(23));
      for (let i = 0; i < 3; i++) source.enqueue(encode({ type: "heartbeat", request_id: "r" }));
      await vi.waitFor(() => expect(logged).toHaveBeenCalledWith("[voice] sentence_end_received",
        expect.objectContaining({ request_id: "r", playback_id: "p" })));
      expect((await events.next()).value?.text).toBe("讲解页面");
      expect((await events.next()).value?.type).toBe("sentence_end");
      source.close();
      expect((await events.next()).done).toBe(true);
    } finally { logged.mockRestore(); }
  });

  it("abort releases a pending network read without requiring EOF", async () => {
    const cancel = vi.fn();
    const response = new Response(new ReadableStream({ cancel }));
    const controller = new AbortController();
    const events = dialogueEvents(response, controller.signal);
    const waiting = events.next();
    controller.abort();
    expect((await waiting).done).toBe(true);
    expect(cancel).toHaveBeenCalledOnce();
    expect(response.body!.locked).toBe(false);
  });

  it("limits queued data instead of accumulating an unbounded playback backlog", async () => {
    let source!: ReadableStreamDefaultController<Uint8Array>;
    const cancel = vi.fn();
    const response = new Response(new ReadableStream<Uint8Array>({ start(c) { source = c; }, cancel }));
    const events = dialogueEvents(response, new AbortController().signal);
    source.enqueue(encode({ type: "audio", request_id: "r", segment: 1 }));
    await events.next();
    source.enqueue(new Uint8Array(8 * 1024 * 1024 + 1));
    await vi.waitFor(() => expect(cancel).toHaveBeenCalledOnce());
    await expect(events.next()).rejects.toThrow("积压");
    expect(response.body!.locked).toBe(false);
  });

  it("propagates network failure while the playback consumer is paused", async () => {
    let source!: ReadableStreamDefaultController<Uint8Array>;
    const response = new Response(new ReadableStream<Uint8Array>({ start(c) { source = c; } }));
    const events = dialogueEvents(response, new AbortController().signal);
    source.enqueue(encode({ type: "audio", request_id: "r" }));
    await events.next();
    source.error(new Error("network interrupted"));
    await expect(events.next()).rejects.toThrow("network interrupted");
    expect(response.body!.locked).toBe(false);
  });
});

describe("robot speech tool playback receipts", () => {
  function speechStream(body: { request_id: string; turn_revision: number }, close = false, kind = "answer") {
    let stream!: ReadableStreamDefaultController<Uint8Array>;
    const send = (event: object) => stream.enqueue(encode({ request_id: body.request_id,
      session_id: "session", turn_revision: body.turn_revision, ...event }));
    const response = new Response(new ReadableStream<Uint8Array>({ start(controller) {
      stream = controller;
      send({ type: "sentence", segment: 1, kind, text: "这里是工作区。", playback_id: "paragraph" });
      send({ type: "audio", segment: 1, pcm: "AQACAA==", sample_rate: 24000 });
      send({ type: "sentence_end", segment: 1, playback_id: "paragraph" });
      if (close) { send({ type: "done" }); stream.close(); }
    } }));
    return { response, send, close: () => stream.close() };
  }

  it("acknowledges runtime status audio without putting it into the final answer or next prompt", async () => {
    let channel!: ReturnType<typeof speechStream>;
    let count = 0;
    fetchVoice.mockImplementation(async (_c, path, body) => {
      if (path === "/dialogue") {
        if (++count > 1) return finishReply(body.request_id, "好了。", { session_id: "session", turn_revision: body.turn_revision });
        channel = speechStream(body, false, "status");
        return channel.response;
      }
      if (path === "/playback/ack") {
        channel.send({ type: "done" }); channel.close();
        return new Response('{"playback_completed":true}');
      }
      return new Response("{}");
    });
    const handlers = callbacks();
    const robot = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, handlers);
    const pending = robot.reply("生成页面");
    await vi.waitFor(() => expect(players[0]?.finish).toHaveLength(1));
    players[0].finish.shift()!();
    await pending;
    expect(fetchVoice.mock.calls.some((call) => call[1] === "/playback/ack")).toBe(true);
    expect(handlers.onText.mock.calls.flat().join("")).not.toContain("这里是工作区");
    await robot.reply("现在呢");
    const body = fetchVoice.mock.calls.filter((call) => call[1] === "/dialogue")[1][2];
    expect(JSON.stringify(body.messages)).not.toContain("这里是工作区");
    robot.stop();
  });

  it("acknowledges only after the PCM marker completes, with original turn identity and no duplicate ack", async () => {
    let channel!: ReturnType<typeof speechStream>;
    fetchVoice.mockImplementation(async (_c, path, body) => {
      if (path === "/dialogue") { channel = speechStream(body); return channel.response; }
      if (path === "/playback/ack") {
        channel.send({ type: "sentence_end", segment: 1, playback_id: "paragraph" });
        channel.send({ type: "done" }); channel.close();
        return new Response('{"playback_completed":true}');
      }
      return new Response("{}");
    });
    const handlers = callbacks();
    const robot = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, handlers);
    const pending = robot.reply("逐页讲解");
    await vi.waitFor(() => expect(players[0]?.finish).toHaveLength(1));
    expect(fetchVoice.mock.calls.map((c) => c[1])).toEqual(["/dialogue"]);
    players[0].finish.shift()!();
    await pending;
    const request = fetchVoice.mock.calls[0][2];
    const acks = fetchVoice.mock.calls.filter((c) => c[1] === "/playback/ack");
    expect(acks).toHaveLength(1);
    expect(acks[0][2]).toMatchObject({ request_id: request.request_id, session_id: "session",
      turn_revision: request.turn_revision, playback_id: "paragraph", playback_completed: true });
    expect(handlers.onError).not.toHaveBeenCalled();
    robot.stop();
  });

  it("barge-in releases the playback wait and a late marker cannot acknowledge old speech", async () => {
    let channel!: ReturnType<typeof speechStream>;
    fetchVoice.mockImplementation(async (_c, path, body) => {
      if (path === "/dialogue") { channel = speechStream(body); return channel.response; }
      return new Response("{}");
    });
    const robot = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, callbacks());
    const pending = robot.reply("演示页面");
    await vi.waitFor(() => expect(players[0]?.finish).toHaveLength(1));
    const staleMarker = players[0].finish[0];
    robot.interrupt();
    staleMarker();
    await pending;
    expect(fetchVoice.mock.calls.map((c) => c[1])).toEqual(["/dialogue", "/interrupt"]);
    robot.stop();
  });

  it("skipped or absent audio is never acknowledged as played", async () => {
    fetchVoice.mockImplementation(async (_c, path, body) => path === "/dialogue"
      ? new Response(new ReadableStream({ start(controller) {
        for (const event of [{ type: "sentence", segment: 1, text: "没有播放的讲解。", playback_id: "empty" },
          { type: "sentence_end", segment: 1, playback_id: "empty", skipped: "no_audio" }, { type: "done" }]) {
          controller.enqueue(encode({ ...event, request_id: body.request_id, session_id: "session", turn_revision: body.turn_revision }));
        }
        controller.close();
      } })) : new Response("{}"));
    const handlers = callbacks();
    const robot = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, handlers);
    await robot.reply("讲解");
    expect(fetchVoice.mock.calls.map((c) => c[1])).toEqual(["/dialogue"]);
    expect(players[0].finish).toHaveLength(0);
    expect(handlers.onError).not.toHaveBeenCalled();
    robot.stop();
  });

  it("failed receipt delivery stops the turn without replaying audio", async () => {
    fetchVoice.mockImplementation(async (_c, path, body) => {
      if (path === "/dialogue") return speechStream(body, true).response;
      if (path === "/playback/ack") throw new Error("receipt unavailable");
      return new Response("{}");
    });
    const handlers = callbacks();
    const robot = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, handlers);
    const pending = robot.reply("讲解");
    await vi.waitFor(() => expect(players[0]?.finish).toHaveLength(1));
    players[0].finish.shift()!();
    await pending;
    expect(handlers.onError).toHaveBeenCalled();
    expect(fetchVoice.mock.calls.filter((c) => c[1] === "/playback/ack")).toHaveLength(1);
    expect(players[0].append).toHaveBeenCalledTimes(1);
    expect(fetchVoice.mock.calls.some((c) => c[1] === "/interrupt")).toBe(true);
    robot.stop();
  });

  it("continues later paragraphs after the old whole-turn deadline", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "performance"] });
    try {
      let channel!: ReturnType<typeof speechStream>;
      let acknowledged = 0;
      fetchVoice.mockImplementation(async (_c, path, body) => {
        if (path === "/dialogue") { channel = speechStream(body); return channel.response; }
        if (path === "/playback/ack") {
          acknowledged++;
          if (acknowledged === 3) { channel.send({ type: "done" }); channel.close(); }
          else {
            const segment = acknowledged + 1;
            channel.send({ type: "sentence", segment, text: "继续讲解下一部分。", playback_id: `part-${segment}` });
            channel.send({ type: "audio", segment, pcm: "AQACAA==", sample_rate: 24000 });
            channel.send({ type: "sentence_end", segment, playback_id: `part-${segment}` });
          }
          return new Response('{"playback_completed":true}');
        }
        return new Response("{}");
      });
      const handlers = callbacks();
      const robot = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, handlers);
      const pending = robot.reply("连续讲解");
      await vi.advanceTimersByTimeAsync(1);
      for (let i = 0; i < 3; i++) {
        expect(players[0].finish).toHaveLength(1);
        await vi.advanceTimersByTimeAsync(60_000);
        expect(handlers.onError).not.toHaveBeenCalled();
        players[0].finish.shift()!();
        await vi.advanceTimersByTimeAsync(1);
      }
      await pending;
      expect(acknowledged).toBe(3);
      expect(handlers.onError).not.toHaveBeenCalled();
      robot.stop();
    } finally { vi.useRealTimers(); }
  });

  it("a stalled player has a per-paragraph timeout", async () => {
    vi.useFakeTimers();
    try {
      fetchVoice.mockImplementation(async (_c, path, body) => path === "/dialogue"
        ? speechStream(body, true).response : new Response("{}"));
      const handlers = callbacks();
      const robot = new VoiceDialogue({ ...connection, session_id: "session" }, {} as AudioContext, handlers);
      const pending = robot.reply("讲解");
      await vi.advanceTimersByTimeAsync(1);
      expect(players[0].finish).toHaveLength(1);
      await vi.advanceTimersByTimeAsync(120_000);
      await pending;
      expect(handlers.onError).toHaveBeenCalledWith(expect.stringContaining("超时"));
      expect(fetchVoice.mock.calls.some((c) => c[1] === "/playback/ack")).toBe(false);
      robot.stop();
    } finally { vi.useRealTimers(); }
  });
});

describe("streaming dialogue", () => {
  it("defers B notifications during user speech and acknowledges only completed playback", async () => {
    vi.useFakeTimers();
    try {
      const scoped = { ...connection, session_id: "session" };
      fetchVoice.mockImplementation(async (_c, path, body) => {
        if (path === "/b/notifications") return new Response(JSON.stringify({ notifications: [{ notification_id: "notice" }] }));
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
      expect(paths).toEqual(["/b/notifications", "/dialogue", "/b/notifications/ack"]);
      expect(fetchVoice.mock.calls[1][2]).toMatchObject({ notification_id: "notice" });
      expect(players[0].append).toHaveBeenCalledOnce();
      dialogue.stop();
      const calls = fetchVoice.mock.calls.length;
      await vi.advanceTimersByTimeAsync(6000);
      expect(fetchVoice).toHaveBeenCalledTimes(calls);
    } finally { vi.useRealTimers(); }
  });

  it("includes the conversation when a visual event arrives and retains the natural reply for follow-up", async () => {
    const previous = [
      { role: "user" as const, content: "我拿起钥匙时提醒我，我们继续聊旅行。" },
      { role: "assistant" as const, content: "好，我帮你看着。" },
    ];
    fetchVoice.mockImplementation(async (_context, path, body) => path === "/dialogue"
      ? finishReply(body.request_id, "你拿起钥匙了，我提醒你一下。") : new Response("{}"));
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, callbacks(), { threadId: "thread", history: previous });
    await dialogue.reply("", "vision-1");
    const first = fetchVoice.mock.calls.find(c => c[1] === "/dialogue")![2];
    expect(first.messages.slice(0, 2)).toEqual(previous);
    expect(first.notification_id).toBe("vision-1");
    expect(first.messages.at(-1).content).not.toBe("播报B的公开进展");
    fetchVoice.mockClear();
    await dialogue.reply("你刚才为什么提醒我？");
    const next = fetchVoice.mock.calls.find(c => c[1] === "/dialogue")![2];
    expect(next.messages.some((m: { content: string }) => m.content.includes("你拿起钥匙了"))).toBe(true);
    expect(next.messages.filter((m: { content: string }) => m.content.includes("后台事件到达"))).toHaveLength(0);
    dialogue.stop();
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
    expect(() => stream!.close()).toThrow(); // Interruption immediately closes the HTTP reader.
    await pending;
    expect(fetchVoice.mock.calls.map((c) => c[1])).toEqual(["/dialogue", "/interrupt"]);
    dialogue.stop();
  });

  it("lost notification ack is retried without replaying already heard audio", async () => {
    vi.useFakeTimers();
    try {
      let ackCalls = 0;
      fetchVoice.mockImplementation(async (_c, path, body) => {
        if (path === "/b/notifications/ack" && ++ackCalls === 1) throw new Error("lost ack");
        if (path === "/b/notifications") return new Response(JSON.stringify({ notifications: ackCalls ? [] : [{ notification_id: "notice" }] }));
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
    expect(() => oldStream!.enqueue(encode({ type: "audio", pcm: "AQACAA==", sample_rate: 24000,
      request_id: firstId, session_id: "session", turn_revision: 1 }))).toThrow();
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
    expect(() => oldStream!.enqueue(encode({ type: "audio", pcm: "AQACAA==", sample_rate: 24000, segment: 1, request_id: firstId }))).toThrow();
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


describe("dialogue message budget", () => {
  // 后端 DialogueRequest.messages 上限 20 条；主动开口和后台事件会额外带一条占位。
  // 历史取满 20 条时会凑成 21 条被 422 打回，整轮语音对话直接断掉。
  const fullHistory = (count: number) =>
    Array.from({ length: count }, (_, i) => ({ role: i % 2 === 0 ? "user" as const : "assistant" as const, content: `历史${i}` }));

  it("keeps a proactive turn within the 20 message limit when history is full", async () => {
    let messages: { role: string; content: string }[] = [];
    fetchVoice.mockImplementation(async (_c: unknown, path: string, body: Record<string, unknown>) => {
      if (path !== "/dialogue") return new Response('{"accepted":true}');
      messages = body.messages as typeof messages;
      return finishReply(String(body.request_id), "嗯？", { session_id: "s", turn_revision: body.turn_revision });
    });
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, callbacks(), { history: fullHistory(20) });
    await dialogue.reply("……", undefined, false, [], true);
    expect(messages).toHaveLength(20);
    expect(messages[messages.length - 1].content).toBe("……");
    dialogue.stop();
  });

  it("keeps a background notification within the 20 message limit when history is full", async () => {
    let messages: { role: string; content: string }[] = [];
    fetchVoice.mockImplementation(async (_c: unknown, path: string, body: Record<string, unknown>) => {
      if (path !== "/dialogue") return new Response('{"accepted":true}');
      messages = body.messages as typeof messages;
      return finishReply(String(body.request_id), "收到。", { session_id: "s", turn_revision: body.turn_revision });
    });
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, callbacks(), { history: fullHistory(20) });
    await dialogue.reply("后台事件", "notification-1");
    expect(messages).toHaveLength(20);
    expect(messages[messages.length - 1].content).toContain("后台事件到达");
    dialogue.stop();
  });

  it("still sends the full 20 messages for an ordinary user turn", async () => {
    let messages: { role: string; content: string }[] = [];
    fetchVoice.mockImplementation(async (_c: unknown, path: string, body: Record<string, unknown>) => {
      if (path !== "/dialogue") return new Response('{"accepted":true}');
      messages = body.messages as typeof messages;
      return finishReply(String(body.request_id), "好。", { session_id: "s", turn_revision: body.turn_revision });
    });
    const dialogue = new VoiceDialogue(connection, {} as AudioContext, callbacks(), { history: fullHistory(20) });
    await dialogue.reply("新问题");
    expect(messages).toHaveLength(20);
    expect(messages[messages.length - 1].content).toBe("新问题");
    dialogue.stop();
  });
});
