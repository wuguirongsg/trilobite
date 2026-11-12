import { describe, expect, it } from "vitest";
import { useI18n } from "../../i18n";
import {
  isVoiceSessionActive,
  reduceVoiceSession,
  toggleVoiceSession,
  voiceStateMeta,
  type VoiceSessionEvent,
  type VoiceSessionState,
} from "./voiceSession";

const step = (from: VoiceSessionState, ...events: VoiceSessionEvent[]) =>
  events.reduce(reduceVoiceSession, from);

describe("voiceSession 状态机", () => {
  it("轻点在 idle 与 listening 之间切换", () => {
    expect(toggleVoiceSession("idle")).toBe("listening");
    expect(toggleVoiceSession("listening")).toBe("idle");
    expect(toggleVoiceSession("task")).toBe("idle");
  });

  it("用户开口即可抢占播报（说话即打断）", () => {
    expect(step("speaking", { type: "user_speech_start" })).toBe("listening");
    expect(step("task", { type: "user_speech_start" })).toBe("listening");
  });

  it("一轮完整对话回到 listening", () => {
    const after = step(
      "listening",
      { type: "user_speech_end" },
      { type: "reply_start" },
      { type: "reply_end" },
    );
    expect(after).toBe("listening");
  });

  it("任务执行不打断语音会话", () => {
    expect(step("listening", { type: "task_started" })).toBe("task");
    expect(step("task", { type: "task_finished" })).toBe("listening");
  });

  it("idle 不能被中途事件意外激活", () => {
    const events: VoiceSessionEvent[] = [
      { type: "user_speech_end" },
      { type: "reply_start" },
      { type: "reply_end" },
      { type: "task_started" },
      { type: "task_finished" },
    ];
    expect(step("idle", ...events)).toBe("idle");
  });

  it("每个状态都有可见文案，且 active 判定一致", () => {
    const states: VoiceSessionState[] = ["idle", "connecting", "listening", "thinking", "speaking", "task"];
    const t = useI18n.getState().t;
    for (const state of states) {
      const meta = voiceStateMeta(state, t);
      expect(meta.label.length).toBeGreaterThan(0);
      expect(meta.hint.length).toBeGreaterThan(0);
      expect(isVoiceSessionActive(state)).toBe(state !== "idle");
    }
  });
});
