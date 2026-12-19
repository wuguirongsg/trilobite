import type { EyeExpression } from "./companionEyeExpression";

/** 空闲小动作复用全部清醒眼型；困倦、睡眠和加载圈仍由真实状态决定。 */
export const IDLE_EXPRESSIONS: readonly EyeExpression[] = [
  "idle", "happy", "wink", "curious", "focused", "sparkle", "dizzy", "unimpressed", "glare",
  "pleading", "puzzled", "furious", "attentive", "angry", "surprised", "confused", "jiong", "burning",
];

/** 每个机器人各持一份；一轮打散后逐个展示，帧间不抽签，也不靠 React 重渲染换脸。 */
export function createIdleExpressionPlayer(random: () => number = Math.random): (elapsed: number) => EyeExpression {
  let bag: EyeExpression[] = [];
  let current: EyeExpression = "idle";
  let nextAt = 0;
  return (elapsed) => {
    if (elapsed < nextAt) return current;
    if (!bag.length) {
      bag = [...IDLE_EXPRESSIONS];
      for (let i = bag.length - 1; i > 0; i--) {
        const j = Math.floor(random() * (i + 1));
        [bag[i], bag[j]] = [bag[j], bag[i]];
      }
      // 跨轮次也不连续重复同一个眼型。
      const last = bag.length - 1;
      if (bag[last] === current) [bag[0], bag[last]] = [bag[last], bag[0]];
    }
    current = bag.pop()!;
    // 隐藏恢复或长时间忙碌后只前进一步，从现在重新计时，不补播积压动画。
    nextAt = elapsed + 4 + random() * 3;
    return current;
  };
}
