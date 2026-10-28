import type { CompanionDesire } from "./companionMessagesClient";

/**
 * desire → 状态词的单一事实源（REQ-152）。
 *
 * 工作台顶部自驱目标条与桌面小挂件屏幕共用这一份映射：两处各写一条三元链
 * 迟早会漂移（"等待运行证据" 在一处改了另一处没改），而这个小机器人最怕
 * 的就是屏幕上报的状态和真实状态不一致。
 *
 * 只负责 desire 自身能表达的状态。目标生命周期（暂停 / 已验收 / 已结束）
 * 与连接失败属于调用方更上层的判断，带进这里会把优先级压乱。
 */
export function describeDesireState(desire: CompanionDesire | null | undefined): string {
  if (!desire) return "正在读取";
  if (!desire.enabled) return "已停止";

  switch (desire.execution_state) {
    case "waiting_evidence":
      return "等待运行证据";
    case "waiting_a":
      return "等待 A 执行";
    case "paused_a":
      return "A 已暂停";
    case "stopping_a":
      return "A 正在停止";
    case "waiting_resource":
      return "等待项目空闲";
    case "waiting_decision":
      return "待你决定";
    case "policy_blocked":
      return "行动规则需更新";
    case "waiting_condition":
      return "等待条件变化";
    case "waiting_user":
      return "优先处理用户消息";
    case "scheduled":
      return "定时等待";
    case "ready":
      return desire.cycle_no === 0 ? "等待首次调度" : "等待调度";
    default:
      break;
  }

  switch (desire.status) {
    case "running":
      return "正在推进";
    case "active":
      return desire.cycle_no === 0 ? "等待首次调度" : "等待下一轮";
    case "paused":
      return "等待触发";
    case "satisfied":
      return "目标已满足";
    default:
      return "暂无目标";
  }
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
  fallbackLine?: string;
}): RobotMood {
  const { desire, connected, fallbackLine } = args;

  if (!connected) {
    return {
      emotion: "confused",
      state: "状态未连接",
      marquee: fallbackLine ?? "正在连接 B 的自主状态…",
      attention: false,
    };
  }

  const state = describeDesireState(desire);
  const statement = desire?.statement?.trim();
  const marqueeParts = [statement, state].filter((part): part is string => Boolean(part));
  if (desire?.why_now?.trim()) marqueeParts.push(desire.why_now.trim());
  if (desire?.next_wake_at) {
    const wakeAt = new Date(desire.next_wake_at * 1000);
    if (!Number.isNaN(wakeAt.getTime())) {
      marqueeParts.push(`下次唤醒 ${wakeAt.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}`);
    }
  }
  const marquee = marqueeParts.join("　·　") || "B 正在观察已授权的环境；有足够依据时会形成目标。";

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
