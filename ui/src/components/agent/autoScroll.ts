export const AUTO_SCROLL_THRESHOLD_PX = 80;

type ScrollMetrics = Pick<HTMLElement, "scrollHeight" | "scrollTop" | "clientHeight">;

export function isNearScrollBottom(
  { scrollHeight, scrollTop, clientHeight }: ScrollMetrics,
  threshold = AUTO_SCROLL_THRESHOLD_PX,
): boolean {
  return scrollHeight - scrollTop - clientHeight <= threshold;
}
