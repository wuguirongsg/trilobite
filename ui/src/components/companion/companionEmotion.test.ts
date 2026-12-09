import { describe, expect, it } from "vitest";
import {
  EMOTION_BASELINE, applyEmotionEvent, decayEmotion, emotionExpression, emotionIntensity,
  neutralEmotion, type EmotionState,
} from "./companionEmotion";

const at = (ms: number) => neutralEmotion(ms);
const high = (patch: Partial<EmotionState>, atMs = 0): EmotionState =>
  ({ ...EMOTION_BASELINE, at: atMs, ...patch } as EmotionState);
/** 事件连打：不推进时钟，模拟「同一轮里连着发生」。 */
const repeat = (state: EmotionState, event: Parameters<typeof applyEmotionEvent>[1], times: number) => {
  let next = state;
  for (let i = 0; i < times; i += 1) next = applyEmotionEvent(next, event, state.at);
  return next;
};

describe("emotion stimulus", () => {
  it("基线安静时映射成 idle，强度为零", () => {
    const state = at(0);
    expect(emotionExpression(state).expression).toBe("idle");
    expect(emotionIntensity(state)).toBe(0);
  });

  it("工具失败连续叠加：一次有压力，两次冷脸，三次到顶", () => {
    const once = repeat(at(0), "tool_failed", 1);
    expect(emotionExpression(once).expression).toBe("puzzled");
    const twice = repeat(at(0), "tool_failed", 2);
    expect(twice.tension).toBeGreaterThan(0.6);
    expect(twice.warmth).toBeLessThan(0.38);
    expect(emotionExpression(twice).expression).toBe("glare");
    const thrice = repeat(at(0), "tool_failed", 3);
    expect(thrice.tension).toBe(1);
    expect(emotionExpression(thrice).expression).toBe("furious");
  });

  it("工具成功累积成好心情，继续叠加到眼神发亮", () => {
    expect(emotionExpression(repeat(at(0), "tool_completed", 2)).expression).toBe("happy");
    const excited = repeat(at(0), "tool_completed", 4);
    expect(excited.warmth).toBe(1);
    expect(emotionExpression(excited).expression).toBe("sparkle");
  });

  it("一次成功把一次失败的压力压回去", () => {
    const failed = repeat(at(0), "tool_failed", 2);
    const recovered = applyEmotionEvent(failed, "tool_completed", 0);
    expect(recovered.tension).toBeLessThan(failed.tension);
    expect(recovered.warmth).toBeGreaterThan(failed.warmth);
  });

  it("被搭话会立刻抬头、专注上来", () => {
    const spoken = applyEmotionEvent(at(0), "user_spoke", 0);
    expect(spoken.focus).toBeGreaterThan(EMOTION_BASELINE.focus);
    expect(spoken.energy).toBeGreaterThan(EMOTION_BASELINE.energy);
  });

  it("各维都夹在 0..1", () => {
    const spent = repeat(at(0), "tool_failed", 40);
    expect(spent.tension).toBe(1);
    expect(spent.warmth).toBe(0);
  });
});

describe("emotion decay", () => {
  it("按半衰期向基线回归", () => {
    const peaked = high({ tension: 1, energy: 1, warmth: 0, focus: 1 }, 0);
    const half = decayEmotion(peaked, 7000); // tension 的半衰期就是 7s
    expect(half.tension).toBeCloseTo(EMOTION_BASELINE.tension + (1 - EMOTION_BASELINE.tension) / 2, 5);
    expect(half.energy).toBeGreaterThan(EMOTION_BASELINE.energy);
  });

  it("长时间之后回到基线", () => {
    const peaked = high({ tension: 1, energy: 1, warmth: 0, focus: 1 }, 0);
    const calm = decayEmotion(peaked, 60 * 60 * 1000);
    expect(calm.tension).toBeCloseTo(EMOTION_BASELINE.tension, 5);
    expect(calm.warmth).toBeCloseTo(EMOTION_BASELINE.warmth, 5);
    expect(emotionIntensity(calm)).toBeLessThan(0.001);
  });

  it("迟到的通知先衰减再计分，不按刚发生算", () => {
    const angry = high({ tension: 1, at: 0 });
    // 一分钟之后才到的一声 tool_completed：紧张早该散掉，只留下一点亲和。
    const late = applyEmotionEvent(angry, "tool_completed", 60_000);
    expect(late.tension).toBeLessThan(0.25);
    expect(late.warmth).toBeGreaterThan(EMOTION_BASELINE.warmth);
    expect(late.at).toBe(60_000);
  });

  it("时间不前进就不改变状态", () => {
    const state = high({ tension: 0.8 }, 5000);
    expect(decayEmotion(state, 5000)).toBe(state);
  });
});

describe("emotion to expression", () => {
  it("语音阶段压过平静情绪：听、想、说各有各的眼型", () => {
    expect(emotionExpression(at(0), { voice: "listening" }).expression).toBe("attentive");
    expect(emotionExpression(at(0), { voice: "thinking" }).expression).toBe("focused");
    expect(emotionExpression(at(0), { voice: "speaking" }).expression).toBe("curious");
    expect(emotionExpression(repeat(at(0), "tool_completed", 2), { voice: "speaking" }).expression)
      .toBe("attentive");
  });

  it("说话保留兴奋、压力与专注差异，普通亲和时睁眼交流", () => {
    const speaking = (patch: Partial<EmotionState>) => emotionExpression(high(patch), { voice: "speaking" }).expression;
    expect(speaking({ warmth: 0.58 })).toBe("attentive");
    expect(speaking({ warmth: 0.8, energy: 0.8 })).toBe("sparkle");
    expect(speaking({ tension: 0.4 })).toBe("puzzled");
    expect(speaking({ focus: 0.8 })).toBe("focused");
  });

  it.each([
    ["疑问", "curious"], ["惊喜", "surprised"], ["认真", "focused"],
    ["轻松", "attentive"], ["兴奋", "sparkle"], ["不悦", "unimpressed"], ["低落", "pleading"],
  ])("正在播放的%s语气映射到%s，结束后不残留", (speechTone, expected) => {
    expect(emotionExpression(at(0), { voice: "speaking", speechTone }).expression).toBe(expected);
    expect(emotionExpression(at(0), { voice: "idle", speechTone }).expression).toBe("idle");
    expect(emotionExpression(high({ tension: 0.8, energy: 0.8 }), { voice: "speaking", speechTone }).expression).toBe("furious");
  });

  it("紧急情绪压过语音阶段", () => {
    const frustrated = repeat(at(0), "tool_failed", 3);
    expect(emotionExpression(frustrated, { voice: "listening" }).expression).toBe("furious");
  });

  it("专注干活与好奇分得开", () => {
    expect(emotionExpression(high({ focus: 0.7 })).expression).toBe("focused");
    expect(emotionExpression(high({ energy: 0.6, focus: 0.4 })).expression).toBe("curious");
  });

  it("被阻塞、待决定的刺激都会留下痕迹", () => {
    const blocked = repeat(at(0), "blocked", 2);
    expect(["glare", "unimpressed", "puzzled"]).toContain(emotionExpression(blocked).expression);
    // need_user 的眼型由屏幕层的 mood.attention 表达，这里只要求它确实推动了情绪。
    const need = applyEmotionEvent(at(0), "need_user", 0);
    expect(emotionIntensity(need)).toBeGreaterThan(0);
  });

  it("强度是最高一维离基线多远", () => {
    expect(emotionIntensity(high({ energy: 1 }))).toBeCloseTo(1, 5);
    expect(emotionIntensity(high({ focus: EMOTION_BASELINE.focus }))).toBe(0);
  });
});
