/**
 * AEC 回环探针：判断"机器人自己的声音"会不会被麦克风收回去。
 *
 * 这是全双工会话最先翻车的地方：TTS 正在播、麦克风同时开着，如果回声消除不够，
 * 自己的声音会被 VAD 当成"用户插话了"，于是打断自己、重说、再被打断。
 *
 * `capture.ts` 的 getUserMedia 已经带了 echoCancellation: true，但它从来没在
 * "边播边录"的条件下被验证过——半双工里采音和播放是互斥的，根本不会碰面。
 * 所以这里要测的不是"要不要开 AEC"，而是"已经开着的 AEC 够不够用"。
 */

/** 低于此底噪说明环境太安静，比值不可信（分母太小会把结论放大）。 */
export const NOISE_FLOOR = 0.002;

/** 播放期能量达到静默期的这个倍数，就判定为漏音。 */
export const LEAK_RATIO = 2;

export type EchoVerdict = "ok" | "leak" | "unknown";

export interface EchoReport {
  /** 播放前的环境底噪（RMS）。 */
  silenceRms: number;
  /** 播放期间的麦克风能量（RMS）。 */
  playingRms: number;
  /** playingRms / silenceRms。unknown 时可能为 Infinity。 */
  ratio: number;
  verdict: EchoVerdict;
}

/** 均方根能量，输入是 [-1, 1] 的浮点采样。 */
export function rms(samples: Float32Array): number {
  if (!samples.length) return 0;
  let sum = 0;
  for (let index = 0; index < samples.length; index += 1) sum += samples[index] * samples[index];
  return Math.sqrt(sum / samples.length);
}

/**
 * 由两次测量给出结论。
 *
 * 环境太静时不做判断：底噪接近 0 时任何微小声音都会让比值爆掉，那时报 leak
 * 只会误导。这种情况应该让用户在有正常环境音的房间重测。
 */
export function judgeEcho(silenceRms: number, playingRms: number): EchoReport {
  const ratio = silenceRms > 0 ? playingRms / silenceRms : playingRms > 0 ? Number.POSITIVE_INFINITY : 0;
  if (silenceRms < NOISE_FLOOR) {
    return { silenceRms, playingRms, ratio, verdict: "unknown" };
  }
  return { silenceRms, playingRms, ratio, verdict: ratio >= LEAK_RATIO ? "leak" : "ok" };
}

export type EchoPlayback = (signal: AbortSignal) => Promise<void>;

export interface EchoProbeDeps {
  /** 采样 durationMs 毫秒的麦克风能量。signal 中止时应尽快返回。 */
  measure: (durationMs: number, signal: AbortSignal) => Promise<number>;
  /** 先把探测语音准备好（合成、加载），返回一个「拿到就能立刻出声」的函数。 */
  preparePlayback: () => Promise<EchoPlayback>;
}

export interface EchoProbeResult extends EchoReport {
  /** 探针本身是否完整跑完；中途取消或被拒绝时为 false。 */
  completed: boolean;
}

/**
 * 先测底噪，再边播边测，最后给出结论。
 *
 * 播放与采集是并行的——这正是全双工的工作条件，也是半双工链路里从未出现过的组合。
 * 探针失败（权限、播放失败）不抛出，只标记 completed=false，让调用方照常继续。
 */
export async function runEchoProbe(deps: EchoProbeDeps, signal: AbortSignal): Promise<EchoProbeResult> {
  const silenceRms = await deps.measure(600, signal);
  if (signal.aborted) return { ...judgeEcho(silenceRms, 0), completed: false };

  // 合成语音通常要 1-2 秒。这一段必须排在测量之外：如果测量先启动，窗口会落在
  // 还没出声的安静空档上，测出来的"播放期能量"接近底噪，等于把自己的 AEC 判成完美。
  let play: EchoPlayback;
  try {
    play = await deps.preparePlayback();
  } catch {
    return { ...judgeEcho(silenceRms, 0), completed: false };
  }
  if (signal.aborted) return { ...judgeEcho(silenceRms, 0), completed: false };

  const [playingRms] = await Promise.all([deps.measure(1500, signal), play(signal).catch(() => undefined)]);
  if (signal.aborted) return { ...judgeEcho(silenceRms, playingRms), completed: false };
  return { ...judgeEcho(silenceRms, playingRms), completed: true };
}
