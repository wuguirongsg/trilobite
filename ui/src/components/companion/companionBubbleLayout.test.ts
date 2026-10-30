import { describe, expect, it } from "vitest";
import {
  BUBBLE_GAP,
  BUBBLE_IDLE_MS,
  BUBBLE_SIZE,
  assistantCount,
  bubbleFrame,
  bubbleIdleExpired,
  bubbleWindowPosition,
  pickBubbleSide,
  shouldAutoOpen,
  type Rect,
  type Size,
} from "./companionBubbleLayout";

/** 常见的 1440×900 工作区（已扣掉菜单栏与 Dock）。 */
const WORK: Rect = { x: 0, y: 0, width: 1440, height: 900 };
/** 默认挂件尺寸。 */
const ROBOT: Size = { width: 118, height: 102 };

function robotAt(x: number, y: number): Rect {
  return { x, y, ...ROBOT };
}

describe("companionBubble 选边", () => {
  it("机器人贴着屏幕顶部时气泡落到下方", () => {
    // 上方只剩 12px，连最小高度都不够；下方 788px 完整容纳。
    const placement = pickBubbleSide(robotAt(600, 12), BUBBLE_SIZE, WORK);
    expect(placement.side).toBe("down");
    expect(placement.fits).toBe(true);
    expect(placement.size).toEqual(BUBBLE_SIZE);
  });

  it("机器人贴着屏幕底部时气泡落到上方", () => {
    const placement = pickBubbleSide(robotAt(600, 900 - 102 - 8), BUBBLE_SIZE, WORK);
    expect(placement.side).toBe("up");
    expect(placement.fits).toBe(true);
  });

  it("上下都放不下时改走侧边", () => {
    // 上方 90px、下方 190px，都低于 268 的气泡高度；右侧 472px 是侧向里最宽松的一边。
    const cramped: Rect = { x: 0, y: 0, width: 1000, height: 100 + 102 + 200 };
    const placement = pickBubbleSide(robotAt(400, 100), BUBBLE_SIZE, cramped);
    expect(placement.side).toBe("right");
    expect(placement.fits).toBe(true);
  });

  it("有多侧能完整容纳时取剩余空间最大的一侧", () => {
    // 左侧 410 - gap = 400 的可展开长度，右侧 912 - gap = 902：右侧更宽松。
    const placement = pickBubbleSide(robotAt(420, 400), BUBBLE_SIZE, WORK);
    expect(placement.side).toBe("right");
  });

  it("哪一侧都容不下时按展开长度最大的方向收敛尺寸并继续可用", () => {
    const small: Rect = { x: 0, y: 0, width: 600, height: 400 };
    const placement = pickBubbleSide(robotAt(241, 149), BUBBLE_SIZE, small);
    expect(placement.fits).toBe(false);
    expect(placement.size.width).toBeLessThan(BUBBLE_SIZE.width);
    expect(placement.size.height).toBeLessThanOrEqual(BUBBLE_SIZE.height);
    // 收敛后仍要能读：不低于最小宽度/高度。
    expect(placement.size.width).toBeGreaterThanOrEqual(240);
    expect(placement.size.height).toBeGreaterThanOrEqual(168);
  });

  it("间隙计入可用空间：贴边余量刚好等于气泡尺寸时才算放得下", () => {
    // 工作区窄到只可能往下展开：刚好 102 + gap + 268 时能完整容纳。
    const exact: Rect = { x: 0, y: 0, width: 600, height: 102 + BUBBLE_GAP + BUBBLE_SIZE.height };
    const placement = pickBubbleSide(robotAt(241, 0), BUBBLE_SIZE, exact);
    expect(placement.side).toBe("down");
    expect(placement.fits).toBe(true);

    // 少 1px 就装不下：说明间隙确实被扣掉了，而不是被忽略。
    const short: Rect = { ...exact, height: exact.height - 1 };
    const tight = pickBubbleSide(robotAt(241, 0), BUBBLE_SIZE, short);
    expect(tight.side).toBe("down");
    expect(tight.fits).toBe(false);
  });
});

describe("companionBubble 窗口布局", () => {
  const bubble: Size = { width: 340, height: 268 };

  it("右侧展开：窗口变宽，机器人在左、气泡在右，纵向居中", () => {
    const frame = bubbleFrame(ROBOT, bubble, "right");
    expect(frame.size).toEqual({ width: 118 + BUBBLE_GAP + 340, height: 268 });
    expect(frame.robotInset).toEqual({ x: 0, y: Math.round((268 - 102) / 2) });
    expect(frame.bubbleInset).toEqual({ x: 118 + BUBBLE_GAP, y: 0 });
  });

  it("左侧展开：机器人贴右，气泡占左侧", () => {
    const frame = bubbleFrame(ROBOT, bubble, "left");
    expect(frame.robotInset.x).toBe(frame.size.width - ROBOT.width);
    expect(frame.bubbleInset.x).toBe(0);
  });

  it("下方展开：窗口变高，机器人贴顶、气泡在下", () => {
    const frame = bubbleFrame(ROBOT, bubble, "down");
    expect(frame.size).toEqual({ width: 340, height: 102 + BUBBLE_GAP + 268 });
    expect(frame.robotInset.y).toBe(0);
    expect(frame.bubbleInset.y).toBe(102 + BUBBLE_GAP);
  });

  it("上方展开：机器人贴底、气泡在上", () => {
    const frame = bubbleFrame(ROBOT, bubble, "up");
    expect(frame.robotInset.y).toBe(frame.size.height - ROBOT.height);
    expect(frame.bubbleInset.y).toBe(0);
  });

  it("窗口原点按内偏移反推，机器人屏幕矩形一格不动", () => {
    const robot = robotAt(1000, 700);
    for (const side of ["up", "down", "left", "right"] as const) {
      const frame = bubbleFrame(ROBOT, bubble, side);
      const scale = 2;
      const position = bubbleWindowPosition(robot, frame, scale);
      // 换算回屏幕物理坐标后必须与原来的机器人矩形重合。
      expect(position.x + frame.robotInset.x * scale).toBe(robot.x);
      expect(position.y + frame.robotInset.y * scale).toBe(robot.y);
    }
  });

  it("缩放比无效时按 1 处理，不产生 NaN 坐标", () => {
    const robot = robotAt(300, 300);
    const position = bubbleWindowPosition(robot, bubbleFrame(ROBOT, bubble, "right"), 0);
    expect(Number.isFinite(position.x)).toBe(true);
    expect(Number.isFinite(position.y)).toBe(true);
  });
});

describe("companionBubble 显隐判据", () => {
  it("只有用户转写时不自动弹出（必须等机器人回复内容）", () => {
    const messages = [{ role: "user" as const, text: "今天几个任务" }];
    expect(assistantCount(messages)).toBe(0);
    expect(shouldAutoOpen(messages, 0)).toBe(false);
  });

  it("机器人给出回复文本后自动弹出", () => {
    const messages = [
      { role: "user" as const, text: "今天几个任务" },
      { role: "assistant" as const, text: "还有三项待处理" },
    ];
    expect(shouldAutoOpen(messages, 0)).toBe(true);
  });

  it("用户关掉后，同一条回复不会把它弹回来；新回复才再自弹", () => {
    const first = [
      { role: "user" as const, text: "在吗" },
      { role: "assistant" as const, text: "在的" },
    ];
    expect(shouldAutoOpen(first, 1)).toBe(false);
    const second = [...first, { role: "assistant" as const, text: "需要我做什么" }];
    expect(shouldAutoOpen(second, 1)).toBe(true);
  });

  it("空文本占位不算一条回复", () => {
    const messages = [{ role: "assistant" as const, text: "   " }];
    expect(assistantCount(messages)).toBe(0);
    expect(shouldAutoOpen(messages, 0)).toBe(false);
  });

  it("30 秒无新内容触发自动收起，正在输入时不触发", () => {
    const now = 1_000_000;
    expect(bubbleIdleExpired(now - BUBBLE_IDLE_MS + 1, now, false)).toBe(false);
    expect(bubbleIdleExpired(now - BUBBLE_IDLE_MS, now, false)).toBe(true);
    expect(bubbleIdleExpired(now - BUBBLE_IDLE_MS * 3, now, true)).toBe(false);
  });

  it("没有活动时间戳时不自动收起", () => {
    expect(bubbleIdleExpired(0, 1_000_000, false)).toBe(false);
  });
});
