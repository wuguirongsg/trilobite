/**
 * 伙伴机器人的内在情绪（REQ-EMO-1）。
 *
 * 改之前安静态的表情来自 `elapsed % 60` 的相位轮播：看起来像随机，实际是定时器，
 * 与「刚才那一步工具失败了」「用户正在跟我说话」毫无关系。用户抬头看到机器人
 * 突然翻白眼，找不到任何原因——那不是情绪，只是一段循环动画。
 *
 * 这里换成一份四维情绪状态：事件刺激 → 增量 → 随时间指数衰减回基线 → 映射成眼型。
 * 四维而不是十几个离散情绪，是为了让「累积」自然发生：连续两次工具失败比一次更难看，
 * 任务跑完就慢慢回到安静——离散表情表做不到这种过渡，只能硬切。
 *
 * 纯函数、不碰 DOM 与 canvas：屏幕按 30fps 节流重绘，情绪必须能被单测钉住。
 */
import type { EyeExpression } from "./companionEyeExpression";

/** 情绪状态。各维度 0..1；`at` 是上次推进的时刻（performance.now() 毫秒）。 */
export interface EmotionState {
  /** 活力：低=收敛安静，高=被激活。 */
  energy: number;
  /** 紧张：低=放松，高=受挫、被打断、被阻塞。 */
  tension: number;
  /** 亲和：低=冷淡审视，高=愉悦亲近。 */
  warmth: number;
  /** 专注：低=散漫，高=盯着当前这件事。 */
  focus: number;
  at: number;
}

export type EmotionDims = Omit<EmotionState, "at">;

/**
 * 基线是「没事的时候」：并非完全中性——略微偏向平静的亲和，
 * 这样安静下来的表情是 `idle` 而不是紧绷。
 */
export const EMOTION_BASELINE: EmotionDims = { energy: 0.3, tension: 0.12, warmth: 0.5, focus: 0.24 };

/**
 * 各维度回到基线的半衰期（秒）。顺序是有意为之：紧张散得最快（生完气不该记仇），
 * 专注居中（一件事做完了还要收尾），亲和最慢（好心情会留一阵）。
 */
const HALF_LIFE: Record<keyof EmotionDims, number> = { energy: 10, tension: 7, warmth: 14, focus: 16 };

/**
 * 能刺激情绪的真实事件。刻意只收「屏幕外真的发生了什么」的信号，
 * 不收渲染层的星期与帧数——那又会退回定时轮播。
 */
export type EmotionEvent =
  /** 用户开口说话。 */
  | "user_spoke"
  /** 正在采集用户语音（聆听态持续中）。 */
  | "listening"
  /** 模型在想，或工具正在跑。 */
  | "thinking"
  /** 自己在播报。 */
  | "speaking"
  /** 长任务在执行（目标运行中）。 */
  | "task_running"
  /** 最近一步工具成功收尾。 */
  | "tool_completed"
  /** 最近一步工具失败。 */
  | "tool_failed"
  /** 在等用户回话（限时等待）。 */
  | "waiting_user"
  /** 需要用户介入看一眼（待决定）。 */
  | "need_user"
  /** 被策略/资源阻塞，自己过不去。 */
  | "blocked"
  /** 目标在推进。 */
  | "goal_running"
  /** 目标被验收（这一步成了）。 */
  | "goal_satisfied"
  /** 用户把光标靠过来或点了屏（被关注）。 */
  | "petted"
  /** 播报被用户插话打断。 */
  | "interrupted";

const STIMULI: Record<EmotionEvent, Partial<EmotionDims>> = {
  // 被搭话：立刻抬头、注意力收过来，紧张随之下降。
  user_spoke: { energy: 0.34, focus: 0.3, warmth: 0.12, tension: -0.06 },
  listening: { energy: 0.2, focus: 0.34, tension: -0.05 },
  thinking: { energy: 0.16, focus: 0.44, tension: 0.08 },
  speaking: { energy: 0.22, warmth: 0.24, focus: 0.12 },
  task_running: { energy: 0.18, focus: 0.4, tension: 0.06 },
  // 成功一步：松一口气，亲和上升。
  tool_completed: { warmth: 0.16, energy: 0.1, tension: -0.14, focus: 0.05 },
  // 失败一次：紧张明显上升，亲和下滑；连续失败会叠加到「不满」。
  tool_failed: { tension: 0.38, warmth: -0.16, energy: 0.12, focus: 0.08 },
  waiting_user: { tension: 0.08, focus: 0.2, warmth: 0.06 },
  need_user: { tension: 0.2, energy: 0.22, focus: 0.18 },
  blocked: { tension: 0.32, warmth: -0.14, energy: -0.06 },
  goal_running: { energy: 0.16, focus: 0.3 },
  goal_satisfied: { warmth: 0.3, tension: -0.2, energy: 0.12, focus: -0.08 },
  petted: { warmth: 0.26, energy: 0.14, tension: -0.12 },
  // 被打断：不是生气，是被打断后的「诶」，所以活力高、专注掉。
  interrupted: { tension: 0.26, energy: 0.24, focus: -0.12 },
};

function clamp01(value: number): number {
  if (!Number.isFinite(value)) return 0;
  if (value < 0) return 0;
  if (value > 1) return 1;
  return value;
}

/** 基线状态；缺省的调用方拿它当「没有情绪输入」的等价物。 */
export function neutralEmotion(at = 0): EmotionState {
  return { ...EMOTION_BASELINE, at };
}

/**
 * 后端情绪快照 → 绘制状态（REQ-EMO-2）。
 *
 * 后端是唯一真源：它同时决定语气、推理温度和这张脸。这里只做翻译，**不再叠加
 * 本地刺激**——两处各算一份的后果是眼睛在笑、声音在生气，而且问题无法复现。
 * 本地只剩「光标靠近」这类后端完全感知不到的输入，且只影响瞬时的视觉反应。
 *
 * `at` 换成 performance.now()，让绘制层在两次快照之间继续按半衰期外推，
 * 于是没有新事件时表情会自然平复，而不是僵在最后一个快照上。
 */
export function fromServerEmotion(snapshot: EmotionDims, at: number): EmotionState {
  return {
    energy: clamp01(snapshot.energy),
    tension: clamp01(snapshot.tension),
    warmth: clamp01(snapshot.warmth),
    focus: clamp01(snapshot.focus),
    at,
  };
}

/**
 * 向基线指数回归。dt 用真实毫秒差算——页面隐藏再回来会一次性散掉，
 * 这正是「离开一段时间后情绪平复」该有的样子。
 */
export function decayEmotion(state: EmotionState, at: number): EmotionState {
  const dt = (at - state.at) / 1000;
  if (!(dt > 0)) return state;
  const toward = (value: number, base: number, halfLife: number) =>
    clamp01(base + (value - base) * Math.exp(-dt * Math.LN2 / halfLife));
  return {
    energy: toward(state.energy, EMOTION_BASELINE.energy, HALF_LIFE.energy),
    tension: toward(state.tension, EMOTION_BASELINE.tension, HALF_LIFE.tension),
    warmth: toward(state.warmth, EMOTION_BASELINE.warmth, HALF_LIFE.warmth),
    focus: toward(state.focus, EMOTION_BASELINE.focus, HALF_LIFE.focus),
    at,
  };
}

/**
 * 施加一次刺激。先衰减到此刻再叠加，否则隔了很久才来的通知会按「刚发生」计分，
 * 几声迟到的 tool_completed 能把紧张直接抵消掉。
 */
export function applyEmotionEvent(state: EmotionState, event: EmotionEvent, at: number): EmotionState {
  const decayed = decayEmotion(state, at);
  const delta = STIMULI[event];
  return {
    energy: clamp01(decayed.energy + (delta.energy ?? 0)),
    tension: clamp01(decayed.tension + (delta.tension ?? 0)),
    warmth: clamp01(decayed.warmth + (delta.warmth ?? 0)),
    focus: clamp01(decayed.focus + (delta.focus ?? 0)),
    at,
  };
}

/** 语音阶段。与 companionVoiceGlyph 的 VoiceScreenMode 同构，这里不反向依赖那层。 */
export type EmotionVoicePhase = "idle" | "listening" | "thinking" | "speaking";

/** 情绪强度 0..1：最高那一维离基线多远，用于绘制层的幅度（呼吸、发光）。 */
export function emotionIntensity(state: EmotionState): number {
  const rise = (value: number, base: number) => Math.max(0, value - base) / (1 - base);
  return clamp01(Math.max(rise(state.energy, EMOTION_BASELINE.energy), rise(state.tension, EMOTION_BASELINE.tension),
    rise(state.warmth, EMOTION_BASELINE.warmth), rise(state.focus, EMOTION_BASELINE.focus)));
}

/**
 * 情绪 → 眼型。顺序即优先级，先处理「此刻更该被看见」的那一维。
 *
 * 眼型复用既有 20 种（paintEye 里都已实现），只补一个 `attentive`（专注倾听）——
 * 现有里没有「睁着在听」这一档：`curious` 是一只眼放大（好奇），`focused` 是眯眼（较劲），
 * 都不像在听人说话。
 */
export function emotionExpression(
  state: EmotionState,
  options: { voice?: EmotionVoicePhase; speechTone?: string | null } = {},
): { expression: EyeExpression; intensity: number } {
  const { energy, tension, warmth, focus } = state;
  const intensity = emotionIntensity(state);
  const pick = (expression: EyeExpression) => ({ expression, intensity });

  // 1. 受挫到顶：连续失败、被反复阻塞，眼睛该难看。
  if (tension >= 0.72 && energy >= 0.55) return pick("furious");
  // 2. 不满但还压着：冷着脸看那件事（低亲和的紧张）。
  if (tension >= 0.6 && warmth <= 0.38) return pick("glare");
  // 3. 只是有压力的无奈。
  if (tension >= 0.55) return pick("unimpressed");

  // 4. 语音阶段是一次「正在发生的行为」，比平静情绪更该直接可读。
  switch (options.voice) {
    case "listening":
      return pick("attentive");
    case "thinking":
      return pick("focused");
    case "speaking":
      // 语气来自正在播放的句子，不是提前到达的下一句，也不覆盖持续的强负面情绪。
      switch (options.speechTone) {
        case "疑问": return pick("curious");
        case "惊喜": return pick("surprised");
        case "认真": return pick("focused");
        case "轻松": return pick("attentive");
        case "兴奋": return pick("sparkle");
        case "不悦": return pick("unimpressed");
        case "低落": return pick("pleading");
      }
      if (warmth >= 0.74 && energy >= 0.62) return pick("sparkle");
      if (tension >= 0.34) return pick("puzzled");
      if (focus >= 0.62) return pick("focused");
      // 友善交流用睁眼反馈；happy 是闭合笑眼，不能作为整段播报的默认脸。
      return pick(warmth >= 0.56 ? "attentive" : "curious");
    default:
      break;
  }

  // 5. 愉快：兴奋（高活力）是眼神发亮，普通好心情是笑眼。
  if (warmth >= 0.74 && energy >= 0.62) return pick("sparkle");
  if (warmth >= 0.64) return pick("happy");
  // 6. 专注干活。
  if (focus >= 0.62) return pick("focused");
  // 7. 有点被勾起来的好奇。
  if (energy >= 0.55 && focus >= 0.34) return pick("curious");
  // 8. 不确定（有紧张但没到不满）。
  if (tension >= 0.34) return pick("puzzled");
  return pick("idle");
}
