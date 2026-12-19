import { describe, expect, it, vi } from "vitest";
import { selectEyeExpression } from "./companionEyeExpression";
import { EMOTION_BASELINE, applyEmotionEvent, neutralEmotion, type EmotionState } from "./companionEmotion";
import type { RobotEmotion, RobotMood } from "./companionStatusText";

const quiet: RobotMood = { emotion: "idle", state: "已停止", marquee: "已停止", attention: false };
const eye = (idleSeconds: number, patch: Partial<Parameters<typeof selectEyeExpression>[0]> = {}) =>
  selectEyeExpression({ mood: quiet, elapsed: 1, hovered: false, reducedMotion: false, idleSeconds, ...patch });
/** 连打同一个事件，模拟「同一轮里连着发生」。 */
const stress = (event: Parameters<typeof applyEmotionEvent>[1], times: number): EmotionState => {
  let state = neutralEmotion(0);
  for (let i = 0; i < times; i += 1) state = applyEmotionEvent(state, event, 0);
  return state;
};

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
    expect(eye(600, { hovered: true })).toBe("sleep");
    expect(eye(0, { hovered: true })).toBe("happy");
    expect(eye(0, { hovered: true, elapsed: 6.2 })).toBe("wink");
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

  it("减少动态不额外换表情，但保留困倦/睡眠和唤醒反馈", () => {
    expect(eye(0, { reducedMotion: true })).toBe("idle");
    expect(eye(100, { reducedMotion: true })).toBe("drowsy");
    expect(eye(200, { reducedMotion: true })).toBe("sleep");
    expect(eye(200, { hovered: true, reducedMotion: true })).toBe("sleep");
    expect(eye(0, { hovered: true, reducedMotion: true })).toBe("happy");
  });
});

describe("emotion driven expression", () => {
  it("未提供空闲动画时，仍由真实情绪决定眼神", () => {
    // 同一份情绪状态，换任何 elapsed 都得到同一个眼神（改前这里是定时轮播）。
    const calm = neutralEmotion(0);
    const samples = [0, 6.5, 12.5, 20.5, 24.8, 30.5, 36.5, 42.8, 48.5, 54.5].map((elapsed) =>
      eye(0, { elapsed, emotion: calm }));
    expect(new Set(samples)).toEqual(new Set(["idle"]));
  });

  it.each(["idle", "listening"] as const)("%s清醒空闲时采用随机眼型，静止悬停也允许变化", (voice) => {
    const idleExpressionAt = vi.fn(() => "dizzy" as const);
    expect(eye(10, { voice, idleExpressionAt })).toBe("dizzy");
    expect(eye(10, { voice, hovered: true, idleExpressionAt })).toBe("dizzy");
    expect(eye(10, { mood: { ...quiet, emotion: "happy" }, idleExpressionAt })).toBe("dizzy");
  });

  it("空闲随机不覆盖实际互动、真实情绪、告警、困倦、睡眠或减少动态偏好", () => {
    const idleExpressionAt = vi.fn(() => "dizzy" as const);
    expect(eye(10, { voice: "speaking", idleExpressionAt })).toBe("curious");
    expect(eye(10, { voice: "thinking", idleExpressionAt })).toBe("focused");
    expect(eye(10, { voice: "listening", userSpeaking: true, idleExpressionAt })).toBe("attentive");
    expect(eye(10, { emotion: stress("tool_failed", 3), idleExpressionAt })).toBe("furious");
    expect(eye(10, { mood: { ...quiet, attention: true, emotion: "surprised" }, idleExpressionAt })).toBe("surprised");
    expect(eye(90, { idleExpressionAt })).toBe("drowsy");
    expect(eye(180, { idleExpressionAt })).toBe("sleep");
    expect(eye(10, { reducedMotion: true, idleExpressionAt })).toBe("idle");
    expect(eye(0, { hovered: true, idleExpressionAt })).toBe("happy");
    expect(idleExpressionAt).not.toHaveBeenCalled();
  });

  it("工具连续失败会把表情推到冷脸与到顶", () => {
    expect(eye(0, { emotion: stress("tool_failed", 1) })).toBe("puzzled");
    expect(eye(0, { emotion: stress("tool_failed", 2) })).toBe("glare");
    expect(eye(0, { emotion: stress("tool_failed", 3) })).toBe("furious");
  });

  it("一步成功就有好脸色", () => {
    expect(eye(0, { emotion: stress("tool_completed", 2) })).toBe("happy");
  });

  it("语音阶段决定对话中的眼神", () => {
    const calm = neutralEmotion(0);
    expect(eye(0, { emotion: calm, voice: "listening" })).toBe("attentive");
    expect(eye(0, { emotion: calm, voice: "thinking" })).toBe("focused");
    expect(eye(0, { emotion: calm, voice: "speaking" })).toBe("curious");
  });

  it.each(["listening", "thinking", "speaking"] as const)("%s持续对话超过三分钟仍清醒，悬停不盖掉语音眼神", (voice) => {
    const expected = { listening: "attentive", thinking: "focused", speaking: "curious" }[voice];
    for (const idleSeconds of [90, 180, 600]) {
      expect(eye(idleSeconds, { voice, userSpeaking: true })).toBe(expected);
      expect(eye(idleSeconds, { voice, userSpeaking: true, hovered: true })).toBe(expected);
    }
    expect(eye(600, { voice: "idle" })).toBe("sleep");
  });

  it.each(["idle", "listening"] as const)("%s无人说话或静止悬停也会困倦、睡眠", (voice) => {
    expect(eye(90, { voice, hovered: true })).toBe("drowsy");
    expect(eye(180, { voice, hovered: true })).toBe("sleep");
    expect(eye(180, { voice, reducedMotion: true })).toBe("sleep");
    // 新的实际互动会先重置计时，再给出倾听/悬停回应。
    expect(eye(0, { voice: "listening", userSpeaking: true })).toBe("attentive");
  });

  it("睡眠只由无交互时长决定：情绪再强也不会把睡着的机器人叫醒或反过来", () => {
    expect(eye(200, { emotion: stress("tool_failed", 3) })).toBe("sleep");
    expect(eye(100, { emotion: stress("tool_completed", 3) })).toBe("drowsy");
  });

  it("紧急状态（需介入/被阻塞）优先于内在情绪", () => {
    const mood = { ...quiet, emotion: "surprised" as const, attention: true };
    expect(eye(0, { mood, emotion: stress("tool_completed", 3) })).toBe("surprised");
  });

  it("desire 给的 happy 在情绪平静时仍是下限", () => {
    const mood = { ...quiet, emotion: "happy" as const };
    expect(eye(0, { mood, emotion: neutralEmotion(0) })).toBe("happy");
    // 情绪更活跃时由情绪接管。
    expect(eye(0, { mood, emotion: stress("tool_failed", 3) })).toBe("furious");
  });

  it("缺省情绪等价于基线", () => {
    expect(eye(0)).toBe(eye(0, { emotion: { ...EMOTION_BASELINE, at: 0 } }));
  });
});
