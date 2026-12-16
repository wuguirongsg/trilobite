// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { changeDetector, changed, cameraChanged } from "./changes";

const sample = (sequence: number, points = 0, offset = 0, session = "s") => {
  const pixels = new Uint8ClampedArray(384 * 216 * 4);
  for (let n = 0; n < points; n++) pixels[4 * (offset + 384 * Math.floor(n / 8) + n % 8)] = 180;
  return { frame: { sequence, jpeg: String(sequence), capturedAt: sequence * 250, session }, pixels };
};

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

it("camera ignores exposure and sensor noise while preserving a phone-sized local movement", () => {
  const a = new Uint8ClampedArray(384 * 216 * 4).fill(120);
  const exposure = new Uint8ClampedArray(a).fill(132);
  const noise = new Uint8ClampedArray(a);
  for (let i = 0; i < noise.length; i++) noise[i] += i % 7 - 3;
  const phone = new Uint8ClampedArray(a);
  for (let y = 30; y < 90; y++) for (let x = 100; x < 150; x++)
    for (let c = 0; c < 3; c++) phone[(y * 384 + x) * 4 + c] += 80;
  expect(cameraChanged(a, exposure)).toBe(false);
  expect(cameraChanged(a, noise)).toBe(false);
  expect(cameraChanged(a, phone)).toBe(true);
  expect(cameraChanged(phone, a)).toBe(true);
});

it("suppresses static and cursor pixels but preserves small local red text changes", () => {
  const baseline = sample(1).pixels;
  expect(changed(baseline, sample(2).pixels)).toBe(false);
  expect(changed(baseline, sample(3, 5).pixels)).toBe(false);
  expect(changed(baseline, sample(4, 15).pixels)).toBe(true);
});

it("settles without a second screen frame, merges scrolling and cancels a flash", () => {
  const emit = vi.fn();
  const d = changeDetector(emit);
  d.push(sample(1));
  d.push(sample(2, 32));
  vi.advanceTimersByTime(250);
  d.push(sample(3));
  vi.advanceTimersByTime(800);
  expect(emit).not.toHaveBeenCalled();
  for (let i = 4; i <= 7; i++) {
    d.push(sample(i, 32, i * 8));
    vi.advanceTimersByTime(250);
  }
  vi.advanceTimersByTime(600);
  expect(emit).toHaveBeenCalledWith({ before: sample(1).frame, after: sample(7).frame });
  d.push(sample(8, 32, 56));
  vi.advanceTimersByTime(3000);
  expect(emit).toHaveBeenCalledTimes(1);
});

it("caps continuous motion, drops old samples and clears timers on stop or source change", () => {
  const emit = vi.fn();
  const d = changeDetector(emit);
  for (let i = 0; i < 12; i++) {
    d.push(sample(i, 32, i * 8));
    vi.advanceTimersByTime(250);
  }
  expect(emit).toHaveBeenCalledTimes(1);
  d.push(sample(0, 0, 0, "next"));
  d.push(sample(0, 30, 0, "next"));
  vi.advanceTimersByTime(3000);
  d.push(sample(1, 30, 0, "next"));
  d.stop();
  vi.advanceTimersByTime(3000);
  expect(emit).toHaveBeenCalledTimes(1);
});

it("keeps idle time quiet, then separates 20 synthetic edits from 20 cursor pulses", () => {
  const emit = vi.fn();
  const d = changeDetector(emit);
  d.push(sample(0));
  vi.advanceTimersByTime(30 * 60_000);
  expect(emit).not.toHaveBeenCalled();
  for (let i = 0; i < 20; i++) {
    const base = i * 4;
    d.push(sample(base + 1, 4, i * 8));
    vi.advanceTimersByTime(1000);
    d.push(sample(base + 2));
    vi.advanceTimersByTime(1000);
    d.push(sample(base + 3, 24, i * 8));
    vi.advanceTimersByTime(1000);
    d.push(sample(base + 4));
    vi.advanceTimersByTime(1000);
  }
  expect(emit.mock.calls.map(([c]) => c.after.sequence)).toEqual(
    Array.from({ length: 20 }, (_, i) => [4 * i + 3, 4 * i + 4]).flat(),
  );
  d.stop();
});
