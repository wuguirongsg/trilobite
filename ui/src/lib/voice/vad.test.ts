import { describe, expect, it } from "vitest";
import { DEFAULT_VAD_OPTIONS, VadGate } from "./vad";

/** 静默基线：房间安静时的麦克风能量。 */
const FLOOR = 0.004;

/** 按实测区间构造能量：回声约为底噪的 0.2 ~ 1.7 倍，人声约再高出 2.2 ~ 4.1 倍。 */
const echoLow = FLOOR * 0.2;
const echoHigh = FLOOR * 1.7;
const voiceOverLowEcho = echoLow * 4.1;
const voiceOverHighEcho = echoHigh * 4.1;

function feed(gate: VadGate, rms: number, frames: number) {
  const events: string[] = [];
  for (let index = 0; index < frames; index += 1) events.push(gate.push(rms));
  return events;
}

function last(events: string[]): string {
  return events[events.length - 1];
}

describe("VadGate in a quiet room", () => {
  it("does not decay into a hair trigger after prolonged near-silence", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    feed(gate, 0, 600);
    expect(gate.threshold).toBeGreaterThanOrEqual(0.003);
    expect(feed(gate, 0.0015, 10).every((event) => event === "silence")).toBe(true);
    expect(last(feed(gate, 0.01, 3))).toBe("started");
  });
  it("stays silent on steady background noise", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    expect(feed(gate, FLOOR, 40).every((event) => event === "silence")).toBe(true);
  });

  it("starts speaking only after enough consecutive loud frames", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    const events = feed(gate, FLOOR * 10, DEFAULT_VAD_OPTIONS.onsetFrames);
    expect(last(events)).toBe("started");
    expect(events.slice(0, -1).every((event) => event === "silence")).toBe(true);
  });

  it("ignores a single-frame spike so a cough does not open the microphone", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    gate.push(FLOOR * 10);
    expect(feed(gate, FLOOR, 5).every((event) => event === "silence")).toBe(true);
  });

  it("ends the utterance only after a sustained pause", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    feed(gate, FLOOR * 10, DEFAULT_VAD_OPTIONS.onsetFrames);
    // 自然停顿比释放窗口短，不应该被切成两句。
    expect(last(feed(gate, FLOOR, DEFAULT_VAD_OPTIONS.releaseFrames - 1))).toBe("speaking");
    expect(last(feed(gate, FLOOR, 1))).toBe("ended");
  });
});

describe("VadGate while the robot is speaking", () => {
  it("does not mistake strong echo for the user interrupting", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    gate.setPlaying(true);
    // 1.7 倍底噪的回声是最坏实测值，仍不应被当成插话。
    expect(feed(gate, echoHigh, 40).every((event) => event === "silence")).toBe(true);
  });

  it("does not turn an echo of the same loudness into an interruption", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    gate.setPlaying(true);
    feed(gate, echoHigh, 20);
    // 和播报一样响的东西只可能是它自己的回声：撑多久都不算插话。
    expect(feed(gate, echoHigh, 60).includes("interrupt")).toBe(false);
  });

  it("reports an interruption when the user is clearly louder than the echo", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    gate.setPlaying(true);
    feed(gate, echoHigh, 20);
    // 播报期 ASR 收不到声音，打断只能靠能量明显盖过播报，并要求持续够久。
    expect(last(feed(gate, voiceOverHighEcho, DEFAULT_VAD_OPTIONS.interruptFrames ?? 6))).toBe("interrupt");
  });

  it("calibrates to a quiet room where the echo is very low", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    gate.setPlaying(true);
    // 同一个门限在 0.2 倍的房间里会显得过高，基线自适应后应该照样听得见人声。
    feed(gate, echoLow, 40);
    expect(last(feed(gate, voiceOverLowEcho, DEFAULT_VAD_OPTIONS.interruptFrames ?? 6))).toBe("interrupt");
  });

  it("keeps the quiet baseline clean so playback does not deafen it afterwards", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    gate.setPlaying(true);
    feed(gate, echoHigh, 60);
    gate.setPlaying(false);
    // 播放期间的高残差不能污染静默基线，否则播完之后就再也听不到小声说话。
    expect(gate.noiseFloor).toBeCloseTo(FLOOR, 6);
    expect(last(feed(gate, FLOOR * 4, DEFAULT_VAD_OPTIONS.onsetFrames))).toBe("started");
  });

  it("absorbs the TTS onset instead of reporting an interruption", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    gate.setPlaying(true);
    const guard = DEFAULT_VAD_OPTIONS.playbackGuardFrames ?? 8;
    // 播报刚开始时播放基线还停在静默底噪上：起音（底噪 10 倍）必然超过门限，
    // 但保护窗口内只能校准基线。这一条正是「把自己说的话当成用户」的来源。
    expect(feed(gate, FLOOR * 10, guard).every((event) => event === "silence")).toBe(true);
    // 保护窗口结束后同一电平已经被基线吸收，门限追上播报电平，不会补报开口。
    expect(feed(gate, FLOOR * 10, 20).every((event) => event === "silence")).toBe(true);
  });

  it("still lets the user interrupt once the onset guard is over", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    gate.setPlaying(true);
    const guard = DEFAULT_VAD_OPTIONS.playbackGuardFrames ?? 8;
    feed(gate, FLOOR * 10, guard + 10);
    // 比播报更响的插话仍然要能打断，保护窗口不能把打断能力一起关掉。
    expect(last(feed(gate, FLOOR * 40, DEFAULT_VAD_OPTIONS.interruptFrames ?? 6))).toBe("interrupt");
  });

  it("exposes a threshold that tracks the active baseline", () => {
    const gate = new VadGate(DEFAULT_VAD_OPTIONS, FLOOR);
    const quiet = gate.threshold;
    gate.setPlaying(true);
    expect(gate.threshold).toBeCloseTo(quiet, 6);
    feed(gate, echoHigh, 80);
    expect(gate.threshold).toBeGreaterThan(quiet);
  });
});
