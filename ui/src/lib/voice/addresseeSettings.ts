/**
 * 「接话判断」开关（REQ-195）。
 *
 * 开启后，语音会话在每句转写之后先判断「这句是不是对它说的」：判为旁听时
 * 只把内容记进上下文、不回复。关闭则退回原来的行为——每句话都回应。
 *
 * 为什么放在前端存储：VoiceConfig 属 Rust Host 配置 schema，本地代际不动它；
 * 这个开关只影响 UI 侧语音会话的接话策略，不需要跨进程或跨机器同步。
 */

const STORAGE_KEY = "trilobite.voice.replyGate";

/** 同一窗口内的变更通知（storage 事件只在其他窗口触发）。 */
export const REPLY_GATE_CHANGED_EVENT = "trilobite:voice-reply-gate-changed";

export function isReplyGateEnabled(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "on";
  } catch {
    // 隐私模式等场景读不到存储时按「关闭」处理：宁可多答，不可莫名不答。
    return false;
  }
}

export function setReplyGateEnabled(enabled: boolean): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, enabled ? "on" : "off");
  } catch {
    // 存不住就只影响本次会话，不阻塞交互。
  }
  window.dispatchEvent(new Event(REPLY_GATE_CHANGED_EVENT));
}
