/**
 * 挂件屏幕的内容模型（REQ-157）。
 *
 * 屏幕只有 70×49 逻辑 px、物理 18.4×13.1mm，约等于一个指腹：
 * 一屏只能放一项，靠上下滑动翻页来扩展。这里只放纯数据与纯函数，
 * 纹理绘制（CompanionRobot）与手势识别（CompanionRobotHandle）共用同一份定义，
 * 免得标签和命中规则各写一套之后漂移。
 *
 * 页面取舍：只有「屏上没有就只能去桌面做」的操作才占一页。
 * 当前状态在表情态跑马灯里已经能看到，不再单独占页。
 */

export type ScreenPageId = "talk" | "decide" | "workspace";

export interface ScreenPage {
  id: ScreenPageId;
  /** 屏上一屏只画这一行：12px 逻辑字号下屏宽最多容 4 个汉字。 */
  label: string;
}

/**
 * 屏宽 69.7 逻辑 px、标签字号 12 逻辑 px（纹理 66px）时可容 5.8 个汉字，
 * 留左右边距后按 4 字封顶。超了就会被裁成半个字，比缩小字号更难认。
 */
export const SCREEN_LABEL_MAX = 4;

/** 屏高 49.4 逻辑 px，滑动阈值取 6px（约屏高 12%）；低于此仍算轻点。 */
export const SWIPE_THRESHOLD = 6;

/** 竖向优先：横向分量明显更大时不算翻页，避免斜着划一下就误翻。 */
const HORIZONTAL_BIAS = 1.2;

/** 长按多久算「打开完整工作台」。与滑动/轻点用时间阈值区分。 */
export const LONG_PRESS_MS = 500;

/**
 * 菜单页列表。待定决策数大于 0 时才插入一页，避免常驻一个恒为 0 的入口；
 * 数量封顶 9，不然「待定12」四个字就把标签挤爆了。
 */
export function buildScreenPages(pendingDecisions: number): ScreenPage[] {
  const pages: ScreenPage[] = [{ id: "talk", label: "对话" }];
  const pending = Number.isFinite(pendingDecisions) ? Math.trunc(pendingDecisions) : 0;
  if (pending > 0) pages.push({ id: "decide", label: `待定${Math.min(9, pending)}` });
  pages.push({ id: "workspace", label: "工作台" });
  return pages;
}

export type SwipeDirection = "next" | "prev" | "none";

/**
 * 手势 → 翻页方向：上滑看下一项、下滑看上一项（内容跟着手指走）。
 * 未越过阈值、或横向分量占优时返回 none，把这次手势留给「轻点」判定。
 */
export function resolveSwipe(dx: number, dy: number, threshold = SWIPE_THRESHOLD): SwipeDirection {
  if (!Number.isFinite(dx) || !Number.isFinite(dy)) return "none";
  if (Math.abs(dy) < threshold) return "none";
  if (Math.abs(dy) <= Math.abs(dx) * HORIZONTAL_BIAS) return "none";
  return dy < 0 ? "next" : "prev";
}

/** 页码夹在合法范围内；页面数量变化（例如待定页消失）后也不会指向空项。 */
export function clampPage(index: number, total: number): number {
  if (total <= 0) return 0;
  if (!Number.isFinite(index)) return 0;
  return Math.min(total - 1, Math.max(0, Math.trunc(index)));
}

/** 翻页不循环：滑到两端就停住，比绕回第一页更容易预期。 */
export function stepPage(index: number, total: number, direction: SwipeDirection): number {
  if (direction === "none") return clampPage(index, total);
  const next = direction === "next" ? index + 1 : index - 1;
  return clampPage(next, total);
}
