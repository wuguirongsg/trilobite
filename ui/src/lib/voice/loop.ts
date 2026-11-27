/** Continuous microphone and streaming ASR. Playback never suspends capture. */
import { claimVoice, voiceConfigPending, voiceConnection, voiceFetch, type VoiceConfig, type VoiceConnection, type VoiceStatus } from "./client";
import { DEFAULT_VAD_OPTIONS, VadGate, type VadOptions } from "./vad";
import { looksLikeOwnSpeech } from "./selfEcho";

const SAMPLE_RATE = 16000;
// Local 50ms energy frames and ASR's endpoint estimates do not end at exactly
// the same sample. Native logs showed 21–92ms skew rejecting six real finals.
// Bound the matching tolerance; this does not wait or relax speech detection.
const ASR_ENDPOINT_TOLERANCE_MS = 200;
/**
 * 播报结束后的自拾取怀疑窗口。
 *
 * 扬声器停下来的瞬间麦克风里还有几十毫秒的尾巴，最后一句的转写也可能落在这之后；
 * 这段时间内进来的识别结果要跟播报原文比一次，重合就按回声丢掉。
 */
const SELF_ECHO_TAIL_MS = 600;
/** 播报原文的保留时长：句子在生成时到，真正播出可能晚一两秒。 */
const SELF_ECHO_WINDOW_MS = 8000;
/** 50ms 一块，与 VAD 的决策节奏对齐。 */
const BYTES_PER_FRAME = (SAMPLE_RATE * 50) / 1000 * 2;
export type VoiceLoopState = "connecting" | "listening" | "transcribing";

export interface VoiceLoopHandlers {
  /** 用户开口（interrupting=true 表示当时正在播报，这就是「说话即打断」）。 */
  onSpeechStart(interrupting: boolean): void;
  onSpeechEnd(): void;
  onState(state: VoiceLoopState): void;
  onText(text: string): void;
  onPartial?(text: string): void;
  onError(message: string): void;
}

/**
 * 把任意长度的 PCM 包切成固定大小的帧；尾部不足一帧时单独成帧。
 *
 * 尾部只保留整样本（s16le 一个样本 2 字节）。半个样本既算不出 RMS，
 * 发出去还会因为「分包不是偶数字节」让服务端把整条连接判为无效音频。
 */
export function sliceFrames(bytes: ArrayBuffer, size = BYTES_PER_FRAME): ArrayBuffer[] {
  const frames: ArrayBuffer[] = [];
  for (let offset = 0; offset < bytes.byteLength; offset += size) {
    const end = Math.min(offset + size, bytes.byteLength);
    const length = (end - offset) - ((end - offset) % 2);
    if (length <= 0) continue;
    frames.push(bytes.slice(offset, offset + length));
  }
  return frames;
}

/** 一帧的均方根，用来和自适应门限比较。 */
export function rmsOf(bytes: ArrayBuffer): number {
  // 按整样本解释：奇数字节会让 Int16Array 构造直接抛错，把这一帧连同后面的音频一起丢掉。
  const samples = new Int16Array(bytes, 0, bytes.byteLength >> 1);
  if (!samples.length) return 0;
  let sum = 0;
  for (let index = 0; index < samples.length; index += 1) {
    const value = samples[index] / 32768;
    sum += value * value;
  }
  return Math.sqrt(sum / samples.length);
}

/** A local onset is provisional; ASR text confirms it before cancelling speech. */
export class VoiceLoop {
  private stream?: MediaStream;
  private context?: AudioContext;
  private processor?: AudioWorkletNode;
  private socket?: WebSocket;
  private timer?: ReturnType<typeof setTimeout>;
  private rejectReady?: (error: Error) => void;
  private readonly gate: VadGate;
  private playing = false;
  private stopped = false;
  private samples = 0;
  private speechStartMs = -1;
  private speechEndMs = Number.POSITIVE_INFINITY;
  private speechConfirmed = false;
  private lastTranscriptEndMs = -1;
  private partial?: { text: string; end: number };
  /** 本轮播报过的原文，用来识别 ASR 把外放回声转写回来的情况。 */
  private played: { text: string; at: number }[] = [];
  /** 播报结束的时刻（performance.now 口径），用于限定自拾取比对窗口。 */
  private playbackEndedAt = 0;
  private resolved?: VoiceConnection;
  private readonly captureId = crypto.randomUUID();
  private healthTimer?: ReturnType<typeof setInterval>;
  private partialCount = 0;
  private finalCount = 0;
  private acceptedCount = 0;
  /** 服务端要求由前端报段边界（本地非流式识别）。 */
  private segmentEndRequired = false;
  /** onSpeechEnd 只该发一次：豆包在 VAD 结束时发，本地要等 transcript 回来补发。 */
  private speechEndNotified = false;

  /**
   * vadOptions 只覆盖显式传入的字段：生产路径吃默认值；测试模拟「播报起音已过」
   * 时可以传 playbackGuardFrames: 0，单独验证确认与分段逻辑。
   */
  constructor(
    private readonly conversationId: string,
    private readonly handlers: VoiceLoopHandlers,
    vadOptions?: Partial<VadOptions>,
  ) {
    this.gate = new VadGate({ ...DEFAULT_VAD_OPTIONS, ...vadOptions });
  }

  get audioContext(): AudioContext {
    if (!this.context) throw new Error("语音采集尚未启动");
    return this.context;
  }

  get connection(): VoiceConnection {
    if (!this.resolved) throw new Error("语音服务尚未连接");
    return this.resolved;
  }

  setPlaying(playing: boolean) {
    if (playing === this.playing) return;
    this.playing = playing;
    this.gate.setPlaying(playing);
    if (!playing) this.playbackEndedAt = performance.now();
  }

  /** 播报开始时记一句原文，供自拾取比对（对话层在生成句子时告知）。 */
  notePlayedText(text: string): void {
    const trimmed = text.trim();
    if (!trimmed) return;
    const now = performance.now();
    this.played = this.played.filter((item) => now - item.at < SELF_ECHO_WINDOW_MS).slice(-12);
    this.played.push({ text: trimmed, at: now });
  }

  /**
   * 这段识别结果是不是外放回来的自己的声音。
   *
   * 只在「正在播报」或「刚播完」时怀疑：过了窗口还去比对，用户复述机器人刚说的话
   * 就会被误杀成回声。
   */
  private selfEchoReason(text: string): string | undefined {
    const inWindow = this.playing || performance.now() - this.playbackEndedAt < SELF_ECHO_TAIL_MS;
    if (!inWindow) return undefined;
    return this.played.some((item) => looksLikeOwnSpeech(item.text, text)) ? "self_echo" : undefined;
  }

  async start() {
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) {
      throw new Error("当前窗口不支持录音，请在桌面应用中使用");
    }
    this.handlers.onState("connecting");
    const connection = await voiceConnection();
    this.resolved = connection;
    if (this.stopped) return;
    const status = await (await voiceFetch(connection, "/status")).json() as VoiceStatus;
    // 纯本地组合不需要豆包 Key。这里必须和 sidecar 的 require_ready 同口径，
    // 否则本地语音永远起不来机器人会话（dev 下就是这么卡住的）。
    const needsDoubao = !status.config || status.config.asr_provider === "doubao"
      || status.config.tts_provider === "doubao";
    if (!connection.allowed || !status.enabled || (needsDoubao && !status.key_loaded)
      || voiceConfigPending(connection.config as VoiceConfig, status)) {
      throw new Error(needsDoubao
        ? "请先在语音设置中启用并应用豆包配置"
        : "请先在语音设置中启用并应用本地语音配置");
    }
    await claimVoice();
    if (this.stopped) return;
    const context = new AudioContext();
    this.context = context;
    await context.resume();
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    if (this.stopped) { stream.getTracks().forEach((track) => track.stop()); return; }
    this.stream = stream;
    stream.getTracks().forEach((track) => { track.onended = () => this.fail("麦克风连接已断开"); });
    await context.audioWorklet.addModule(new URL("./pcmCapture.worklet.js", import.meta.url));
    if (this.stopped) return;
    const id = this.captureId;
    console.debug("[voice] capture_connecting", { capture_id: id });
    const socket = new WebSocket(`ws://localhost:${connection.port}/voice/asr`);
    this.socket = socket;
    const ready = new Promise<void>((resolve, reject) => {
      this.rejectReady = reject;
      this.timer = setTimeout(() => this.fail("语音连接超时，请重试"), 15_000);
      socket.onopen = () => socket.send(JSON.stringify({
        type: "start", token: connection.token, capture_id: id, window_id: connection.window_id,
        conversation_id: this.conversationId, continuous: true,
        audio: { sample_rate: SAMPLE_RATE, channels: 1, encoding: "pcm_s16le" },
      }));
      socket.onmessage = ({ data }) => {
        if (this.stopped) return;
        try {
          const message = JSON.parse(String(data));
          if (message.capture_id !== id) return;
          if (message.type === "ready") {
            if (typeof message.session_id === "string") this.resolved = { ...connection, session_id: message.session_id };
            if (message.segment_end_required === true) this.segmentEndRequired = true;
            console.debug("[voice] asr_ready", { capture_id: id });
            clearTimeout(this.timer);
            this.rejectReady = undefined;
            resolve();
          } else if (message.type === "partial") {
            this.partialCount += 1;
            const text = String(message.text ?? "");
            const end = message.end_time == null ? NaN : Number(message.end_time);
            this.partial = { text, end };
            this.confirmSpeech(text, end);
            this.handlers.onPartial?.(text);
          } else if (message.type === "transcript") {
            // Ignore late results from a previous utterance after a new onset.
            const text = String(message.text ?? "").trim();
            const end = Number(message.end_time);
            this.finalCount += 1;
            const reason = this.rejectionReason(text, end);
            if (reason) console.warn("[voice] recognition_dropped", {
              capture_id: id, reason, chars: text.length, end_ms: end,
              onset_ms: this.speechStartMs, offset_ms: Number.isFinite(this.speechEndMs) ? this.speechEndMs : null,
            });
            if (this.confirmSpeech(text, end) && end > this.lastTranscriptEndMs) {
              this.acceptedCount += 1;
              this.lastTranscriptEndMs = end;
              console.debug("[voice] recognition_final", { capture_id: id, chars: text.length, audio_tail_ms: Math.max(0, Math.round(this.samples / 16 - end)) });
              this.handlers.onText(text);
              this.speechConfirmed = false;
              // 本地路径的「说完了」要等 transcript 才能确认，这里补发一次；
              // 豆包路径已在 VAD ended 时发过，靠 speechEndNotified 去重。
              if (!this.speechEndNotified && Number.isFinite(this.speechEndMs)) {
                this.speechEndNotified = true;
                this.handlers.onSpeechEnd();
              }
            }
          } else if (message.type === "error") {
            this.fail(message.message ?? "语音识别失败，请重试");
          }
        } catch { this.fail("语音响应格式异常"); }
      };
      socket.onerror = () => this.fail("语音连接失败，请检查网络");
      socket.onclose = () => this.fail("语音连接已断开，请重新点机器人开始");
    });
    await ready;
    if (this.stopped) return;
    const processor = new AudioWorkletNode(context, "tlb-pcm-capture", {
      processorOptions: { continuous: true, frameSamples: 800 },
    });
    this.processor = processor;
    processor.port.onmessage = ({ data }) => {
      if (!this.stopped && data.type === "pcm") this.onPcm(data.bytes as ArrayBuffer);
    };
    const source = context.createMediaStreamSource(stream);
    const sink = context.createGain();
    sink.gain.value = 0;
    source.connect(processor).connect(sink).connect(context.destination);
    // Wall-clock sampling also exposes a suspended context / stalled worklet.
    this.healthTimer = setInterval(() => console.debug("[voice] capture_health", {
      capture_id: id, audio_ms: Math.round(this.samples / 16), context: context.state,
      partials: this.partialCount, finals: this.finalCount, accepted: this.acceptedCount,
      socket_state: socket.readyState, buffered_bytes: socket.bufferedAmount,
    }), 5000);
    this.handlers.onState("listening");
  }

  stop() {
    if (this.stopped) return;
    this.stopped = true;
    console.debug("[voice] capture_stopped", { capture_id: this.captureId, audio_ms: Math.round(this.samples / 16) });
    clearInterval(this.healthTimer);
    clearTimeout(this.timer);
    this.rejectReady?.(new Error("语音已停止"));
    this.rejectReady = undefined;
    this.stream?.getTracks().forEach((track) => { track.onended = null; track.stop(); });
    this.processor?.disconnect();
    if (this.socket) {
      this.socket.onopen = null;
      this.socket.onmessage = null;
      this.socket.onerror = null;
      this.socket.onclose = null;
      this.socket.close();
    }
    const context = this.context;
    this.context = undefined;
    if (context && context.state !== "closed") void context.close().catch(() => undefined);
  }

  private fail(message: string) {
    if (this.stopped) return;
    console.warn("[voice] capture_error", { capture_id: this.captureId, message });
    this.stop();
    this.handlers.onError(message);
  }

  private confirmSpeech(text: string, end: number): boolean {
    // Energy alone cannot distinguish a key tap, a chair or an actual word.
    // Timestamped partial text allows early interruption without waiting for
    // ASR's final punctuation/second pass, and rejects stale previous speech.
    if (this.rejectionReason(text, end)) return false;
    if (!this.speechConfirmed) {
      this.speechConfirmed = true;
      console.debug("[voice] speech_confirmed", { capture_id: this.captureId, interrupting: this.playing });
      this.handlers.onSpeechStart(this.playing);
    }
    return true;
  }

  private rejectionReason(text: string, end: number): string | undefined {
    if (this.speechStartMs < 0) return "no_local_onset";
    if (!Number.isFinite(end)) return "invalid_timestamp";
    if (end < this.speechStartMs - 200) return "before_local_onset";
    if (end > this.speechEndMs + ASR_ENDPOINT_TOLERANCE_MS) return "after_local_end";
    if (end <= this.lastTranscriptEndMs) return "already_consumed";
    if (!/[\p{L}\p{N}]/u.test(text)) return "no_words";
    if (this.selfEchoReason(text)) return "self_echo";
  }

  private onPcm(bytes: ArrayBuffer) {
    if (this.socket?.readyState !== WebSocket.OPEN || this.socket.bufferedAmount > 32000) {
      this.fail("语音网络跟不上录音，请重新开始");
      return;
    }
    for (const frame of sliceFrames(bytes)) {
      this.samples += frame.byteLength / 2;
      const event = this.gate.push(rmsOf(frame));
      if (event === "interrupt" || event === "started") {
        console.debug("[voice] speech_candidate", { capture_id: this.captureId, audio_ms: this.samples / 16, playback: this.playing });
        this.speechStartMs = this.samples / 16 - 150;
        this.speechEndMs = Number.POSITIVE_INFINITY;
        this.speechConfirmed = false;
        this.speechEndNotified = false;
        if (this.partial) this.confirmSpeech(this.partial.text, this.partial.end);
      } else if (event === "ended") {
        this.speechEndMs = this.samples / 16;
        // 本地非流式没有 partial 来确认语音，服务端又要等一个明确的边界才切段，
        // 所以由前端在「说完了」这一刻报 segment_end，边界只认这一套 VAD。
        if (this.segmentEndRequired) {
          this.socket?.send(JSON.stringify({ type: "segment_end", end_ms: Math.round(this.speechEndMs) }));
        }
        // 本地路径此时 speechConfirmed 还是 false（transcript 还没回来），
        // 由 transcript 分支补发 onSpeechEnd，避免重复触发。
        if (this.speechConfirmed && !this.speechEndNotified) {
          this.speechEndNotified = true;
          this.handlers.onSpeechEnd();
        }
      }
      // 播报期照常上传：打断要靠 ASR 认字，改发静音会让插话彻底失效。
      // 机器人自己声音的转写由 rejectionReason 里的原文比对挡掉（self_echo）。
      this.socket.send(frame);
    }
  }
}
