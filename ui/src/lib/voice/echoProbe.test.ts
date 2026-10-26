import { describe, expect, it, vi } from "vitest";
import { judgeEcho, LEAK_RATIO, NOISE_FLOOR, rms, runEchoProbe, type EchoProbeDeps } from "./echoProbe";

describe("rms", () => {
  it("is zero for silence", () => {
    expect(rms(new Float32Array(64))).toBe(0);
  });

  it("is one for a full-scale square wave and the amplitude for a constant signal", () => {
    expect(rms(Float32Array.from({ length: 8 }, (_, index) => (index % 2 ? -1 : 1)))).toBeCloseTo(1);
    expect(rms(new Float32Array(8).fill(0.25))).toBeCloseTo(0.25);
  });

  it("handles an empty buffer", () => {
    expect(rms(new Float32Array(0))).toBe(0);
  });
});

describe("judgeEcho", () => {
  it("passes when the playing level stays near the floor", () => {
    const report = judgeEcho(0.01, 0.012);
    expect(report.verdict).toBe("ok");
    expect(report.ratio).toBeCloseTo(1.2);
  });

  it("reports a leak once the playing level doubles the floor", () => {
    expect(judgeEcho(0.01, 0.01 * LEAK_RATIO).verdict).toBe("leak");
    expect(judgeEcho(0.01, 0.05).verdict).toBe("leak");
  });

  it("refuses to judge in a room too quiet for the ratio to mean anything", () => {
    const report = judgeEcho(NOISE_FLOOR / 2, 0.05);
    expect(report.verdict).toBe("unknown");
    expect(report.ratio).toBeGreaterThan(LEAK_RATIO);
  });

  it("treats a dead-silent baseline with sound present as unknown rather than a leak", () => {
    expect(judgeEcho(0, 0.05).verdict).toBe("unknown");
  });
});

function deps(overrides: Partial<EchoProbeDeps> = {}): EchoProbeDeps {
  return {
    measure: vi.fn(async () => 0.01),
    preparePlayback: vi.fn(async () => vi.fn(async () => undefined)),
    ...overrides,
  };
}

describe("runEchoProbe", () => {
  it("measures a quiet baseline, prepares audio, then measures while it plays", async () => {
    const measure = vi.fn().mockResolvedValueOnce(0.01).mockResolvedValueOnce(0.03);
    const play = vi.fn(async () => undefined);
    const preparePlayback = vi.fn(async () => play);
    const report = await runEchoProbe(deps({ measure, preparePlayback }), new AbortController().signal);
    expect(measure).toHaveBeenCalledTimes(2);
    expect(preparePlayback).toHaveBeenCalledTimes(1);
    expect(play).toHaveBeenCalledTimes(1);
    expect(report.completed).toBe(true);
    expect(report.verdict).toBe("leak");
  });

  it("prepares the audio before the playback window opens", async () => {
    // 合成延迟如果排在测量之内，窗口会落在还没出声的空档上，把漏音判成通过。
    const order: string[] = [];
    const measure = vi.fn(async (duration: number) => {
      order.push(`measure:${duration}`);
      return 0.01;
    });
    const preparePlayback = vi.fn(async () => {
      order.push("prepare");
      return async () => {
        order.push("play");
      };
    });
    await runEchoProbe(deps({ measure, preparePlayback }), new AbortController().signal);
    expect(order).toEqual(["measure:600", "prepare", "measure:1500", "play"]);
  });

  it("still reports a result when playback fails", async () => {
    const report = await runEchoProbe(
      deps({ preparePlayback: vi.fn(async () => async () => Promise.reject(new Error("no audio device"))) }),
      new AbortController().signal,
    );
    expect(report.completed).toBe(true);
    expect(report.verdict).toBe("ok");
  });

  it("draws no conclusion when the probe audio cannot be prepared", async () => {
    const report = await runEchoProbe(
      deps({ preparePlayback: vi.fn(async () => Promise.reject(new Error("tts down"))) }),
      new AbortController().signal,
    );
    expect(report.completed).toBe(false);
    expect(report.playingRms).toBe(0);
  });

  it("marks the run incomplete when the probe is cancelled partway", async () => {
    const controller = new AbortController();
    const measure = vi.fn(async (duration: number) => {
      if (duration === 1500) controller.abort();
      return 0.01;
    });
    const report = await runEchoProbe(deps({ measure }), controller.signal);
    expect(report.completed).toBe(false);
  });
});
