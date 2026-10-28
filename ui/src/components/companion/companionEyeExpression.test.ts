import { describe, expect, it } from "vitest";
import { selectEyeExpression } from "./companionEyeExpression";
import type { RobotEmotion, RobotMood } from "./companionStatusText";

const quiet: RobotMood = { emotion: "idle", state: "已停止", marquee: "已停止", attention: false };
const eye = (idleSeconds: number, patch: Partial<Parameters<typeof selectEyeExpression>[0]> = {}) =>
  selectEyeExpression({ mood: quiet, elapsed: 1, hovered: false, reducedMotion: false, idleSeconds, ...patch });

describe("companion rest and wake", () => {
  it("普通等待先清醒，再困倦，最后睡眠", () => {
    expect(eye(0)).toBe("idle");
    expect(eye(89.9)).toBe("idle");
    expect(eye(90)).toBe("drowsy");
    expect(eye(179.9)).toBe("drowsy");
    expect(eye(180)).toBe("sleep");
  });

  it("重新交互重置休息时长后恢复清醒，悬停立即回应", () => {
    expect(eye(600)).toBe("sleep");
    expect(eye(0)).toBe("idle");
    expect(eye(600, { hovered: true })).toBe("happy");
    expect(eye(600, { hovered: true, elapsed: 6.2 })).toBe("wink");
  });

  it.each<RobotEmotion>(["burning", "loading", "jiong", "angry", "surprised", "confused"])(
    "%s不会被长期无交互或悬停覆盖成睡眠/开心", (emotion) => {
      const mood = { ...quiet, emotion, attention: ["jiong", "angry", "surprised"].includes(emotion) };
      expect(eye(600, { mood, elapsed: 5, hovered: true })).toBe(emotion);
    },
  );

  it("工作中的专注轮换保留", () => {
    const mood = { ...quiet, emotion: "burning" as const };
    expect(eye(600, { mood, elapsed: 1 })).toBe("focused");
    expect(eye(600, { mood, elapsed: 5 })).toBe("burning");
  });

  it("清醒期保留新眼神，入睡后不再被轮换打断", () => {
    expect(eye(30, { elapsed: 24.8 })).toBe("dizzy");
    expect(eye(30, { elapsed: 42.8 })).toBe("pleading");
    expect(eye(100, { elapsed: 42.8 })).toBe("drowsy");
    expect(eye(200, { elapsed: 42.8 })).toBe("sleep");
  });

  it("减少动态不轮换表情，但保留困倦/睡眠和唤醒反馈", () => {
    expect(eye(0, { elapsed: 24.8, reducedMotion: true })).toBe("idle");
    expect(eye(100, { reducedMotion: true })).toBe("drowsy");
    expect(eye(200, { reducedMotion: true })).toBe("sleep");
    expect(eye(200, { hovered: true, reducedMotion: true })).toBe("happy");
  });
});
