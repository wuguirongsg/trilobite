import { emotionExpression, neutralEmotion, type EmotionState, type EmotionVoicePhase } from "./companionEmotion";
import type { RobotEmotion, RobotMood } from "./companionStatusText";

/**
 * 展示眼神和真实运行状态分开，普通眨眼由绘制层叠加。
 *
 * `attentive` 是 2026-11 为内在情绪补的（REQ-EMO-1）：其余眼型都能对应到一种情绪，
 * 唯独「正在听你说话」没有——curious 是一只眼放大，focused 是眯起来较劲，都不像在听。
 */
export type EyeExpression = RobotEmotion
  | "wink" | "curious" | "focused" | "drowsy" | "sparkle"
  | "dizzy" | "unimpressed" | "glare" | "pleading" | "puzzled" | "furious" | "attentive";

/** 开麦等待不是交流；只有思考、播报和实际采到用户语音时持续清醒。 */
export function isVoiceInteractionActive(voice?: EmotionVoicePhase, userSpeaking = false): boolean {
  return voice === "thinking" || voice === "speaking" || (voice === "listening" && userSpeaking);
}

/**
 * 屏幕此刻该用哪种眼神。优先级：真实紧急状态 > 实际语音交流 > 困倦/睡眠
 * > 刚被关注时的悬停回应 > 内在情绪 > 空闲随机小动作。
 * 静止悬停和开麦等待都允许表情变化与休息。
 *
 * 实际互动依然由真实情绪决定；按用户要求恢复空闲时随机展示已有眼型，
 * 这只改变展示，不反向写入情绪、语气或任务状态。
 */
export function selectEyeExpression({ mood, elapsed, idleSeconds, hovered, reducedMotion, emotion, voice, speechTone, userSpeaking, idleExpressionAt }: {
  mood: RobotMood;
  elapsed: number;
  idleSeconds: number;
  hovered: boolean;
  reducedMotion: boolean;
  /** 内在情绪；未接入的调用方缺省为基线，等价于「没有情绪输入」。 */
  emotion?: EmotionState;
  /** 语音阶段：聆听/思考/播报压过平静情绪，但压不过紧急状态。 */
  voice?: EmotionVoicePhase;
  speechTone?: string | null;
  userSpeaking?: boolean;
  /** 仅在清醒空闲且允许动态时推进；忙碌、休息和真实情绪均不消耗随机序列。 */
  idleExpressionAt?: (elapsed: number) => EyeExpression;
}): EyeExpression {
  const quiet = !mood.attention && ["idle", "sleep", "happy"].includes(mood.emotion);
  if (!quiet) {
    return mood.emotion === "burning" && !reducedMotion && elapsed % 8 < 3
      ? "focused" : mood.emotion;
  }
  const state = emotion ?? neutralEmotion();
  // 交流本身就是活动：即使宿主长时间没有鼠标事件，也不能一边说话一边睡着。
  if (isVoiceInteractionActive(voice, userSpeaking)) return emotionExpression(state, { voice, speechTone }).expression;
  // 睡眠与困倦只由无交互时长决定：情绪不该让盯着屏幕发呆的机器人突然睡着或突然清醒。
  if (idleSeconds >= 180) return "sleep";
  if (idleSeconds >= 90) return "drowsy";
  if (hovered && idleSeconds < 2) return !reducedMotion && elapsed % 6 < 0.8 ? "wink" : "happy";

  const animateIdle = !reducedMotion && idleExpressionAt;
  const { expression } = emotionExpression(state, animateIdle ? {} : { voice });
  if (expression === "idle" && animateIdle) return animateIdle(elapsed);
  // desire 说「在等你」时给的 happy 是下限：情绪平静时它是唯一的表情依据。
  if (expression === "idle" && mood.emotion === "happy") return "happy";
  return expression;
}
