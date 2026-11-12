import type { TFunction } from "../../i18n";
import type { I18nKey } from "../../i18n/types";
import type { CompanionDesire } from "./companionMessagesClient";

/**
 * desire → 状态词的单一事实源（REQ-152）。
 *
 * 工作台顶部自驱目标条与桌面小挂件屏幕共用这一份映射：两处各写一条三元链
 * 迟早会漂移（"等待运行证据" 在一处改了另一处没改），而这个小机器人最怕
 * 的就是屏幕上报的状态和真实状态不一致。
 *
 * 文案本身放在 i18n（companion.desire_state.*）：这里只决定「哪个状态对应哪条 key」，
 * 由调用方用自己的 `t` 翻译，于是工作台与机器人屏幕会跟着同一个 locale 变。
 *
 * 只负责 desire 自身能表达的状态。目标生命周期（暂停 / 已验收 / 已结束）
 * 与连接失败属于调用方更上层的判断，带进这里会把优先级压乱。
 */
export function describeDesireStateKey(desire: CompanionDesire | null | undefined): I18nKey {
  if (!desire) return "companion.desire_state.reading";
  if (!desire.enabled) return "companion.desire_state.stopped";

  switch (desire.execution_state) {
    case "waiting_evidence":
      return "companion.desire_state.waiting_evidence";
    case "waiting_a":
      return "companion.desire_state.waiting_a";
    case "paused_a":
      return "companion.desire_state.paused_a";
    case "stopping_a":
      return "companion.desire_state.stopping_a";
    case "waiting_resource":
      return "companion.desire_state.waiting_resource";
    case "waiting_decision":
      return "companion.desire_state.waiting_decision";
    case "policy_blocked":
      return "companion.desire_state.policy_blocked";
    case "waiting_condition":
      return "companion.desire_state.waiting_condition";
    case "waiting_user":
      return "companion.desire_state.waiting_user";
    case "scheduled":
      return "companion.desire_state.scheduled";
    case "ready":
      return desire.cycle_no === 0
        ? "companion.desire_state.waiting_first_schedule"
        : "companion.desire_state.waiting_schedule";
    default:
      break;
  }

  switch (desire.status) {
    case "running":
      return "companion.desire_state.running";
    case "active":
      return desire.cycle_no === 0
        ? "companion.desire_state.waiting_first_schedule"
        : "companion.desire_state.waiting_next_cycle";
    case "paused":
      return "companion.desire_state.waiting_trigger";
    case "satisfied":
      return "companion.desire_state.satisfied";
    default:
      return "companion.desire_state.no_goal";
  }
}

/** 翻译后的状态词；调用方传入自己上下文的 `t`，保持单一事实源不变。 */
export function describeDesireState(desire: CompanionDesire | null | undefined, t: TFunction): string {
  return t(describeDesireStateKey(desire));
}

/** 小机器人表情，语义对齐参考项目的 Emotion 集合。 */
export type RobotEmotion =
  | "idle"
  | "happy"
  | "angry"
  | "sleep"
  | "confused"
  | "loading"
  | "surprised"
  | "jiong"
  | "burning";

export interface RobotMood {
  emotion: RobotEmotion;
  /** 屏幕主状态词，与工作台顶部同源。 */
  state: string;
  /** 跑马灯要滚的文案，按顺序拼接后循环滚动。 */
  marquee: string;
  /** 需要用户介入时置真，用于屏幕边缘的告警色。 */
  attention: boolean;
}

/**
 * 状态 → 表情/文案。刻意区分"在等"和"卡住"：等待是 idle（安静待机），
 * 等待运行证据是 jiong（卡在那儿），待你决定是 surprised（需要你看一眼），
 * 正在推进是 burning（在干活）。这几种观感差别最大，也正是用户抬头一眼要的。
 */
export function describeRobotMood(args: {
  desire: CompanionDesire | null | undefined;
  connected: boolean;
  /** 调用方的翻译函数：屏幕文案跟随同一个 locale。 */
  t: TFunction;
  fallbackLine?: string;
}): RobotMood {
  const { desire, connected, t, fallbackLine } = args;

  if (!connected) {
    return {
      emotion: "confused",
      state: t("companion.desire_state.disconnected"),
      marquee: fallbackLine ?? t("companion.robot_mood.connecting"),
      attention: false,
    };
  }

  const state = describeDesireState(desire, t);
  const statement = desire?.statement?.trim();
  const marqueeParts = [statement, state].filter((part): part is string => Boolean(part));
  if (desire?.why_now?.trim()) marqueeParts.push(desire.why_now.trim());
  if (desire?.next_wake_at) {
    const wakeAt = new Date(desire.next_wake_at * 1000);
    if (!Number.isNaN(wakeAt.getTime())) {
      // 时间格式跟随宿主 locale：英文界面上不该出现中文的「下次唤醒」。
      marqueeParts.push(t("companion.robot_mood.next_wake", {
        time: wakeAt.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }),
      }));
    }
  }
  const marquee = marqueeParts.join("　·　") || t("companion.robot_mood.observe");

  if (desire?.status === "satisfied") {
    return { emotion: "happy", state, marquee, attention: false };
  }
  if (desire?.status === "running") {
    return { emotion: "burning", state, marquee, attention: false };
  }
  if (!desire?.enabled || desire?.status === "paused" || desire?.status === "no_goal") {
    return { emotion: "idle", state, marquee, attention: false };
  }
  switch (desire?.execution_state) {
    case "waiting_decision":
      return { emotion: "surprised", state, marquee, attention: true };
    case "policy_blocked":
      return { emotion: "angry", state, marquee, attention: true };
    case "waiting_evidence":
      return { emotion: "jiong", state, marquee, attention: true };
    case "waiting_resource":
    case "paused_a":
    case "stopping_a":
    case "waiting_condition":
    case "scheduled":
      return { emotion: "idle", state, marquee, attention: false };
    case "waiting_user":
      return { emotion: "happy", state, marquee, attention: false };
    case "waiting_a":
      return { emotion: "loading", state, marquee, attention: false };
    default:
      return { emotion: "idle", state, marquee, attention: false };
  }
}
