import { describe, expect, it, vi } from "vitest";
import {
  judgeEcho, LEAK_RATIO, NOISE_FLOOR, rms, runEchoProbe, VOICE_RATIO, type EchoProbeDeps,
} from "./echoProbe";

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
  it("passes only when the voice gets through while audio plays", () => {
    const report = judgeEcho(0.01, 0.011, 0.2);
    expect(report.verdict).toBe("ok");
    expect(report.voiceRatio).toBeGreaterThanOrEqual(VOICE_RATIO);
  });

  it("refuses to pass when only the silent segment was measured", () => {
    // 这正是"播放期能量 0.3 倍"那种结果：看起来干净，但分不清是 AEC 好还是麦克风被压住。
    const report = judgeEcho(0.01, 0.003, null);
    expect(report.verdict).toBe("unknown");
    expect(report.voiceRatio).toBeNull();
  });

  it("calls out a suppressed microphone even though the echo looks quiet", () => {
    const report = judgeEcho(0.01, 0.003, 0.004);
    expect(report.verdict).toBe("muted");
    expect(report.voiceRatio).toBeLessThan(VOICE_RATIO);
  });

  it("reports a leak once the echo doubles the floor", () => {
    expect(judgeEcho(0.01, 0.01 * LEAK_RATIO, 0.2).verdict).toBe("leak");
    expect(judgeEcho(0.01, 0.05, 0.2).verdict).toBe("leak");
  });

  it("prefers leak over everything when echo is loud", () => {
    // 回声大到能触发 VAD 时，人声是否穿透已经不重要了。
    expect(judgeEcho(0.01, 0.05, 0.001).verdict).toBe("leak");
  });

  it("refuses to judge in a room too quiet for the ratio to mean anything", () => {
    const report = judgeEcho(NOISE_FLOOR / 2, 0.05, 0.2);
    expect(report.verdict).toBe("unknown");
    expect(report.ratio).toBeGreaterThan(LEAK_RATIO);
  });

  it("treats a dead-silent baseline as unknown rather than a leak", () => {
    expect(judgeEcho(0, 0.05, 0.2).verdict).toBe("unknown");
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
  it("measures a quiet baseline, prepares audio, then measures both playing segments", async () => {
    const measure = vi.fn()
      .mockResolvedValueOnce(0.01)
      .mockResolvedValueOnce(0.011)
      .mockResolvedValueOnce(0.2);
    const play = vi.fn(async () => undefined);
    const preparePlayback = vi.fn(async () => play);
    const report = await runEchoProbe(deps({ measure, preparePlayback }), new AbortController().signal);
    expect(measure).toHaveBeenCalledTimes(3);
    expect(preparePlayback).toHaveBeenCalledTimes(1);
    expect(play).toHaveBeenCalledTimes(1);
    expect(report.completed).toBe(true);
    expect(report.verdict).toBe("ok");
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
    expect(order).toEqual(["measure:600", "prepare", "play", "measure:1200", "measure:1400"]);
  });

  it("tells the interface which phase it is in so the user knows when to talk", async () => {
    const phases: string[] = [];
    await runEchoProbe(
      deps({ onPhase: (phase) => phases.push(phase) }),
      new AbortController().signal,
    );
    expect(phases).toEqual(["silence", "echo", "speak"]);
  });

  it("still reports a result when playback fails", async () => {
    const report = await runEchoProbe(
      deps({ preparePlayback: vi.fn(async () => async () => Promise.reject(new Error("no audio device"))) }),
      new AbortController().signal,
    );
    expect(report.completed).toBe(true);
    expect(report.verdict).toBe("muted");
  });

  it("draws no conclusion when the probe audio cannot be prepared", async () => {
    const report = await runEchoProbe(
      deps({ preparePlayback: vi.fn(async () => Promise.reject(new Error("tts down"))) }),
      new AbortController().signal,
    );
    expect(report.completed).toBe(false);
    expect(report.verdict).toBe("unknown");
  });

  it("marks the run incomplete when the probe is cancelled partway", async () => {
    const controller = new AbortController();
    const measure = vi.fn(async (duration: number) => {
      if (duration === 1200) controller.abort();
      return 0.01;
    });
    const report = await runEchoProbe(deps({ measure }), controller.signal);
    expect(report.completed).toBe(false);
    expect(report.verdict).toBe("unknown");
  });
});
