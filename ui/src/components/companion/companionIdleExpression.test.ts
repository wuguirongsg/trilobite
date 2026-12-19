import { describe, expect, it, vi } from "vitest";
import { createIdleExpressionPlayer, IDLE_EXPRESSIONS } from "./companionIdleExpression";

describe("idle expression variety", () => {
  it("holds an eye shape across frames, then changes at a bounded interval", () => {
    const random = vi.fn(() => 0.5);
    const next = createIdleExpressionPlayer(random);
    const first = next(100);
    const calls = random.mock.calls.length;
    for (const time of [100.01, 101, 103.9, 105.49]) expect(next(time)).toBe(first);
    expect(random).toHaveBeenCalledTimes(calls);
    expect(next(105.5)).not.toBe(first);
  });

  it("visits every awake shape before reusing any, including across shuffle boundaries", () => {
    const next = createIdleExpressionPlayer(() => 0.25);
    const seen = Array.from({ length: IDLE_EXPRESSIONS.length * 3 }, (_, i) => next(i * 8));
    for (let start = 0; start < seen.length; start += IDLE_EXPRESSIONS.length) {
      expect(new Set(seen.slice(start, start + IDLE_EXPRESSIONS.length))).toEqual(new Set(IDLE_EXPRESSIONS));
    }
    expect(seen.every((item, i) => i === 0 || item !== seen[i - 1])).toBe(true);
    expect(seen).not.toContain("sleep");
    expect(seen).not.toContain("drowsy");
    expect(seen).not.toContain("loading");
  });

  it("keeps each robot independent and resumes after a long hidden period with one change", () => {
    const random = vi.fn(() => 0.25);
    const first = createIdleExpressionPlayer(random);
    const second = createIdleExpressionPlayer(() => 0.75);
    const a = Array.from({ length: 10 }, (_, i) => first(i * 8));
    const b = Array.from({ length: 10 }, (_, i) => second(i * 8));
    expect(a).not.toEqual(b);
    const calls = random.mock.calls.length;
    const resumed = first(10_000);
    expect(random.mock.calls.length - calls).toBe(1);
    expect(first(10_001)).toBe(resumed);
  });
});
