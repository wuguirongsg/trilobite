/**
 * AEC 回环探针：判断"机器人自己的声音"会不会被麦克风收回去，
 * 以及更关键的——它说话的时候，用户的人声还能不能进来。
 *
 * 这是全双工会话最先翻车的地方：TTS 正在播、麦克风同时开着，如果回声消除不够，
 * 自己的声音会被 VAD 当成"用户插话了"，于是打断自己、重说、再被打断。
 *
 * 但只有"播放期间很安静"这一个观察是不够的：它无法区分
 *
 *   1. AEC 有效：回声被消掉，只剩环境底噪；
 *   2. 采集被压制：播放期间麦克风整段被 gate 掉（部分实现会这么做）。
 *
 * 两者在"用户不说话"时表现一致，结论却相反——后者意味着用户插话根本听不见。
 * 所以在播放期间还要测一段"用户主动说话"的能量，用两段数据的比值来区分。
 */

/** 低于此底噪说明环境太安静，比值不可信（分母太小会把结论放大）。 */
export const NOISE_FLOOR = 0.002;

/** 播放期能量达到静默期的这个倍数，就判定为漏音。 */
export const LEAK_RATIO = 2;

/** 人声能量达到播放期基线的这个倍数，才认为人声真的穿透了。 */
export const VOICE_RATIO = 2;

export type EchoVerdict = "ok" | "leak" | "muted" | "unknown";

export interface EchoReport {
  /** 播放前的环境底噪（RMS）。 */
  silenceRms: number;
  /** 播放期间用户不说话时的麦克风能量（RMS）。 */
  echoRms: number;
  /** 播放期间用户说话时的麦克风能量；null 表示这一段没测。 */
  speakingRms: number | null;
  /** echoRms / silenceRms。unknown 时可能为 Infinity。 */
  ratio: number;
  /** 人声相对播放期基线的倍数；没有第二段数据时为 null。 */
  voiceRatio: number | null;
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
 * 由三段测量给出结论。
 *
 * - 回声明显高于底噪 → leak（无论人声如何，播放时都在自听）
 * - 回声低、人声能进 → ok
 * - 回声低、人声也进不来 → muted（采集被压制，插话无效）
 * - 没有第二段数据 / 环境太静 → unknown，不下结论
 */
export function judgeEcho(
  silenceRms: number,
  echoRms: number,
  speakingRms: number | null,
): EchoReport {
  const ratio = silenceRms > 0 ? echoRms / silenceRms : echoRms > 0 ? Number.POSITIVE_INFINITY : 0;
  const base = { silenceRms, echoRms, speakingRms, ratio, voiceRatio: null as number | null };

  if (silenceRms < NOISE_FLOOR) return { ...base, verdict: "unknown" };
  if (ratio >= LEAK_RATIO) return { ...base, verdict: "leak" };

  // 关键：静默段安静，并不能区分"回声消得干净"和"整个采集被压制"。
  if (speakingRms === null) return { ...base, verdict: "unknown" };

  const baseline = Math.max(echoRms, silenceRms);
  const voiceRatio = baseline > 0 ? speakingRms / baseline : speakingRms > 0 ? Number.POSITIVE_INFINITY : 0;
  return { ...base, voiceRatio, verdict: voiceRatio >= VOICE_RATIO ? "ok" : "muted" };
}

export type EchoPlayback = (signal: AbortSignal) => Promise<void>;

export type EchoProbePhase = "silence" | "echo" | "speak";

export interface EchoProbeDeps {
  /** 采样 durationMs 毫秒的麦克风能量。signal 中止时应尽快返回。 */
  measure: (durationMs: number, signal: AbortSignal) => Promise<number>;
  /** 先把探测语音准备好（合成、加载），返回一个「拿到就能立刻出声」的函数。 */
  preparePlayback: () => Promise<EchoPlayback>;
  /** 阶段变化，供界面提示用户何时该保持安静、何时该说话。 */
  onPhase?: (phase: EchoProbePhase) => void;
}

export interface EchoProbeResult extends EchoReport {
  /** 探针本身是否完整跑完；中途取消或被拒绝时为 false。 */
  completed: boolean;
}

/**
 * 底噪 → 播放静默段 → 播放说话段，最后给出结论。
 *
 * 播放与采集是并行的——这正是全双工的工作条件，也是半双工链路里从未出现过的组合。
 * 探针失败（权限、播放失败）不抛出，只标记 completed=false，让调用方照常继续。
 */
export async function runEchoProbe(deps: EchoProbeDeps, signal: AbortSignal): Promise<EchoProbeResult> {
  const unknown = (silenceRms: number, echoRms: number, speakingRms: number | null = null) => ({
    ...judgeEcho(silenceRms, echoRms, speakingRms),
    completed: false,
  });

  deps.onPhase?.("silence");
  const silenceRms = await deps.measure(600, signal);
  if (signal.aborted) return unknown(silenceRms, 0);

  // 合成语音通常要 1-2 秒。这一段必须排在测量之外：如果测量先启动，窗口会落在
  // 还没出声的安静空档上，测出来的"播放期能量"接近底噪，等于把自己的 AEC 判成完美。
  let play: EchoPlayback;
  try {
    play = await deps.preparePlayback();
  } catch {
    return unknown(silenceRms, 0);
  }
  if (signal.aborted) return unknown(silenceRms, 0);

  const playing = play(signal).catch(() => undefined);

  deps.onPhase?.("echo");
  const echoRms = await deps.measure(1200, signal);
  if (signal.aborted) {
    await playing;
    return unknown(silenceRms, echoRms);
  }

  deps.onPhase?.("speak");
  const speakingRms = await deps.measure(1400, signal);
  await playing;
  if (signal.aborted) return unknown(silenceRms, echoRms, speakingRms);

  return { ...judgeEcho(silenceRms, echoRms, speakingRms), completed: true };
}
