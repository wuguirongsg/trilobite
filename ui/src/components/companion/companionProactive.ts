/**
 * 静默主动开口的策略（REQ-292）。
 *
 * 这里只算三件事：多久该开口、这个时段能不能开口、这次该说什么（指令文本）。
 * 计时、播放与打断留给 useCompanionVoiceSession——把规则钉在纯函数里，
 * 是因为退避节奏写错会立刻变成反复插话，必须有单测兜住。
 */

/** 首次 10 秒，之后 30 秒、2 分钟：用户安静越久，越可能不是在等机器人说话。 */
export const PROACTIVE_DELAYS_MS = [10_000, 30_000, 120_000] as const;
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

export interface ProactiveTurn {
  role: "user" | "assistant";
  text: string;
}

export interface ProactivePromptOptions {
  /** 第几次主动开口，从 0 开始。 */
  attempt: number;
  /** 会话里最近的轮次，按时间正序。 */
  recent: readonly ProactiveTurn[];
  english?: boolean;
}

/** 只带够判断「在聊什么」的上下文：多了既吃 token 也容易让模型跑题。 */
const MAX_TURNS = 4;
const MAX_TURN_CHARS = 80;

function transcript(turns: readonly ProactiveTurn[], english: boolean): string {
  return turns
    .filter((turn) => turn.text.trim())
    .slice(-MAX_TURNS)
    .map((turn) => {
      const who = turn.role === "user" ? (english ? "User" : "用户") : (english ? "You" : "你");
      const text = turn.text.trim().replace(/\s+/g, " ").slice(0, MAX_TURN_CHARS);
      return `${who}: ${text}`;
    })
    .join("\n");
}

/**
 * 构造「这次该主动说什么」的指令。
 *
 * 指令走的是对话通道里最后一条 user 消息的位置（与「接着上一段说」同一做法），
 * 所以必须明确写出「这不是用户说的话」，否则模型会把提示本身当成用户发言来回应。
 *
 * 有上文时优先问「要不要继续」，因为那才是主动开口最有价值的部分；
 * 没有上文（刚开麦）时只能自我介绍——这也是唯一不需要编造上下文的情况。
 */
export function proactiveInstruction(options: ProactivePromptOptions): string {
  const english = options.english === true;
  const attempt = Math.max(0, Math.trunc(options.attempt));
  const recent = transcript(options.recent, english);

  if (!recent) {
    return english
      ? "（System note, not the user speaking. The voice session has just started and there is no conversation yet. "
        + "Introduce yourself in one or two sentences: who you are, what you can do together (voice is enough — "
        + "schedule checks, tasks, finding files), and end with a short invitation to speak. "
        + "Keep it under 40 words, no pleasantries, do not read this note back, do not call any tool.)"
      : "（这是系统提示，不是用户说的话。语音会话刚刚打开，还没有任何对话内容。"
        + "请做一次自我介绍：一到两句说清你是谁、能一起做什么（说话就行，可以说要查日程、看任务、找文件），"
        + "最后用一句邀请用户开口的话收尾。40 字以内，不要客套话，不要复述这段提示，不要调用任何工具。）";
  }

  return english
    ? `（System note, not the user speaking. The user has been quiet for a while during a voice conversation.\n`
      + `Recent turns:\n${recent}\n`
      + `This is proactive turn ${attempt + 1}. Say it directly:\n`
      + "1. Open by referring to that specific unfinished thing, not a generic greeting.\n"
      + "2. If something above is unfinished, ask whether to continue and name the next step.\n"
      + "3. After the first time, switch angle or topic; never repeat what you already asked.\n"
      + "4. Under 40 words, no pleasantries, do not read this note back, do not call any tool.)"
    : `（这是系统提示，不是用户说的话。用户已经在语音对话里安静了一会儿。\n`
      + `最近几轮：\n${recent}\n`
      + `这是第 ${attempt + 1} 次主动开口。请直接说出你要说的话：\n`
      + "1. 开头要接住上面那件具体的事，不要用笼统的问候开场。\n"
      + "2. 如果有没聊完或没做完的事，优先问要不要继续，并说清下一步是什么。\n"
      + "3. 超过第一次就换个角度或话题，不要重复你已经问过的内容。\n"
      + "4. 40 字以内，不要客套话，不要复述这段提示，不要调用任何工具。）";
}
