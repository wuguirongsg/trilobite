import type { Message } from "./types";

/**
 * 时间线渲染窗口（REQ-242）。
 *
 * 长会话的卡顿来自「挂载量」而不是「消息条数」本身：实测某个 66 条消息的会话
 * 里有 1369 个过程块（818 个工具卡），面板收起后它们仍然全部在 DOM 里。
 * 这里只截**渲染**，不截数据——messages 全量留在 store 中，因此发给模型的
 * 上下文、导出、复制与搜索都不受影响。
 */

/** 首屏渲染的最近轮数。 */
export const INITIAL_TURNS = 10;

/** 每次「显示更早」向前展开的轮数。 */
export const PAGE_TURNS = 10;

/**
 * 启用截断所需的最小总轮数。
 *
 * 取 2×INITIAL_TURNS：短会话直接全量渲染，行为与改动前完全一致，
 * 也避免出现「还有 1 条」这种没有意义的展开按钮。
 */
export const WINDOW_MIN_TURNS = INITIAL_TURNS * 2;

/** 轮数以用户发言计：一条 user 消息开启一轮，其后直到下一条 user 都属于该轮。 */
export function countTurns(messages: readonly Message[]): number {
  let turns = 0;
  for (const message of messages) {
    if (message.role === "user") turns += 1;
  }
  return turns;
}

/**
 * 最近 `turns` 轮的起点索引；不足 `turns` 轮时返回 0。
 *
 * 以 user 消息为界，保证「提问 + 它的回答」不会被切到窗口两侧。
 */
export function defaultWindowStart(
  messages: readonly Message[],
  turns: number = INITIAL_TURNS,
): number {
  let seen = 0;
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i]!.role !== "user") continue;
    seen += 1;
    if (seen >= turns) return i;
  }
  return 0;
}

/**
 * 从 `fromIndex` 再向前退 `turns` 轮，返回新的起点索引；已在顶部时返回 0。
 */
export function earlierWindowStart(
  messages: readonly Message[],
  fromIndex: number,
  turns: number = PAGE_TURNS,
): number {
  const start = Math.min(fromIndex, messages.length);
  let seen = 0;
  for (let i = start - 1; i >= 0; i -= 1) {
    if (messages[i]!.role !== "user") continue;
    seen += 1;
    if (seen >= turns) return i;
  }
  return 0;
}

/**
 * 计算实际渲染起点。
 *
 * 锚点用 messageId 而不是索引：后台回合结束会往尾部追加消息，索引锚点会随之前移，
 * 把用户正在看的历史挤出窗口；messageId 锚点只向后长、不向前缩。
 * 锚点失效（消息被删除或压缩）时回落默认窗口。
 */
export function windowStartIndex(
  messages: readonly Message[],
  anchorMessageId?: string,
  turns: number = INITIAL_TURNS,
): number {
  if (anchorMessageId) {
    const index = messages.findIndex((m) => m.messageId === anchorMessageId);
    if (index >= 0) return index;
  }
  if (countTurns(messages) <= WINDOW_MIN_TURNS) return 0;
  return defaultWindowStart(messages, turns);
}
