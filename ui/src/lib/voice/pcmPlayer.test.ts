import { describe, expect, it, vi } from "vitest";
import { PcmPlayer } from "./pcmPlayer";

function audioContext() {
  const sources: { onended: (() => void) | null; start: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn>; disconnect: ReturnType<typeof vi.fn>; buffer: unknown }[] = [];
  const context = {
    currentTime: 0, destination: {},
    createBuffer: vi.fn((_channels, length: number, rate: number) => ({
      duration: length / rate, getChannelData: () => new Float32Array(length),
    })),
    createBufferSource: () => {
      const source = { onended: null as (() => void) | null, buffer: null as unknown,
        connect: vi.fn(), start: vi.fn(), stop: vi.fn(), disconnect: vi.fn() };
      sources.push(source);
      return source;
    },
  };
  return { context, sources };
}

describe("PCM streaming playback", () => {
  it("schedules adjacent chunks and acknowledges only fully played sentences", async () => {
    const { context, sources } = audioContext();
    const state = vi.fn(), complete = vi.fn();
    const player = new PcmPlayer(context as unknown as AudioContext, state);
    await player.append(new Uint8Array(9600), new AbortController().signal);
    player.markSentence(complete);
    expect(sources).toHaveLength(2);
    expect(sources[0].start).toHaveBeenCalledWith(0.01);
    expect(sources[1].start).toHaveBeenCalledWith(0.11);
    context.currentTime = 0.11;
    sources[0].onended?.();
    expect(complete).not.toHaveBeenCalled();
    context.currentTime = 0.21;
    sources[1].onended?.();
    expect(complete).toHaveBeenCalledOnce();
    expect(player.playing).toBe(false);
    expect(state.mock.calls).toEqual([[true], [false]]);
  });

  it("confirms the last ended node even when the audio clock trails its scheduled end", async () => {
    const { context, sources } = audioContext();
    const player = new PcmPlayer(context as unknown as AudioContext, vi.fn());
    const complete = vi.fn();
    await player.append(new Uint8Array(9600), new AbortController().signal);
    player.markSentence(complete);
    context.currentTime = 0.11;
    sources[0].onended?.();
    expect(complete).not.toHaveBeenCalled();
    context.currentTime = 0.207333333333;
    sources[1].onended?.();
    expect(player.playing).toBe(false);
    expect(complete).toHaveBeenCalledOnce();
  });

  it("confirms a marker registered after its last node already ended despite clock rounding", async () => {
    const { context, sources } = audioContext();
    const player = new PcmPlayer(context as unknown as AudioContext, vi.fn());
    await player.append(new Uint8Array(4800), new AbortController().signal);
    context.currentTime = 0.107333333333;
    sources[0].onended?.();
    const complete = vi.fn();
    player.markSentence(complete);
    expect(complete).toHaveBeenCalledOnce();
  });

  it("uses each sentence's node boundary and waits for every prior ended callback", async () => {
    const { context, sources } = audioContext();
    const player = new PcmPlayer(context as unknown as AudioContext, vi.fn());
    const first = vi.fn(), second = vi.fn();
    const signal = new AbortController().signal;
    await player.append(new Uint8Array(9600), signal);
    player.markSentence(first);
    await player.append(new Uint8Array(4800), signal);
    player.markSentence(second);
    context.currentTime = 1; // Time alone cannot prove any node played.
    sources[1].onended?.();
    expect(first).not.toHaveBeenCalled();
    expect(second).not.toHaveBeenCalled();
    sources[0].onended?.();
    expect(first).toHaveBeenCalledOnce();
    expect(second).not.toHaveBeenCalled();
    expect(player.playing).toBe(true);
    sources[2].onended?.();
    expect(second).toHaveBeenCalledOnce();
  });

  it("ignores late ended callbacks after stop, including when a new generation is playing", async () => {
    const { context, sources } = audioContext();
    const player = new PcmPlayer(context as unknown as AudioContext, vi.fn());
    const first = vi.fn(), second = vi.fn();
    const signal = new AbortController().signal;
    await player.append(new Uint8Array(4800), signal);
    player.markSentence(first);
    const stale = sources[0].onended!;
    player.stop();
    await player.append(new Uint8Array(4800), signal);
    player.markSentence(second);
    stale();
    expect(first).not.toHaveBeenCalled();
    expect(second).not.toHaveBeenCalled();
    expect(player.playing).toBe(true);
    sources[1].onended?.();
    expect(second).toHaveBeenCalledOnce();
  });

  it("stops scheduled output immediately and discards unheard acknowledgements", async () => {
    const { context, sources } = audioContext();
    const player = new PcmPlayer(context as unknown as AudioContext, vi.fn());
    const complete = vi.fn();
    const controller = new AbortController();
    await player.append(new Uint8Array(4800), controller.signal);
    player.markSentence(complete);
    player.stop();
    expect(sources[0].stop).toHaveBeenCalledOnce();
    expect(sources[0].onended).toBeNull();
    expect(complete).not.toHaveBeenCalled();
    expect(player.playing).toBe(false);
    controller.abort();
    await player.append(new Uint8Array(4800), controller.signal);
    expect(sources).toHaveLength(1);
  });
});
