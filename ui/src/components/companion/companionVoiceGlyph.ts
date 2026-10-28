/**
 * 伙伴机器人屏幕上的语音三态图形（REQ-159）。
 *
 * 只算几何与节奏，不碰 canvas：绘制层负责把这里算出的相位换成笔触，
 * 阈值与周期才能在单测里钉住。屏在小挂件上只有约 80×59 px，
 * 每种形态都必须靠轮廓一眼认出，不能依赖细节。
 */
import type { VoiceSessionState } from "./voiceSession";

export type VoiceScreenMode = "idle" | "listening" | "thinking" | "speaking";

/** 会话阶段到屏幕形态的映射：连接中已经在采集链路里，先按「在听」表达。 */
export function voiceScreenMode(state: VoiceSessionState): VoiceScreenMode {
  switch (state) {
    case "connecting":
    case "listening":
      return "listening";
    case "thinking":
    case "task":
      // 思考与干活在这块屏上是同一件事：都在「想」。二者怎么区分是文案的事，交给挂件徽标。
      return "thinking";
    case "speaking":
      return "speaking";
    default:
      return "idle";
  }
}

/**
 * 一个心动周期（0..1）的采样点，y 为 -1..1（负值向上）。
 * 平线 → 小尖 → 主尖峰 → 回落 → 复极小波：认得出是心电，而不是一条随机折线。
 */
const ECG_SHAPE: ReadonlyArray<readonly [number, number]> = [
  [0, 0],
  [0.3, 0],
  [0.34, -0.12],
  [0.38, 0.1],
  [0.42, -1],
  [0.46, 0.44],
  [0.52, -0.18],
  [0.58, 0],
  [0.72, -0.24],
  [0.82, 0],
  [1, 0],
];

/** 周期内的波形值，相位自动按 0..1 回绕（负相位同样成立）。 */
export function ecgOffset(phase: number): number {
  const wrapped = ((phase % 1) + 1) % 1;
  for (let i = 1; i < ECG_SHAPE.length; i += 1) {
    const [x1, y1] = ECG_SHAPE[i];
    if (wrapped > x1) continue;
    const [x0, y0] = ECG_SHAPE[i - 1];
    const span = x1 - x0;
    return span <= 0 ? y1 : y0 + (y1 - y0) * ((wrapped - x0) / span);
  }
  return 0;
}

/** 单圈 1.6s、两圈错相 0.8s：只画一圈的话有一半时间屏幕是静的，会被读成卡住。 */
export const LISTEN_RING_PERIOD = 1.6;
/** 播报外扩弧的周期，比聆听快一点：说话时屏幕该更有生气。 */
export const SPEAK_RING_PERIOD = 1.2;

export interface GlyphRing {
  radius: number;
  alpha: number;
}

/** 聆听环：由外向内匀速收缩，两圈错相 0.8s。 */
export function listenRing(elapsed: number, index: number, outer: number, inner: number): GlyphRing {
  const t = ((elapsed / LISTEN_RING_PERIOD) + index * 0.5) % 1;
  // 匀速而不是缓入：缓动会让错相的两圈在外侧黏成一道粗环，看不出「连续在收」。
  return { radius: outer + (inner - outer) * t, alpha: 0.85 * (1 - t) };
}

/** 播报外扩弧：与聆听环互为反向（外→内接收，内→外输出）。 */
export function speakRing(elapsed: number, index: number, inner: number, outer: number): GlyphRing {
  const t = ((elapsed / SPEAK_RING_PERIOD) + index * 0.5) % 1;
  return { radius: inner + (outer - inner) * t, alpha: 0.6 * (1 - t) };
}

export const VOICE_BAR_COUNT = 5;

/** 竖条高度：中间长两侧短，各自不同相位起伏——像一句话在往外走，而不是整块在闪。 */
export function voiceBarHeight(index: number, elapsed: number, min: number, max: number): number {
  const phase = elapsed * (3.1 + index * 0.37) + index * 1.9;
  const level = 0.5 + 0.5 * Math.sin(phase);
  const center = Math.abs(index - (VOICE_BAR_COUNT - 1) / 2);
  const weight = 1 - center * 0.16;
  return min + (max - min) * level * weight;
}
