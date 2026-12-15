// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { openLocal, startSource, type OpenSource, type Reader } from "./source";

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

it("rejects a whole monitor chosen for a window request, without opening the microphone", async () => {
  const stop = vi.fn();
  const track = { stop, getSettings: () => ({ displaySurface: "monitor" }) };
  const getDisplayMedia = vi.fn(async () => ({
    getVideoTracks: () => [track], getTracks: () => [track], getAudioTracks: () => [],
  }));
  vi.stubGlobal("navigator", { mediaDevices: { getDisplayMedia } });
  await expect(openLocal({ kind: "window" }, "session", new AbortController().signal)).rejects.toThrow("ended");
  expect(getDisplayMedia).toHaveBeenCalledWith({ video: true, audio: false });
  expect(stop).toHaveBeenCalledOnce();
});

it("refuses unexpected audio tracks from a camera adapter and closes all tracks", async () => {
  const video = { stop: vi.fn() }, audio = { stop: vi.fn() };
  const getUserMedia = vi.fn(async () => ({
    getVideoTracks: () => [video], getAudioTracks: () => [audio], getTracks: () => [video, audio],
  }));
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
  await expect(openLocal({ kind: "camera" }, "session", new AbortController().signal)).rejects.toThrow("ended");
  expect(getUserMedia).toHaveBeenCalledWith({ video: true, audio: false });
  expect(video.stop).toHaveBeenCalledOnce();
  expect(audio.stop).toHaveBeenCalledOnce();
});

it("disposes an adapter even when the picker completes after cancellation", async () => {
  let resolve!: (r: Reader) => void;
  const reader = { close: vi.fn(async () => {}), next: vi.fn(async () => null) };
  const ended = vi.fn();
  const stop = startSource({ kind: "window" }, vi.fn(), ended, () =>
    new Promise<Reader>(r => { resolve = r; }));
  stop();
  resolve(reader);
  await Promise.resolve();
  expect(reader.close).toHaveBeenCalledTimes(1);
  expect(reader.next).not.toHaveBeenCalled();
  expect(ended).not.toHaveBeenCalled();
});

it("keeps at most one read in flight, drops a late frame and closes once", async () => {
  vi.useFakeTimers();
  const read = vi.fn(async () => {
    await new Promise(resolve => window.setTimeout(resolve, 1000));
    return { jpeg: "old", capturedAt: 7 };
  });
  const close = vi.fn(async () => {});
  const onFrame = vi.fn();
  const stop = startSource({ kind: "display" }, onFrame, vi.fn(), async () => ({ next: read, close }));
  await vi.advanceTimersByTimeAsync(900);
  stop(); stop();
  await vi.advanceTimersByTimeAsync(1000);
  expect(close).toHaveBeenCalledTimes(1);
  expect(read).toHaveBeenCalledTimes(1);
  expect(onFrame).not.toHaveBeenCalled();
});

it("supports a registered stream adapter and ends on disconnect without source fallback", async () => {
  vi.useFakeTimers();
  const onFrame = vi.fn();
  const end = vi.fn();
  const close = vi.fn(async () => {});
  const open: OpenSource = async source => {
    expect(source).toEqual({ kind: "stream", sourceId: "test" });
    let i = 0;
    return { close, async next() {
      if (i++ === 0) return null;
      if (i === 2) return { jpeg: "test", capturedAt: 42 };
      throw new Error("dropped");
    } };
  };
  startSource({ kind: "stream", sourceId: "test" }, onFrame, end, open);
  await vi.advanceTimersByTimeAsync(1000);
  expect(onFrame).toHaveBeenCalledWith({ jpeg: "test", capturedAt: 42, sequence: 1, session: expect.any(String) });
  expect(end).toHaveBeenCalledWith("ended");
  expect(close).toHaveBeenCalledTimes(1);
});

it("clears every poll and deadline over 20 start/stop cycles", async () => {
  vi.useFakeTimers();
  const emit = vi.fn(), end = vi.fn(), close = vi.fn(async () => {});
  const next = vi.fn(async () => ({ jpeg: "test", capturedAt: Date.now() }));
  for (let i = 0; i < 20; i++) {
    const stop = startSource({ kind: "camera" }, emit, end, async () => ({ next, close }));
    await vi.advanceTimersByTimeAsync(260);
    stop();
    expect(vi.getTimerCount()).toBe(0);
  }
  await vi.advanceTimersByTimeAsync(120_000);
  expect(end).not.toHaveBeenCalled();
  expect(next).toHaveBeenCalledTimes(40);
  expect(new Set(emit.mock.calls.map(([frame]) => frame.session)).size).toBe(20);
  expect(close).toHaveBeenCalledTimes(20);
});

it("times out a stalled read, closes the reader, and ignores late recovery", async () => {
  vi.useFakeTimers();
  const close = vi.fn(async () => {}), end = vi.fn(), emit = vi.fn();
  const next = async () => {
    await new Promise(r => setTimeout(r, 11_000));
    return { jpeg: "stale", capturedAt: 1 };
  };
  startSource({ kind: "display" }, emit, end, async () => ({ next, close }));
  await vi.advanceTimersByTimeAsync(12_000);
  expect(end).toHaveBeenCalledWith("ended");
  expect(close).toHaveBeenCalledOnce();
  expect(emit).not.toHaveBeenCalled();
  expect(vi.getTimerCount()).toBe(0);
});

it("ends a source that never produces its first frame", async () => {
  vi.useFakeTimers();
  const close = vi.fn(async () => {}), end = vi.fn();
  startSource({ kind: "display" }, vi.fn(), end, async () => ({ next: async () => null, close }));
  await vi.advanceTimersByTimeAsync(121_000);
  expect(end).toHaveBeenCalledWith("ended");
  expect(close).toHaveBeenCalledOnce();
  expect(vi.getTimerCount()).toBe(0);
});
