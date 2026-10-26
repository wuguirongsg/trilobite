import { describe, expect, it } from "vitest";
import { rmsOf, sliceFrames } from "./loop";

/** 造一段 16kHz 单声道 s16le：给定振幅与采样数。 */
function pcm(amplitude: number, samples: number): ArrayBuffer {
  const bytes = new ArrayBuffer(samples * 2);
  const view = new Int16Array(bytes);
  view.fill(amplitude);
  return bytes;
}

describe("sliceFrames", () => {
  it("splits a 200ms packet into four 50ms frames", () => {
    // worklet 每 200ms 吐一个包，VAD 却按 50ms 决策，这里必须切齐。
    const frames = sliceFrames(pcm(0, 3200));
    expect(frames).toHaveLength(4);
    expect(frames.every((frame) => frame.byteLength === 1600)).toBe(true);
  });

  it("keeps a short tail as its own frame instead of dropping it", () => {
    // 末尾不足一帧直接丢掉的话，每句话的最后几十毫秒就永远发不出去。
    const frames = sliceFrames(pcm(0, 3200 + 400));
    expect(frames).toHaveLength(5);
    expect(frames[4].byteLength).toBe(800);
  });

  it("returns nothing for an empty packet", () => {
    expect(sliceFrames(new ArrayBuffer(0))).toEqual([]);
  });

  it("never emits an odd-length frame, which the server rejects outright", () => {
    // s16le 是 2 字节一个样本：奇数字节既算不出 RMS，发出去还会让整条连接判无效。
    const frames = sliceFrames(new ArrayBuffer(1601));
    expect(frames).toHaveLength(1);
    expect(frames[0].byteLength).toBe(1600);
  });
});

describe("rmsOf", () => {
  it("reports the amplitude of a steady signal", () => {
    expect(rmsOf(pcm(16384, 800))).toBeCloseTo(0.5, 3);
  });

  it("reports silence as zero so VAD can treat it as a floor sample", () => {
    expect(rmsOf(pcm(0, 800))).toBe(0);
  });

  it("measures a half-loud signal lower than a full one", () => {
    expect(rmsOf(pcm(8192, 800))).toBeLessThan(rmsOf(pcm(32767, 800)));
  });

  it("survives an empty frame without dividing by zero", () => {
    expect(rmsOf(new ArrayBuffer(0))).toBe(0);
  });
});
