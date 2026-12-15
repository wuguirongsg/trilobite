// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { startSource, type OpenSource, type Reader } from "./source";

afterEach(() => { vi.useRealTimers(); });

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
