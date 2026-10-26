/**
 * 挂件语音会话状态机（REQ-VOICE-FD-1）。
 *
 * 纯函数、不碰 DOM：屏幕上的状态指示与后续音频通路共用同一份定义，
 * 避免出现「界面显示在听、实际没在采集」这种自相矛盾的显示。
 *
 * 已知局限（spike 阶段有意简化）：task 是一个覆盖态而不是独立标志位，
 * 因此「一边播报一边有任务在跑」时只会显示「我在干活」。等音频通路落地后
 * 再拆成 { phase, taskRunning } 两个正交维度。
 */

export type VoiceSessionState = "idle" | "listening" | "thinking" | "speaking" | "task";

export type VoiceSessionEvent =
  | { type: "start" }
  | { type: "stop" }
  | { type: "user_speech_start" }
  | { type: "user_speech_end" }
  | { type: "reply_start" }
  | { type: "reply_end" }
  | { type: "task_started" }
  | { type: "task_finished" };

const META: Record<VoiceSessionState, { label: string; hint: string }> = {
  idle: { label: "轻点开始语音对话", hint: "语音会话未开始" },
  listening: { label: "我在听", hint: "正在采集你的语音" },
  thinking: { label: "我想一下", hint: "正在生成回复" },
  speaking: { label: "我在说", hint: "正在播报" },
  task: { label: "我在干活", hint: "智能体任务执行中，语音对话仍可继续" },
};

export function voiceStateMeta(state: VoiceSessionState): { label: string; hint: string } {
  return META[state];
}

export function isVoiceSessionActive(state: VoiceSessionState): boolean {
  return state !== "idle";
}

export function reduceVoiceSession(
  current: VoiceSessionState,
  event: VoiceSessionEvent,
): VoiceSessionState {
  switch (event.type) {
    case "start":
      return "listening";
    case "stop":
      return "idle";
    case "user_speech_start":
      // 用户开口优先于任何播报：这就是「说话即打断」在状态层的表达。
      return "listening";
    case "user_speech_end":
      return current === "idle" ? "idle" : "thinking";
    case "reply_start":
      return current === "idle" ? "idle" : "speaking";
    case "reply_end":
      return current === "idle" ? "idle" : "listening";
    case "task_started":
      return current === "idle" ? "idle" : "task";
    case "task_finished":
      return current === "idle" ? "idle" : "listening";
    default:
      return current;
  }
}

/** 轻点屏幕的语义：未开会话则开始，已开始则结束（并释放采集）。 */
export function toggleVoiceSession(current: VoiceSessionState): VoiceSessionState {
  return current === "idle" ? reduceVoiceSession(current, { type: "start" }) : reduceVoiceSession(current, { type: "stop" });
}
