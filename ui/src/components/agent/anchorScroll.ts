/**
 * 锚定滚动：把「最新一条工具调用卡」钉在视口锚点线上，而不是每次更新都贴底。
 *
 * 为什么贴底会跳：贴底等于把视口钉在内容末端。末端之前任何高度变化
 * （卡片展开、流式增量、执行完成后的收折）都会让整屏内容一起位移——
 * 你正在看的那一行会随收折上下跑。
 *
 * 钉住某个元素的**顶边**则把这件事反过来：只要锚点元素的顶边相对内容的位置不变，
 * 它下方发生的一切高度变化都不会改变 scrollTop，屏幕因此不动；只有新锚点
 * （下一条工具卡）出现时才需要重新滚动一次，把旧内容推上去、新卡送到锚点线。
 *
 * 目标位置统一钳制在 [0, 最大可滚动距离]：内容不够高时自然落回顶部，
 * 内容已经长到超过锚点线下方空间时自然退回贴底跟随，不需要额外分支。
 */

/**
 * 锚点线比例：锚点元素顶边落在视口高度的这个位置。
 *
 * 取 0.4（略高于正中）而不是严格 0.5：卡片内容向下生长，留出下方 60% 才能
 * 同时看到它的输入/输出；仍然落在人眼认为"画面中间"的范围内。
 * 想更居中就把这个数调大（0.5 = 顶边正好落在中线）。
 */
export const ANCHOR_LINE_RATIO = 0.4;

export type AnchorScrollMetrics = {
  /** 锚点元素顶边相对**滚动内容顶部**的距离（rect.top - containerRect.top + scrollTop） */
  anchorTop: number;
  /** 滚动内容总高度（container.scrollHeight） */
  contentHeight: number;
  /** 可视高度（container.clientHeight） */
  viewportHeight: number;
};

/**
 * 锚定模式下必须补在内容末尾的留白高度。
 *
 * 为什么非补不可：锚点卡是内容的最后一个元素，浏览器最多只能滚到
 * `maxScroll = 内容高 - 视口高`。要把卡的顶边抬到锚点线，需要
 * `scrollTop = 卡顶 - 视口高 × ratio`，而这个值在"卡就是最后一块"时
 * 必然大于 maxScroll —— 结果被钳制回 maxScroll，卡底贴住视口底，
 * 看起来仍是"贴在窗口最下面"。补上 (1 - ratio) 倍视口高之后锚点线才可达。
 */
export function anchorTailPadding(
  viewportHeight: number,
  lineRatio = ANCHOR_LINE_RATIO,
): number {
  if (!Number.isFinite(viewportHeight) || viewportHeight <= 0) return 0;
  return Math.max(0, Math.round(viewportHeight * (1 - lineRatio)));
}

export function resolveAnchorScrollTop(
  { anchorTop, contentHeight, viewportHeight }: AnchorScrollMetrics,
  lineRatio = ANCHOR_LINE_RATIO,
): number {
  const maxScroll = Math.max(0, contentHeight - viewportHeight);
  const target = anchorTop - viewportHeight * lineRatio;
  if (!Number.isFinite(target)) return maxScroll;
  return Math.min(Math.max(target, 0), maxScroll);
}
