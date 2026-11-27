/**
 * 自适应语音门：给全双工会话判「谁在说话、说完了没有、插话该不该打断」。
 *
 * 为什么不能用一个固定能量阈值：
 * 实测回声残留极不稳定（播放期能量在底噪的 0.2 ~ 1.7 倍之间跳），
 * 而人声穿透约 2.2 ~ 4.1 倍。房间和设备变化时，固定绝对门限可能在
 * 某些房间里自触发、在另一些房间里听不到人声。
 *
 * 所以这里有两个互相独立的基线：
 *   - 静默基线（noise）：没有播放时，麦克风听到的环境底噪；
 *   - 播放基线（playingNoise）：播报期间的残差，由 AEC 的实际表现决定。
 *
 * 门限永远相对「当前所处状态的基线」计算，播放一开始就把基线切到播放基线上，
 * 于是 0.2 倍和 1.7 倍的房间都能各自得到合适的门限，不需要事先标定。
 *
 * 另外，判「说完」用的是更低的一条线（滞回）：如果开和关共用一个门限，
 * 语音尾巴在门限附近抖动就会反复开关。
 */

/** 连续采集与 VAD 都以 50ms 为一帧。 */
export const VAD_FRAME_MS = 50;

export interface VadOptions {
  /** 超过基线多少倍算「有人在说话」。 */
  speechFactor: number;
  /** 判「说完」时用更低的线，避免门限附近抖动导致反复开关。 */
  releaseRatio: number;
  /** 连续多少帧超过门限才认为说话开始（滤掉单帧噪声尖峰）。 */
  onsetFrames: number;
  /** 连续多少帧低于门限才认为说完了。 */
  releaseFrames: number;
  /**
   * 播报刚开始的多少帧内只校准播放基线、不判「开口」。
   *
   * 切进播放态时播放基线是从静默底噪起步的，而 TTS 起音远高于「底噪×3」这条门限，
   * 于是播报的第一个字几乎必然被判成用户开口——实测里这会让 ASR 把机器人自己
   * 说的话转写回来当成用户发言。这段时间只喂基线，让门限先追上播报电平。
   */
  playbackGuardFrames?: number;
  /**
   * 播报期「可能有插话」的候选门限：能量超过播报峰值多少倍就交给上层去判。
   *
   * 这里只负责把「可能是人声」的片段挑出来，不等于打断：播报期同样会把音频送给 ASR，
   * 由上层等识别文本回来再决定（噪声没有字，自己的回声会被原文比对挡掉）。
   * 所以门限可以放得比较低，宁可多挑，避免用户正常音量插话被漏掉。
   */
  interruptFactor?: number;
  /** 播报期连续多少帧盖过播报峰值才算候选（滤掉单帧尖峰）。 */
  interruptFrames?: number;
}

export const DEFAULT_VAD_OPTIONS: VadOptions = {
  speechFactor: 3,
  releaseRatio: 0.6,
  // 3 帧 ≈ 150ms：咳嗽、碰麦克风这类瞬态进不来。
  onsetFrames: 3,
  // 12 帧 ≈ 600ms：中文自然停顿通常短于这个值，不会被切成两句。
  releaseFrames: 12,
  // 8 帧 ≈ 400ms：起音阶段只校准播放基线。这段时间本来也没法插话，
  // 之后门限已经跟上播报电平，正常打断不受影响。
  playbackGuardFrames: 8,
  // 只比播报响一点就交给上层判：真正的裁决在 ASR，不在能量。
  interruptFactor: 1.2,
  // 3 帧 ≈ 150ms，与正常开口一致。
  interruptFrames: 3,
};

export type VadEvent = "silence" | "started" | "speaking" | "ended" | "interrupt";

/**
 * 基线的滑动速度。
 *
 * 不能太慢：一次播报只有一两秒，若基线还停在初始值上，播放期门限就会用错房间的
 * 底噪来算，安静房间会被判成"听不到人声"。也不能太快：太快会把一句话的起音
 * 吸收成底噪。0.1 对应约 500ms 时间常数，一轮播报内足够收敛。
 */
const NOISE_ALPHA = 0.1;
// In near-silence the adaptive baseline used to decay to zero, making tiny
// environmental sounds exceed the relative threshold. Keep a small RMS floor.
const MIN_NOISE_RMS = 0.001;
/**
 * 播报峰值参照的回落速度。
 *
 * 句间静音如果让参照快速塌回静默电平，下一句的起音又会被当成插话；
 * 但完全不回落，一次意外的巨响（敲桌子）就会让后面再也打断不了。
 * 0.998/帧 约 20 秒衰一半，够用。
 */
const PLAYBACK_PEAK_DECAY = 0.998;

export class VadGate {
  private noise: number;
  private playingNoise: number;
  private playing = false;
  private hot = 0;
  private cold = 0;
  private speaking = false;
  /** 播报起音还剩多少帧只校准基线不判开口。 */
  private guard = 0;
  /** 播报期电平峰值（慢衰减），是「大声插话」判据的参照。 */
  private playbackPeak = 0;
  /** 播报期连续盖过峰值的帧数。 */
  private interruptHot = 0;

  constructor(
    private readonly options: VadOptions = DEFAULT_VAD_OPTIONS,
    initialNoise = 0.004,
  ) {
    this.noise = Math.max(initialNoise, MIN_NOISE_RMS);
    this.playingNoise = this.noise;
  }

  /** 当前静默基线，调试与界面展示用。 */
  get noiseFloor(): number {
    return this.noise;
  }

  /** 当前生效的基线：播放期间用播放基线，否则用静默基线。 */
  get baseline(): number {
    return this.playing ? this.playingNoise : this.noise;
  }

  /** 当前「开口」门限。 */
  get threshold(): number {
    return this.baseline * this.options.speechFactor;
  }

  /**
   * 播报开始/结束时切换基线。
   *
   * 切进播放态时把播放基线重置成当前静默基线，之后靠播放期间的实际残差自我校准；
   * 切回静默态时保留静默基线（它在播放期间没有被污染，因为播放时的帧只喂给播放基线）。
   */
  setPlaying(playing: boolean): void {
    if (playing === this.playing) return;
    this.playing = playing;
    if (playing) {
      this.playingNoise = this.noise;
      // 播放切换本身会让能量跳变，不该被算成一次开口。
      this.hot = 0;
      // 起音比任何房间校准都更极端：先用它把播放基线抬起来，别急着判开口。
      this.guard = this.options.playbackGuardFrames ?? 8;
      this.playbackPeak = 0;
      this.interruptHot = 0;
    } else {
      this.guard = 0;
      this.playbackPeak = 0;
      this.interruptHot = 0;
    }
  }

  /**
   * 送入一帧能量。
   *
   * 返回事件而不是布尔值，是因为「刚开始说」和「正在说」在使用上完全不同：
   * 前者要立刻打断播报，后者只用来维持状态。
   */
  push(rms: number): VadEvent {
    // 播报刚起音：只拿来校准播放基线。这一段若判成「开口」，ASR 就会把
    // 机器人自己说的话转写回来，当成用户在说。
    if (this.playing && this.guard > 0) {
      this.guard -= 1;
      this.playbackPeak = Math.max(rms, this.playbackPeak * PLAYBACK_PEAK_DECAY);
      this.absorb(rms);
      return "silence";
    }

    const base = this.playing ? this.playingNoise : this.noise;
    const open = base * this.options.speechFactor;
    const close = open * this.options.releaseRatio;

    if (this.speaking) {
      if (rms < close) {
        this.cold += 1;
        this.absorb(rms);
        if (this.cold >= this.options.releaseFrames) {
          this.speaking = false;
          this.cold = 0;
          this.hot = 0;
          return "ended";
        }
      } else {
        this.cold = 0;
      }
      return "speaking";
    }

    // 播报期只报「可能是人声」的候选，不直接判打断：候选同样要等 ASR 文字回来，
    // 由上层比对原文后决定是不是真的在打断（噪声没字、自己的回声会被原文挡掉）。
    if (this.playing) {
      const loud = Math.max(open, this.playbackPeak * (this.options.interruptFactor ?? 2));
      if (rms > loud) {
        // 插话候选既不能进基线、也不能进峰值参照：否则门限与参照被它自己越抬越高，
        // 永远攒不满帧数——这正是打断能力丢失的原因。
        this.interruptHot += 1;
        if (this.interruptHot >= (this.options.interruptFrames ?? 6)) {
          this.interruptHot = 0;
          this.hot = 0;
          this.cold = 0;
          this.speaking = true;
          return "interrupt";
        }
        return "silence";
      }
      this.interruptHot = 0;
      this.playbackPeak = Math.max(rms, this.playbackPeak * PLAYBACK_PEAK_DECAY);
      if (rms <= open) this.absorb(rms);
      return "silence";
    }

    if (rms > open) {
      this.hot += 1;
      if (this.hot >= this.options.onsetFrames) {
        this.speaking = true;
        this.hot = 0;
        this.cold = 0;
        return "started";
      }
      return "silence";
    }

    this.hot = 0;
    this.absorb(rms);
    return "silence";
  }

  /** 只有确认是静音的帧才允许进入基线，否则说话声会被吸收成底噪。 */
  private absorb(rms: number): void {
    if (this.playing) this.playingNoise = Math.max(MIN_NOISE_RMS, this.playingNoise * (1 - NOISE_ALPHA) + rms * NOISE_ALPHA);
    else this.noise = Math.max(MIN_NOISE_RMS, this.noise * (1 - NOISE_ALPHA) + rms * NOISE_ALPHA);
  }
}
