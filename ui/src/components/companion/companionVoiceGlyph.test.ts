import { describe, expect, it } from "vitest";
import {
  LISTEN_RING_PERIOD,
  SPEAK_RING_PERIOD,
  VOICE_BAR_COUNT,
  ecgOffset,
  listenRing,
  speakRing,
  voiceBarHeight,
  voiceScreenMode,
} from "./companionVoiceGlyph";

describe("voiceScreenMode", () => {
  it("把六种会话阶段映射到三种屏幕形态", () => {
    expect(voiceScreenMode("idle")).toBe("idle");
    expect(voiceScreenMode("connecting")).toBe("listening");
    expect(voiceScreenMode("listening")).toBe("listening");
    expect(voiceScreenMode("thinking")).toBe("thinking");
    expect(voiceScreenMode("task")).toBe("thinking");
    expect(voiceScreenMode("speaking")).toBe("speaking");
  });
});

describe("ecgOffset", () => {
  it("全程落在 -1..1，主尖峰顶到上界、回落不过下界", () => {
    let min = Infinity;
    let max = -Infinity;
    for (let i = 0; i <= 1000; i += 1) {
      const value = ecgOffset(i / 1000);
      min = Math.min(min, value);
      max = Math.max(max, value);
    }
    expect(min).toBeGreaterThanOrEqual(-1);
    expect(max).toBeLessThanOrEqual(1);
    expect(min).toBeCloseTo(-1, 2);
    expect(max).toBeCloseTo(0.44, 5);
  });

  it("周期首尾回基线，负相位按周期回绕", () => {
    expect(ecgOffset(0)).toBe(0);
    expect(ecgOffset(1)).toBe(0);
    expect(ecgOffset(-0.5)).toBe(ecgOffset(0.5));
  });

  it("中段确实有起伏，不是一条平线", () => {
    const samples = [0.36, 0.4, 0.44, 0.48].map((phase) => ecgOffset(phase));
    expect(Math.max(...samples) - Math.min(...samples)).toBeGreaterThan(0.5);
  });
});

describe("listenRing", () => {
  it("半径由外向内单调收缩，透明度随之衰减", () => {
    const outer = 122;
    const inner = 42;
    const first = listenRing(0, 0, outer, inner);
    const middle = listenRing(LISTEN_RING_PERIOD / 4, 0, outer, inner);
    const last = listenRing(LISTEN_RING_PERIOD / 2 - 0.001, 0, outer, inner);
    expect(first.radius).toBeCloseTo(outer, 5);
    expect(middle.radius).toBeLessThan(first.radius);
    expect(last.radius).toBeLessThan(middle.radius);
    expect(last.radius).toBeGreaterThan(inner);
    expect(last.alpha).toBeLessThan(middle.alpha);
    expect(middle.alpha).toBeLessThan(first.alpha);
  });

  it("两圈错相半个行程：同一时刻一外一内", () => {
    const first = listenRing(0, 0, 122, 42);
    const second = listenRing(0, 1, 122, 42);
    expect(Math.abs(first.radius - second.radius)).toBeCloseTo(40, 5);
  });
});

describe("speakRing", () => {
  it("半径由内向外扩散，透明度随之衰减", () => {
    const inner = 66;
    const outer = 118;
    const first = speakRing(0, 0, inner, outer);
    const middle = speakRing(SPEAK_RING_PERIOD / 2, 0, inner, outer);
    const last = speakRing(SPEAK_RING_PERIOD - 0.001, 0, inner, outer);
    expect(first.radius).toBeCloseTo(inner, 5);
    expect(middle.radius).toBeGreaterThan(first.radius);
    expect(last.radius).toBeGreaterThan(middle.radius);
    expect(last.radius).toBeLessThanOrEqual(outer);
    expect(last.alpha).toBeLessThan(first.alpha);
  });

  it("两圈错相半个行程：同一时刻一近一远", () => {
    const first = speakRing(0, 0, 66, 118);
    const second = speakRing(0, 1, 66, 118);
    expect(Math.abs(first.radius - second.radius)).toBeCloseTo(26, 5);
  });
});

describe("voiceBarHeight", () => {
  it("每根竖条都落在上下界内", () => {
    for (let step = 0; step < 40; step += 1) {
      const elapsed = step * 0.05;
      for (let index = 0; index < VOICE_BAR_COUNT; index += 1) {
        const height = voiceBarHeight(index, elapsed, 20, 92);
        expect(height).toBeGreaterThanOrEqual(20);
        expect(height).toBeLessThanOrEqual(92);
      }
    }
  });

  it("中间竖条能到的高度高于最外侧", () => {
    const peak = (index: number) => Math.max(
      ...Array.from({ length: 120 }, (_, step) => voiceBarHeight(index, step * 0.05, 20, 92)),
    );
    expect(peak(2)).toBeGreaterThan(peak(0));
    expect(peak(2)).toBeGreaterThan(peak(4));
  });

  it("时间推进会产生跳动，不是静止高度", () => {
    const heights = [0, 0.1, 0.2, 0.3].map((elapsed) => voiceBarHeight(2, elapsed, 20, 92));
    expect(Math.max(...heights) - Math.min(...heights)).toBeGreaterThan(5);
  });
});
