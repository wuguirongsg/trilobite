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
    play: vi.fn(async () => undefined),
    ...overrides,
  };
}

describe("runEchoProbe", () => {
  it("measures a quiet baseline first and then measures while audio plays", async () => {
    const measure = vi.fn().mockResolvedValueOnce(0.01).mockResolvedValueOnce(0.03);
    const play = vi.fn(async () => undefined);
    const report = await runEchoProbe(deps({ measure, play }), new AbortController().signal);
    expect(measure).toHaveBeenCalledTimes(2);
    expect(play).toHaveBeenCalledTimes(1);
    expect(report.completed).toBe(true);
    expect(report.verdict).toBe("leak");
  });

  it("starts measuring and playing together instead of serially", async () => {
    const order: string[] = [];
    const measure = vi.fn(async (duration: number) => {
      order.push(`measure:${duration}`);
      return 0.01;
    });
    const play = vi.fn(async () => {
      order.push("play");
    });
    await runEchoProbe(deps({ measure, play }), new AbortController().signal);
    // 底噪测量先单独跑，之后测量与播放同时发起。
    expect(order[0]).toBe("measure:600");
    expect(order.slice(1)).toEqual(["measure:1500", "play"]);
  });

  it("still reports a result when playback fails", async () => {
    const report = await runEchoProbe(
      deps({ play: vi.fn(async () => Promise.reject(new Error("no audio device"))) }),
      new AbortController().signal,
    );
    expect(report.completed).toBe(true);
    expect(report.verdict).toBe("ok");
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
