import { expect, it, vi } from "vitest";
import { analyzeChanges, type Finding } from "./analysis";

const target = { id: "id", name: "test" };
const frame = (sequence: number) => ({ session: "s", sequence, jpeg: String(sequence), capturedAt: sequence * 250 });
const change = (n: number) => ({ before: frame(n), after: frame(n + 1) });
const found: Finding = { state: "match", summary: "failed" };

it("limits repeated cloud judgments to one every three seconds and cancels the waiting timer", async () => {
  vi.useFakeTimers();
  try {
    const run = vi.fn(async () => found), review = vi.fn();
    const queue = analyzeChanges({ ...target, engine: "jev" }, "phone", 20, review, vi.fn(), run);
    queue.push(change(1));
    await vi.advanceTimersByTimeAsync(100);
    queue.push(change(2));
    queue.push(change(3));
    expect(run).toHaveBeenCalledTimes(1);
    expect(review).toHaveBeenCalledWith(change(2), "skipped");
    await vi.advanceTimersByTimeAsync(2900);
    expect(run).toHaveBeenCalledTimes(2);
    queue.push(change(4));
    queue.stop();
    await vi.advanceTimersByTimeAsync(5000);
    expect(run).toHaveBeenCalledTimes(2);
    expect(vi.getTimerCount()).toBe(0);
  } finally { vi.useRealTimers(); }
});

it("only sends the newest waiting pair, records gaps and respects the limit", async () => {
  const review = vi.fn(), count = vi.fn();
  const run = vi.fn(async () => found);
  const queue = analyzeChanges(target, "error", 2, review, count, run);
  expect(run).not.toHaveBeenCalled();
  for (const n of [1, 2, 3]) queue.push(change(n));
  expect(run).toHaveBeenCalledTimes(1);
  expect(review).toHaveBeenCalledWith(change(2), "skipped");
  await Promise.resolve();
  await Promise.resolve();
  queue.push(change(4));
  expect(run).toHaveBeenCalledTimes(2);
  expect(run).toHaveBeenLastCalledWith(change(3), target, "error", expect.any(AbortSignal));
  expect(count).toHaveBeenLastCalledWith(2);
  expect(review).toHaveBeenCalledWith(change(4), "skipped");
  expect(review).toHaveBeenCalledWith(change(3), found);
});

it("cancels pending pairs, ignores late matches and cannot be restarted by push", async () => {
  const review = vi.fn();
  const run = vi.fn(async () => found);
  const queue = analyzeChanges(target, "error", 5, review, vi.fn(), run);
  queue.push(change(1));
  queue.push(change(2));
  queue.stop();
  queue.push(change(3));
  await Promise.resolve();
  expect(run).toHaveBeenCalledTimes(1);
  expect(run).toHaveBeenCalledWith(change(1), target, "error", expect.objectContaining({ aborted: true }));
  expect(review).toHaveBeenCalledWith(change(1), "cancelled");
  expect(review).toHaveBeenLastCalledWith(change(2), "cancelled");
  expect(review).not.toHaveBeenCalledWith(change(1), found);
});

it("pauses on network/model errors and does not retry", async () => {
  const review = vi.fn();
  const run = vi.fn(async () => { throw new Error("offline"); });
  const queue = analyzeChanges(target, "error", 5, review, vi.fn(), run);
  queue.push(change(1));
  queue.push(change(2));
  await Promise.resolve();
  queue.push(change(3));
  expect(run).toHaveBeenCalledTimes(1);
  expect(review).toHaveBeenCalledWith(change(1), "failed");
  expect(review).toHaveBeenCalledWith(change(2), "skipped");
  expect(review).toHaveBeenLastCalledWith(change(3), "skipped");
});
