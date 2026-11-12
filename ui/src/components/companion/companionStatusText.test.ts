import { beforeEach, describe, expect, it } from "vitest";
import { useI18n, type TFunction } from "../../i18n";
import type { CompanionDesire } from "./companionMessagesClient";
import { describeDesireState, describeRobotMood } from "./companionStatusText";

/**
 * 断言按中文写：jsdom 的 navigator.language 是 en-US，不固定 locale 会让文案随环境漂移。
 * 每次调用都现取 store 上的 t，切 locale 后无需重新 import。
 */
beforeEach(() => {
  useI18n.setState({ locale: "zh-CN" });
});
const t: TFunction = (key, vars) => useI18n.getState().t(key, vars);

/** 构造一个「正在运行、字段齐全」的 desire，再按用例覆盖需要的字段。 */
function desire(patch: Partial<CompanionDesire> = {}): CompanionDesire {
  return {
    conversation_id: "companion:b:home",
    desire_id: "desire-1",
    statement: "让伙伴窗口能收成小挂件",
    why_now: "用户希望它常驻桌面",
    success_signal: "挂件可拖动",
    tension: 0.4,
    evidence: [],
    status: "active",
    enabled: true,
    pause_reason: "",
    cycle_no: 3,
    waiting_task_id: null,
    next_wake_at: null,
    updated_at: null,
    ...patch,
  };
}

describe("describeDesireState", () => {
  it("把 execution_state 压成工作台和挂件共用的状态词", () => {
    expect(describeDesireState(desire({ execution_state: "waiting_evidence" }), t)).toBe("等待运行证据");
    expect(describeDesireState(desire({ execution_state: "waiting_decision" }), t)).toBe("待你决定");
    expect(describeDesireState(desire({ execution_state: "waiting_a" }), t)).toBe("等待 A 执行");
    expect(describeDesireState(desire({ execution_state: "paused_a" }), t)).toBe("A 已暂停");
    expect(describeDesireState(desire({ execution_state: "stopping_a" }), t)).toBe("A 正在停止");
    expect(describeDesireState(desire({ execution_state: "policy_blocked" }), t)).toBe("行动规则需更新");
  });

  it("ready 按 cycle_no 区分首次调度与常规调度", () => {
    expect(describeDesireState(desire({ execution_state: "ready", cycle_no: 0 }), t)).toBe("等待首次调度");
    expect(describeDesireState(desire({ execution_state: "ready", cycle_no: 2 }), t)).toBe("等待调度");
  });

  it("execution_state 缺省时退到 status", () => {
    expect(describeDesireState(desire({ status: "running" }), t)).toBe("正在推进");
    expect(describeDesireState(desire({ status: "satisfied" }), t)).toBe("目标已满足");
    expect(describeDesireState(desire({ status: "no_goal" }), t)).toBe("暂无目标");
  });

  it("未启用与空值各有明确说法，不落到默认分支", () => {
    expect(describeDesireState(desire({ enabled: false }), t)).toBe("已停止");
    expect(describeDesireState(null, t)).toBe("正在读取");
    expect(describeDesireState(undefined, t)).toBe("正在读取");
  });

  it("切到英文后同一状态给出英文词，两个界面不会各自漂移", () => {
    useI18n.setState({ locale: "en-US" });
    expect(describeDesireState(desire({ execution_state: "waiting_decision" }), t)).toBe("Awaiting your decision");
    expect(describeDesireState(desire({ execution_state: "waiting_a" }), t)).toBe("Waiting for A");
  });
});

describe("describeRobotMood", () => {
  it("未连接时不假装有状态，直接报未连接", () => {
    const mood = describeRobotMood({ desire: desire(), connected: false, t });
    expect(mood.emotion).toBe("confused");
    expect(mood.state).toBe("状态未连接");
  });

  it("需要用户介入的状态会置 attention 并换成对应表情", () => {
    const decision = describeRobotMood({
      desire: desire({ execution_state: "waiting_decision" }),
      connected: true,
      t,
    });
    expect(decision.emotion).toBe("surprised");
    expect(decision.attention).toBe(true);

    const blocked = describeRobotMood({
      desire: desire({ execution_state: "policy_blocked" }),
      connected: true,
      t,
    });
    expect(blocked.emotion).toBe("angry");
    expect(blocked.attention).toBe(true);
  });

  it("在跑与已满足分别用 burning 与 happy，都不算需要介入", () => {
    const running = describeRobotMood({ desire: desire({ status: "running" }), connected: true, t });
    expect(running.emotion).toBe("burning");
    expect(running.attention).toBe(false);

    const satisfied = describeRobotMood({ desire: desire({ status: "satisfied" }), connected: true, t });
    expect(satisfied.emotion).toBe("happy");
    expect(satisfied.attention).toBe(false);
  });

  it.each([
    { enabled: false },
    { status: "paused" as const },
    { status: "no_goal" as const },
    { execution_state: "waiting_resource" as const },
    { execution_state: "paused_a" as const },
    { execution_state: "stopping_a" as const },
    { execution_state: "waiting_condition" as const },
    { execution_state: "scheduled" as const },
  ])("普通停止/等待保持清醒，状态文字仍如实显示：%j", (patch) => {
    const state = desire(patch);
    const mood = describeRobotMood({ desire: state, connected: true, t });
    expect(mood.emotion).toBe("idle");
    expect(mood.state).toBe(describeDesireState(state, t));
    expect(mood.attention).toBe(false);
  });

  it("跑马灯带上当前目标与状态词，缺目标时有兜底文案", () => {
    const mood = describeRobotMood({ desire: desire(), connected: true, t });
    expect(mood.marquee).toContain("让伙伴窗口能收成小挂件");
    expect(mood.marquee).toContain(mood.state);

    const empty = describeRobotMood({ desire: desire({ statement: "" }), connected: true, t });
    expect(empty.marquee.length).toBeGreaterThan(0);
  });
});
