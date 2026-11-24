import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./client", () => ({
  claimVoice: vi.fn(), voiceConfigPending: () => false,
  voiceConnection: async () => ({ port: 123, token: "voice-token", window_id: "companion-control", allowed: true, config: {} }),
  voiceFetch: async () => new Response(JSON.stringify({ enabled: true, key_loaded: true })),
}));
import { VoiceLoop } from "./loop";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); });

function setup(readyExtra: Record<string, unknown> = {}) {
  const track = { stop: vi.fn(), onended: null as (() => void) | null };
  const node = { connect() { return this; }, disconnect: vi.fn(), gain: { value: 0 } };
  const context = { resume: vi.fn(), close: vi.fn(async () => undefined), state: "running", audioWorklet: { addModule: vi.fn() },
    createMediaStreamSource: () => node, createGain: () => node, destination: {} };
  let processor: { port: { onmessage: ((event: { data: unknown }) => void) | null }; disconnect: () => void };
  let socket: { onmessage: ((event: { data: string }) => void) | null; onopen: (() => void) | null;
    onerror: (() => void) | null; onclose: (() => void) | null; readyState: number; bufferedAmount: number;
    send: ReturnType<typeof vi.fn>; close: ReturnType<typeof vi.fn> };
  let captureId = "";
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [track] }) } });
  vi.stubGlobal("AudioContext", class { constructor() { return context; } });
  const Worklet = class {
    port = { onmessage: null };
    constructor(_context: unknown, _name: string, options: { processorOptions: { frameSamples: number } }) {
      expect(options.processorOptions.frameSamples).toBe(800);
      processor = this;
    }
    connect() { return node; }
    disconnect() {}
  };
  vi.stubGlobal("AudioWorkletNode", Worklet);
  vi.stubGlobal("window", { AudioWorkletNode: Worklet });
  vi.stubGlobal("WebSocket", class {
    static OPEN = 1;
    onmessage = null;
    onopen = null;
    onerror = null;
    onclose = null;
    readyState = 1;
    bufferedAmount = 0;
    close = vi.fn();
    send = vi.fn((data: unknown) => {
      if (typeof data === "string") {
        const message = JSON.parse(data);
        // 控制消息也会走同一条 send，只有 start 才带采集参数。
        if (message.type !== "start") return;
        expect(message.continuous).toBe(true);
        captureId = message.capture_id;
        queueMicrotask(() => socket.onmessage?.({ data: JSON.stringify({ type: "ready", capture_id: captureId, session_id: "server-session", ...readyExtra }) }));
      }
    });
    constructor() { socket = this; queueMicrotask(() => socket.onopen?.()); }
  });
  return { track, context,
    frame: (value: number) => processor.port.onmessage?.({ data: { type: "pcm", bytes: new Int16Array(800).fill(value).buffer } }),
    transcript: (text: string, end_time: number) => socket.onmessage?.({ data: JSON.stringify({ type: "transcript", capture_id: captureId, text, end_time }) }),
    partial: (text: string, end_time: number) => socket.onmessage?.({ data: JSON.stringify({ type: "partial", capture_id: captureId, text, end_time }) }),
    socket: () => socket,
  };
}

// 这些用例验证的是「开口确认与分段」逻辑，不是播报起音保护，所以把起音窗口关掉
// （playbackGuardFrames: 0）：否则 setPlaying 之后的头 400ms 会被正常地判成静音，
// 让断言看起来像回归。起音保护本身由 vad.test.ts 单独覆盖。
describe("continuous microphone integration", () => {
  it("accepts finals with the endpoint skew seen in the native missed-reply logs, once per utterance", async () => {
    const device = setup();
    const handlers = { onState: vi.fn(), onSpeechStart: vi.fn(), onSpeechEnd: vi.fn(), onText: vi.fn(), onError: vi.fn() };
    const loop = new VoiceLoop("voice", handlers, { playbackGuardFrames: 0 });
    await loop.start();
    expect(loop.connection.session_id).toBe("server-session");
    let audioMs = 0;
    // Six missed finals were 21–92ms beyond local VAD's end; one ended before it.
    for (const [index, skew] of [92, 51, -318, 71, 21, 41, 91].entries()) {
      for (let i = 0; i < 3; i++) device.frame(16000);
      audioMs += 150;
      device.partial("正在讲话", audioMs);
      for (let i = 0; i < 12; i++) device.frame(0);
      audioMs += 600;
      for (let i = 0; i < 20; i++) device.frame(0); // delayed final, same audio timestamp
      device.transcript(`第${index + 1}句`, audioMs + skew);
      device.transcript(`第${index + 1}句`, audioMs + skew); // repeated ASR result
      audioMs += 1000;
    }
    expect(handlers.onText.mock.calls).toEqual(Array.from({ length: 7 }, (_, i) => [`第${i + 1}句`]));
    expect(handlers.onError).not.toHaveBeenCalled();
    loop.stop();
  });

  it("bounds endpoint tolerance and still rejects unrelated text outside a local speech window", async () => {
    const device = setup();
    const handlers = { onState: vi.fn(), onSpeechStart: vi.fn(), onSpeechEnd: vi.fn(), onText: vi.fn(), onError: vi.fn() };
    const loop = new VoiceLoop("voice", handlers, { playbackGuardFrames: 0 });
    await loop.start();
    device.transcript("无本地开口", 100);
    for (let i = 0; i < 3; i++) device.frame(16000);
    for (let i = 0; i < 12; i++) device.frame(0); // offset=750ms
    device.transcript("超出容差", 951);
    device.transcript("……", 800);
    expect(handlers.onSpeechStart).not.toHaveBeenCalled();
    device.transcript("边界内", 950);
    expect(handlers.onText.mock.calls).toEqual([["边界内"]]);
    for (let i = 0; i < 20; i++) device.frame(0);
    for (let i = 0; i < 3; i++) device.frame(16000);
    device.transcript("旧句迟到", 950);
    expect(handlers.onText).toHaveBeenCalledOnce();
    expect(handlers.onSpeechStart).toHaveBeenCalledOnce();
    loop.stop();
  });

  it("distinguishes rejected recognition from stalled capture without logging speech content", async () => {
    vi.useFakeTimers();
    const debug = vi.spyOn(console, "debug").mockImplementation(() => undefined);
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const device = setup();
    const handlers = { onState: vi.fn(), onSpeechStart: vi.fn(), onSpeechEnd: vi.fn(), onText: vi.fn(), onError: vi.fn() };
    const loop = new VoiceLoop("voice", handlers, { playbackGuardFrames: 0 });
    await loop.start();
    device.transcript("私密测试语句", 100);
    expect(warn).toHaveBeenCalledWith("[voice] recognition_dropped", expect.objectContaining({ reason: "no_local_onset", chars: 6 }));
    for (let i = 0; i < 3; i++) device.frame(16000);
    device.transcript("已接收的私密语句", 150);
    await vi.advanceTimersByTimeAsync(5000);
    expect(debug).toHaveBeenCalledWith("[voice] capture_health", expect.objectContaining({ audio_ms: 150, finals: 2, accepted: 1, context: "running" }));
    expect(JSON.stringify([...debug.mock.calls, ...warn.mock.calls])).not.toContain("私密");
    loop.stop();
    const count = debug.mock.calls.length;
    await vi.advanceTimersByTimeAsync(5000);
    expect(debug.mock.calls).toHaveLength(count);
  });

  it("uploads silence while the robot is speaking and recovers after the tail window", async () => {
    const device = setup();
    const handlers = { onState: vi.fn(), onSpeechStart: vi.fn(), onSpeechEnd: vi.fn(), onText: vi.fn(), onError: vi.fn() };
    const loop = new VoiceLoop("voice", handlers, { playbackGuardFrames: 0 });
    await loop.start();
    loop.setPlaying(true);
    device.frame(16000);
    const during = device.socket().send.mock.calls.filter(([data]) => typeof data !== "string");
    expect(during.length).toBeGreaterThan(0);
    // 播报期把麦克风内容送去识别，就会被转写成「用户刚说的话」。
    expect(during.every(([payload]) =>
      Array.from(new Uint8Array(payload as ArrayBuffer)).every((byte) => byte === 0))).toBe(true);

    loop.setPlaying(false);
    // 残响窗口内仍然静音：这段尾巴同样不该变成用户发言。
    device.frame(16000);
    const tailCalls = device.socket().send.mock.calls;
    const tail = tailCalls[tailCalls.length - 1]?.[0] as ArrayBuffer;
    expect(Array.from(new Uint8Array(tail)).every((byte) => byte === 0)).toBe(true);

    await new Promise((resolve) => setTimeout(resolve, 260));
    device.frame(16000);
    const resumedCalls = device.socket().send.mock.calls;
    const resumed = resumedCalls[resumedCalls.length - 1]?.[0] as ArrayBuffer;
    expect(Array.from(new Uint8Array(resumed)).some((byte) => byte !== 0)).toBe(true);
    loop.stop();
  });

  it("keeps one ASR connection and detects an interruption while playback is active", async () => {
    const device = setup();
    const handlers = { onState: vi.fn(), onSpeechStart: vi.fn(), onSpeechEnd: vi.fn(), onText: vi.fn(), onError: vi.fn() };
    const loop = new VoiceLoop("voice", handlers, { playbackGuardFrames: 0 });
    await loop.start();
    loop.setPlaying(true);
    for (let i = 0; i < 3; i++) device.frame(16000);
    expect(handlers.onSpeechStart).not.toHaveBeenCalled();
    device.partial("第一", 150);
    expect(handlers.onSpeechStart).toHaveBeenCalledWith(true);
    for (let i = 0; i < 12; i++) device.frame(0);
    device.transcript("第一句", 150);
    loop.setPlaying(false);
    for (let i = 0; i < 3; i++) device.frame(16000);
    device.transcript("过期识别", 150);
    device.transcript("第二句", 1000);
    expect(handlers.onText.mock.calls).toEqual([["第一句"], ["第二句"]]);
    expect(device.socket().send.mock.calls.filter(([data]) => typeof data === "string")).toHaveLength(1);
    loop.stop();
    expect(device.track.stop).toHaveBeenCalledOnce();
    expect(device.socket().close).toHaveBeenCalledOnce();
    expect(device.context.close).toHaveBeenCalledOnce();
    expect(device.socket().onmessage).toBeNull();
  });

  it("does not cancel playback for energetic noise without recognized speech", async () => {
    const device = setup();
    const handlers = { onState: vi.fn(), onSpeechStart: vi.fn(), onSpeechEnd: vi.fn(), onText: vi.fn(), onError: vi.fn() };
    const loop = new VoiceLoop("voice", handlers, { playbackGuardFrames: 0 });
    await loop.start();
    loop.setPlaying(true);
    for (let i = 0; i < 6; i++) device.frame(16000); // 300ms chair/key noise
    device.partial("……", 300);
    for (let i = 0; i < 12; i++) device.frame(0);
    expect(handlers.onSpeechStart).not.toHaveBeenCalled();
    expect(handlers.onSpeechEnd).not.toHaveBeenCalled();
    expect(handlers.onText).not.toHaveBeenCalled();
    for (let i = 0; i < 3; i++) device.frame(16000);
    device.partial("等等", 1050);
    expect(handlers.onSpeechStart).toHaveBeenCalledOnce();
    expect(handlers.onSpeechStart).toHaveBeenCalledWith(true);
    loop.stop();
  });

  it("can confirm a partial received before local onset, but ignores old text", async () => {
    const device = setup();
    const handlers = { onState: vi.fn(), onSpeechStart: vi.fn(), onSpeechEnd: vi.fn(), onText: vi.fn(), onError: vi.fn() };
    const loop = new VoiceLoop("voice", handlers, { playbackGuardFrames: 0 });
    await loop.start();
    loop.setPlaying(true);
    device.frame(16000);
    device.partial("停", 100);
    device.frame(16000); device.frame(16000);
    expect(handlers.onSpeechStart).toHaveBeenCalledOnce();
    device.transcript("停", 150);
    for (let i = 0; i < 12; i++) device.frame(0);
    for (let i = 0; i < 3; i++) device.frame(16000);
    device.partial("停", 150); // previous utterance's late packet
    expect(handlers.onSpeechStart).toHaveBeenCalledOnce();
    loop.stop();
  });
});


describe("local (non-streaming) provider segmentation", () => {
  // 本地 SenseVoice 给不出 partial，服务端要等一个明确边界才切段识别。
  // 这里锁住「问了才发、问一次发一次」，避免豆包路径被顺带塞进控制消息。
  function boundaries(device: ReturnType<typeof setup>) {
    return device.socket().send.mock.calls
      .map((call) => call[0])
      // send 同时承载 PCM 二进制帧和 JSON 控制消息，只看后者。
      .filter((data): data is string => typeof data === "string")
      .map((data) => JSON.parse(data))
      .filter((message) => message.type === "segment_end");
  }

  function speak(device: ReturnType<typeof setup>) {
    for (let index = 0; index < 8; index += 1) device.frame(0);
    for (let index = 0; index < 10; index += 1) device.frame(3000);
    for (let index = 0; index < 20; index += 1) device.frame(0);
  }

  it("reports one boundary per utterance when the server asks for it", async () => {
    const device = setup({ segment_end_required: true });
    const handlers = { onState: vi.fn(), onSpeechStart: vi.fn(), onSpeechEnd: vi.fn(), onText: vi.fn(), onError: vi.fn() };
    const loop = new VoiceLoop("voice", handlers, { playbackGuardFrames: 0 });
    await loop.start();
    speak(device);

    const segments = boundaries(device);
    expect(segments).toHaveLength(1);
    expect(segments[0].end_ms).toBeGreaterThan(0);
  });

  it("sends nothing extra when the server does not ask", async () => {
    const device = setup();
    const handlers = { onState: vi.fn(), onSpeechStart: vi.fn(), onSpeechEnd: vi.fn(), onText: vi.fn(), onError: vi.fn() };
    const loop = new VoiceLoop("voice", handlers, { playbackGuardFrames: 0 });
    await loop.start();
    speak(device);

    expect(boundaries(device)).toHaveLength(0);
  });
});
