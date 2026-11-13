/**
 * 挂件语音会话状态机（REQ-VOICE-FD-1）。
 *
 * 纯函数、不碰 DOM：屏幕上的状态指示与后续音频通路共用同一份定义，
 * 避免出现「界面显示在听、实际没在采集」这种自相矛盾的显示。
 *
 * task 事件保留给后续 B 任务桥；当前流式对谈只使用语音阶段，
 * 不把生成语音回答显示成后台任务正在执行。
 */

import type { TFunction } from "../../i18n";
import type { I18nKey } from "../../i18n/types";
export type VoiceSessionState = "idle" | "connecting" | "listening" | "thinking" | "speaking" | "task";

export type VoiceSessionEvent =
  | { type: "start" }
  | { type: "stop" }
  | { type: "user_speech_start" }
  | { type: "user_speech_end" }
  | { type: "reply_start" }
  | { type: "reply_end" }
  | { type: "task_started" }
  | { type: "task_finished" };

const META: Record<VoiceSessionState, { label: I18nKey; hint: I18nKey }> = {
  idle: { label: "companion.voice_state.idle.label", hint: "companion.voice_state.idle.hint" },
  connecting: { label: "companion.voice_state.connecting.label", hint: "companion.voice_state.connecting.hint" },
  listening: { label: "companion.voice_state.listening.label", hint: "companion.voice_state.listening.hint" },
  thinking: { label: "companion.voice_state.thinking.label", hint: "companion.voice_state.thinking.hint" },
  speaking: { label: "companion.voice_state.speaking.label", hint: "companion.voice_state.speaking.hint" },
  task: { label: "companion.voice_state.task.label", hint: "companion.voice_state.task.hint" },
};

/**
 * 状态文案由 i18n 持有：本模块是纯状态机，只说「哪个状态对应哪组 key」，
 * 不保存中文字面量，否则语言切换后屏幕上的状态会残留一种语言。
 */
export function voiceStateKey(state: VoiceSessionState): { label: I18nKey; hint: I18nKey } {
  return META[state];
}

export function voiceStateMeta(state: VoiceSessionState, t: TFunction): { label: string; hint: string } {
  const keys = META[state];
  return { label: t(keys.label), hint: t(keys.hint) };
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
