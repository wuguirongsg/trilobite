/**
 * 静默主动开口的节奏（REQ-292）。
 *
 * 这里只算两件事：多久该开口、这个时段能不能开口。说什么不在这里——
 * 提示词一旦由前端拼出来，它就会显示成一条用户消息，模型也会把它当成
 * 提问来回答；所以内容交给后端按最近几轮真实对话决定。
 * 计时、播放与打断留在 useCompanionVoiceSession；节奏写错会立刻变成反复插话，
 * 必须有单测兜住。
 */

/**
 * 首次 10 秒；用户还没回就 90 秒后再给一次，而且第二次只许收尾、不许追问。
 * 再往后彻底安静：沉默是要被尊重的，不是要被填满的。
 */
export const PROACTIVE_DELAYS_MS = [10_000, 90_000] as const;
/** 一段会话最多主动开口几次。用完就安静，等用户先说话。 */
export const PROACTIVE_MAX_ATTEMPTS = PROACTIVE_DELAYS_MS.length;
/** 与日程播报同一时段口径：夜里只让用户主动开口。 */
export const QUIET_START_HOUR = 22;
export const QUIET_END_HOUR = 8;

/**
 * 第 attempt 次主动开口该等多久；已经用满次数返回 null。
 * attempt 从 0 开始，非整数一律当不合法——这种值只可能来自状态错乱。
 */
export function proactiveDelay(attempt: number): number | null {
  if (!Number.isInteger(attempt) || attempt < 0 || attempt >= PROACTIVE_MAX_ATTEMPTS) return null;
  return PROACTIVE_DELAYS_MS[attempt];
}

/** 夜间（22:00–08:00）不主动开口。 */
export function inQuietHours(hour: number): boolean {
  if (!Number.isFinite(hour)) return false;
  const value = Math.trunc(hour);
  return value >= QUIET_START_HOUR || value < QUIET_END_HOUR;
}
