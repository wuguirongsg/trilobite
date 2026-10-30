/**
 * 语音气泡的几何与显隐判据（REQ-173）。
 *
 * 气泡和桌面机器人在同一个窗口里（companion-control 的第三种形态 `bubble`），
 * 所以「气泡在哪一侧」直接决定窗口该多大、窗口原点该落在哪。这里只放纯计算：
 * 屏幕度量、窗口气泡形态的执行都在宿主侧，纯函数才能被单测覆盖。
 *
 * 一条不可让步的约束：**机器人在屏幕上不许动**。窗口放大后原点按机器人内偏移
 * 反向补偿，因此这里不做「把整窗夹回屏幕」的处理——真要夹会连机器人一起挪走。
 * 空间不足时宁可让气泡贴边，也不移动机器人。
 */

export type BubbleSide = "up" | "down" | "left" | "right";

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Size {
  width: number;
  height: number;
}

/** 机器人到气泡的间隙：太小像粘在同一块板上，太大又让包围盒的空隙吃掉过多点击。 */
export const BUBBLE_GAP = 10;

/** 气泡的默认逻辑尺寸；不够用时按可用空间收敛，内容内部滚动。 */
export const BUBBLE_SIZE: Size = { width: 340, height: 268 };

/** 空间实在不够时也不小于这个尺寸，否则气泡只剩一条缝，读不了也点不着。 */
export const BUBBLE_MIN: Size = { width: 240, height: 168 };

/** 无新内容多久自动收起。 */
export const BUBBLE_IDLE_MS = 30_000;

/** 候选方向按此顺序参与并列比较，保证同一组输入总是得到同一个结果。 */
export const BUBBLE_SIDES: readonly BubbleSide[] = ["up", "down", "left", "right"];

interface SideSpace {
  /** 沿展开方向的可用长度（已扣间隙）。 */
  along: number;
  /** 垂直于展开方向的可用长度（整屏宽或整屏高）。 */
  across: number;
}

function sideSpace(robot: Rect, work: Rect, side: BubbleSide, gap: number): SideSpace {
  if (side === "up") {
    return { along: robot.y - work.y - gap, across: work.width };
  }
  if (side === "down") {
    return { along: work.y + work.height - (robot.y + robot.height) - gap, across: work.width };
  }
  if (side === "left") {
    return { along: robot.x - work.x - gap, across: work.height };
  }
  return { along: work.x + work.width - (robot.x + robot.width) - gap, across: work.height };
}

/** 气泡落在该侧时，沿展开方向与垂直方向各需要多少。 */
function bubbleDemand(side: BubbleSide, bubble: Size): SideSpace {
  const vertical = side === "up" || side === "down";
  return vertical
    ? { along: bubble.height, across: bubble.width }
    : { along: bubble.width, across: bubble.height };
}

export interface BubblePlacement {
  side: BubbleSide;
  /** 气泡实际尺寸；fits=false 时是收敛后的尺寸，内容内部滚动。 */
  size: Size;
  /** 该侧能否完整容纳默认尺寸。 */
  fits: boolean;
}

/**
 * 按屏幕可用空间选边。
 *
 * 1. 能完整容纳的方向里取**剩余空间最大**的一侧——读起来最宽松；
 *    并列时按 up → down → left → right（候选顺序稳定）。
 * 2. 都容不下时取沿展开方向最宽的一侧，气泡按外层空间收敛，不低于 BUBBLE_MIN。
 */
export function pickBubbleSide(
  robot: Rect,
  bubble: Size = BUBBLE_SIZE,
  work: Rect = { x: 0, y: 0, width: 0, height: 0 },
  gap: number = BUBBLE_GAP,
): BubblePlacement {
  const candidates = BUBBLE_SIDES.map((side) => {
    const space = sideSpace(robot, work, side, gap);
    const demand = bubbleDemand(side, bubble);
    const along = Math.max(0, space.along);
    const across = Math.max(0, space.across);
    return {
      side,
      along,
      across,
      demand,
      fits: along >= demand.along && across >= demand.across,
      slack: Math.min(along - demand.along, across - demand.across),
    };
  });

  const fitting = candidates.filter((candidate) => candidate.fits);
  if (fitting.length > 0) {
    const best = fitting.reduce((a, b) => (b.slack > a.slack ? b : a));
    return { side: best.side, size: { ...bubble }, fits: true };
  }

  // 空间都不够：沿展开方向最宽的一侧至少能露出最多内容。
  const best = candidates.reduce((a, b) => (b.along > a.along || (b.along === a.along && b.across > a.across) ? b : a));
  const vertical = best.side === "up" || best.side === "down";
  const width = vertical
    ? Math.min(bubble.width, Math.max(BUBBLE_MIN.width, best.across))
    : Math.min(bubble.width, Math.max(BUBBLE_MIN.width, best.along));
  const height = vertical
    ? Math.min(bubble.height, Math.max(BUBBLE_MIN.height, best.along))
    : Math.min(bubble.height, Math.max(BUBBLE_MIN.height, best.across));
  return { side: best.side, size: { width, height }, fits: false };
}

export interface BubbleFrame {
  /** 放大后的窗口逻辑尺寸。 */
  size: Size;
  /** 机器人左上角在窗口内的逻辑偏移。 */
  robotInset: { x: number; y: number };
  /** 气泡左上角在窗口内的逻辑偏移。 */
  bubbleInset: { x: number; y: number };
}

/**
 * 由机器人与气泡尺寸算出放大后的窗口布局。
 *
 * 机器人贴着气泡所在方向的相反一侧，另一维居中——居中比顶对齐更耐看，
 * 也不会因为机器人被用户缩放到特别矮时气泡悬在角落里。
 */
export function bubbleFrame(
  robot: Size,
  bubble: Size,
  side: BubbleSide,
  gap: number = BUBBLE_GAP,
): BubbleFrame {
  if (side === "left" || side === "right") {
    const width = robot.width + gap + bubble.width;
    const height = Math.max(robot.height, bubble.height);
    return {
      size: { width, height },
      robotInset: {
        x: side === "right" ? 0 : width - robot.width,
        y: Math.round((height - robot.height) / 2),
      },
      bubbleInset: {
        x: side === "right" ? robot.width + gap : 0,
        y: Math.round((height - bubble.height) / 2),
      },
    };
  }

  const width = Math.max(robot.width, bubble.width);
  const height = robot.height + gap + bubble.height;
  return {
    size: { width, height },
    robotInset: {
      x: Math.round((width - robot.width) / 2),
      y: side === "down" ? 0 : height - robot.height,
    },
    bubbleInset: {
      x: Math.round((width - bubble.width) / 2),
      y: side === "down" ? robot.height + gap : 0,
    },
  };
}

/**
 * 窗口原点的物理坐标：让机器人内偏移抵消掉，机器人的屏幕矩形保持不动。
 * 物理像素与逻辑像素分开算，跨缩放比才不会漂。
 */
export function bubbleWindowPosition(
  robot: Rect,
  frame: BubbleFrame,
  scale: number,
): { x: number; y: number } {
  const safeScale = Number.isFinite(scale) && scale > 0 ? scale : 1;
  return {
    x: Math.round(robot.x - frame.robotInset.x * safeScale),
    y: Math.round(robot.y - frame.robotInset.y * safeScale),
  };
}

export interface BubbleMessage {
  role: "user" | "assistant";
  text: string;
}

/** 已说出口的助手回复条数（空文本不算：那只是本轮占位）。 */
export function assistantCount(messages: readonly BubbleMessage[]): number {
  return messages.filter((message) => message.role === "assistant" && message.text.trim().length > 0).length;
}

/**
 * 是否该自动弹出。
 *
 * 「机器人回复内容之后才显示」是硬需求：只有用户转写不算。`dismissedAt` 是上次关闭时
 * 已说完的助手条数，新的回复（计数变大）才允许再次自弹——否则用户点了 X 会被同一条消息弹回来。
 */
export function shouldAutoOpen(messages: readonly BubbleMessage[], dismissedAt: number): boolean {
  return assistantCount(messages) > Math.max(0, dismissedAt);
}

/** 无新内容满 30 秒就收起；正在输入时不计时（写到一半被收走最恼人）。 */
export function bubbleIdleExpired(lastActivityAt: number, now: number, typing: boolean): boolean {
  if (typing) return false;
  if (!Number.isFinite(lastActivityAt) || lastActivityAt <= 0) return false;
  return now - lastActivityAt >= BUBBLE_IDLE_MS;
}
