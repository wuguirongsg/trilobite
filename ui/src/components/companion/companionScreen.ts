/**
 * 挂件屏幕的内容模型（REQ-157）。
 *
 * 屏幕只有 70×49 逻辑 px、物理 18.4×13.1mm，约等于一个指腹：
 * 一屏只能放一项，菜单靠鼠标滚轮翻页来扩展。这里只放纯数据与纯函数，
 * 纹理绘制（CompanionRobot）与手势识别（CompanionRobotHandle）共用同一份定义，
 * 免得标签和命中规则各写一套之后漂移。
 *
 * 页面取舍：只有「屏上没有就只能去桌面做」的操作才占一页。
 * 当前状态在表情态跑马灯里已经能看到，不再单独占页。
 */

import type { TFunction } from "../../i18n";

export type ScreenPageId = "talk" | "decide" | "video" | "workspace";

export interface ScreenPage {
  id: ScreenPageId;
  /** 屏上一屏只画这一行：12px 逻辑字号下屏宽最多容 4 个汉字。 */
  label: string;
}

/**
 * 屏内媒体层（REQ-158）：纹理就是一块 384×276 的画布，视频帧直接 drawImage 上去即可，
 * 不需要额外窗口。绘制层（CompanionRobot）每帧最多 30fps 上传纹理，够放桌面短片。
 *
 * 片源是用户从自己电脑里挑的视频文件，不内置任何影片。
 * 这里只描述「在放哪个文件、是否在放」，播放器实例归渲染层持有——
 * 纯数据才能让手势层与绘制层共用同一份状态而不各持一个 video。
 */
export interface ScreenMedia {
  /** 用户挑中的本机视频（Tauri asset 协议 URL）。 */
  src: string;
  playing: boolean;
  /** 已播完、停在最后一帧：再点一次是重新挑一部，而不是把上一段续上。 */
  ended?: boolean;
}

/**
 * 轻点「影片」页的下一步：正在放就暂停，暂停中就继续。
 * 没有片源、或上一部已播完时，调用方先弹系统文件框挑片，把选中的 nextSrc 传进来；
 * 用户取消选片（nextSrc 为 null）——没片源就什么都不放，播完的退回重放当前这段。
 */
export function toggleScreenMedia(current: ScreenMedia | null, nextSrc: string | null): ScreenMedia | null {
  if (!current) return nextSrc ? { src: nextSrc, playing: true, ended: false } : null;
  if (current.ended) {
    return nextSrc
      ? { src: nextSrc, playing: true, ended: false }
      : { ...current, playing: true, ended: false };
  }
  return { ...current, playing: !current.playing, ended: false };
}

/**
 * 播完只记录「结束」，不自动换下一条：影片必须由用户点「影片」页发起，
 * 表情态与桌面常驻时不该自己出声。
 */
export function markMediaEnded(media: ScreenMedia | null): ScreenMedia | null {
  return media ? { ...media, playing: false, ended: true } : null;
}

/**
 * 离开「影片」页、退出菜单、打开工作台都要停片：屏还给表情，也不必在后台继续解码。
 * 页面 id 用 string 而不是 ScreenPageId，方便调用方在取不到当前页时直接传 undefined。
 */
export function clearMediaOffPage(
  media: ScreenMedia | null, menuOpen: boolean, pageId: string | undefined,
): ScreenMedia | null {
  if (!media) return null;
  return !menuOpen || pageId !== "video" ? null : media;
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
 * 滑动阈值按屏幕高度取比例：挂件可以缩放到默认的 1/2～2 倍，
 * 固定 6px 在放大到 2 倍时只占屏高 2.5%，手一抖就被判成翻页。
 */
export const SWIPE_HEIGHT_RATIO = 0.12;
export const SWIPE_MIN_THRESHOLD = 4;

/** 按当前屏幕高度算滑动阈值；高度取不到（0 或非法值）时退回最小值。 */
export function swipeThreshold(screenHeight: number): number {
  if (!Number.isFinite(screenHeight) || screenHeight <= 0) return SWIPE_MIN_THRESHOLD;
  return Math.max(SWIPE_MIN_THRESHOLD, screenHeight * SWIPE_HEIGHT_RATIO);
}

/**
 * 屏内拖动窗口的起步阈值（REQ-199）。
 *
 * 屏幕整块现在也能拖窗，位移越过这条线就把手势交给系统拖拽，低于它仍是轻点。
 * 比例比滑动阈值小：拖动要跟手，6px 才起步会被读成「拖了没动」。
 */
export const DRAG_HEIGHT_RATIO = 0.08;
export const DRAG_MIN_THRESHOLD = 3;

/** 按屏幕高度算拖动阈值；取不到高度时退回最小值，小窗口也不会拖不动。 */
export function dragThreshold(screenHeight: number): number {
  if (!Number.isFinite(screenHeight) || screenHeight <= 0) return DRAG_MIN_THRESHOLD;
  return Math.max(DRAG_MIN_THRESHOLD, screenHeight * DRAG_HEIGHT_RATIO);
}

/**
 * 菜单页列表。待定决策数大于 0 时才插入一页，避免常驻一个恒为 0 的入口；
 * 数量封顶 9，不然「待定12」四个字就把标签挤爆了。
 */
export function buildScreenPages(pendingDecisions: number, t: TFunction): ScreenPage[] {
  const pages: ScreenPage[] = [{ id: "talk", label: t("companion.screen.talk") }];
  const pending = Number.isFinite(pendingDecisions) ? Math.trunc(pendingDecisions) : 0;
  if (pending > 0) pages.push({ id: "decide", label: t("companion.screen.decide", { count: Math.min(9, pending) }) });
  // 「影片」常驻：点一下弹系统文件框，放用户自己电脑里的视频。
  pages.push({ id: "video", label: t("companion.screen.video") });
  pages.push({ id: "workspace", label: t("companion.screen.workspace") });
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


/**
 * 翻页过渡时长。屏只有 49px 高，动画再长就会被读成「没响应」；
 * 200ms 够表达「整页往上/往下走了」，又不至于让人等。
 */
export const MENU_SWIPE_MS = 200;

/** 一次翻页过渡：绘制层按 startedAt 算进度，fromLabel 用来做滑出。 */
export interface ScreenTransition {
  /** 上一页标签；为空表示没有可滑出的旧内容（例如从表情态滑进菜单）。 */
  fromLabel: string;
  fromPageIndex: number;
  direction: SwipeDirection;
  startedAt: number;
}

/** 缓出：起步快、收尾稳，小屏上更接近实体翻页的手感。 */
export function easeOutCubic(t: number): number {
  if (!Number.isFinite(t)) return 1;
  const clamped = Math.min(1, Math.max(0, t));
  return 1 - (1 - clamped) ** 3;
}

export type MenuSwipe =
  | { kind: "page"; index: number }
  | { kind: "exit" }
  | { kind: "hold" };

/**
 * 菜单内的滑动结果。
 *
 * 关键是「第一页继续下滑 = 退出菜单」：原先把两端一律当边界夹住，
 * 结果进了菜单就退不出去，只能等 8 秒超时——这是真机上直接暴露的问题。
 */
export function stepMenu(index: number, total: number, direction: SwipeDirection): MenuSwipe {
  if (direction === "none") return { kind: "hold" };
  const current = clampPage(index, total);
  if (direction === "prev" && current === 0) return { kind: "exit" };
  const next = stepPage(current, total, direction);
  if (next === current) return { kind: "hold" };
  return { kind: "page", index: next };
}


/**
 * 滚轮翻页（REQ-199）：屏幕内的滑动让位给拖窗之后，菜单导航交给鼠标滚轮。
 *
 * 触控板一次轻扫会连发几十个像素级 wheel 事件，所以先按像素累积、够一档才认一次翻页；
 * 方向沿用「内容跟着走」：向下滚看下一项，与原来的上滑一致。
 */
export const WHEEL_STEP_PX = 40;
/** 相邻两次翻页的最小间隔，略大于 200ms 翻页动画：惯性连滚不会一滚翻掉好几页。 */
export const WHEEL_TURN_MS = 220;

export function accumulateWheel(
  carried: number, deltaY: number, step = WHEEL_STEP_PX,
): { carried: number; direction: SwipeDirection } {
  const total = (Number.isFinite(carried) ? carried : 0) + (Number.isFinite(deltaY) ? deltaY : 0);
  if (Math.abs(total) < step) return { carried: total, direction: "none" };
  // 够一档就清空累积：剩下的余量重新攒，避免一次长滚连着翻页。
  return { carried: 0, direction: total > 0 ? "next" : "prev" };
}
