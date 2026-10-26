/**
 * 常驻语音回路：一直听着，自动断句，每句实时转写一次。
 *
 * 为什么不复用 VoiceCapture：那个类是一次性的——点一次、说一句、断开。
 * 每句话都重新申请麦克风、重建 AudioContext，用户会听到明显的起手延迟，
 * 而且权限提示、设备抖动都会反复出现。全双工要求「采集永不中断」，
 * 只有「这一句什么时候算说完」是由 VAD 决定的。
 *
 * 一个容易被忽略的硬约束：服务端 /asr 会校验音频是否按实时速率到达
 * （累计音频时长不能超过实际耗时太多）。所以不能先把整句攒下来再一次性发，
 * 必须从确认开口那一刻起就边采边发。这也是为什么预滚（pre-roll）只能很小：
 * 开口确认需要几帧，那几帧必须补发，但补发量一旦大到超过实时预算就会被拒。
 */
import { claimVoice, voiceConfigPending, voiceConnection, voiceFetch, type VoiceConfig, type VoiceConnection, type VoiceStatus } from "./client";
import { VadGate } from "./vad";

const SAMPLE_RATE = 16000;
/** 50ms 一块，与 VAD 的决策节奏对齐。 */
const BYTES_PER_FRAME = (SAMPLE_RATE * 50) / 1000 * 2;
/** 开口确认前保留的音频：太短会丢字头，太长会让补发超出实时预算。 */
const PRE_ROLL_FRAMES = 8;
/** 单句上限：接近服务端的 30 秒硬限制，留出收尾余量。 */
const MAX_UTTERANCE_FRAMES = 500;

export type VoiceLoopState = "connecting" | "listening" | "transcribing";

export interface VoiceLoopHandlers {
  /** 用户开口（interrupting=true 表示当时正在播报，这就是「说话即打断」）。 */
  onSpeechStart(interrupting: boolean): void;
  onSpeechEnd(): void;
  onState(state: VoiceLoopState): void;
  onText(text: string): void;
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

/**
 * 一句话对应的那一次识别会话。
 *
 * 它自己管住「先建的连接还没 ready 就开始来音频」这个竞态：ready 之前的帧排队，
 * ready 之后按序发出去，顺序不能乱——识别是按时间顺序拼的。
 */
class UtteranceAsr {
  private readonly socket: WebSocket;
  private queue: ArrayBuffer[] = [];
  private ready = false;
  private finished = false;
  private settled = false;
  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor(
    connection: VoiceConnection,
    private readonly conversationId: string,
    private readonly onText: (text: string) => void,
    private readonly onError: (message: string) => void,
    private readonly onSettled: () => void,
  ) {
    this.id = crypto.randomUUID();
    this.socket = new WebSocket(`ws://localhost:${connection.port}/voice/asr`);
    this.timer = setTimeout(() => this.fail("语音连接超时，请重试"), 15000);
    this.socket.onopen = () => this.socket.send(JSON.stringify({
      type: "start", token: connection.token, capture_id: this.id, window_id: connection.window_id,
      conversation_id: this.conversationId,
      audio: { sample_rate: SAMPLE_RATE, channels: 1, encoding: "pcm_s16le" },
    }));
    this.socket.onmessage = (event) => {
      let message: { type?: string; capture_id?: string; text?: string; message?: string };
      try { message = JSON.parse(String(event.data)); } catch { this.fail("语音响应格式异常"); return; }
      if (message.capture_id !== this.id) return;
      if (message.type === "ready") {
        clearTimeout(this.timer);
        this.timer = undefined;
        this.ready = true;
        for (const frame of this.queue) this.sendRaw(frame);
        this.queue = [];
        if (this.finished) this.sendFinish();
      } else if (message.type === "transcript") {
        this.settle();
        const text = String(message.text ?? "").trim();
        if (text) this.onText(text);
        this.close();
      } else if (message.type === "error") {
        this.fail(message.message ?? "转写失败，请重试");
      }
    };
    this.socket.onerror = () => this.fail("语音连接失败，请检查设置与网络");
    this.socket.onclose = () => this.fail("语音连接已断开，请重试");
  }

  readonly id: string;

  push(frame: ArrayBuffer) {
    // finished 之后一个字节都不能再发：服务端收到 finish 就把这条连接判定为「正在收尾」，
    // 之后的任何音频都会被当作流式协议违规，整条连接作废。
    if (this.settled || this.finished) return;
    if (!this.ready) { this.queue.push(frame); return; }
    this.sendRaw(frame);
  }

  /** 说完了：把最后一点音频推出去，再告诉服务端可以出结果。 */
  finish() {
    if (this.settled || this.finished) return;
    this.finished = true;
    if (this.ready) this.sendFinish();
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.fail("转写超时，请重试"), 16000);
  }

  cancel() {
    if (this.settled) return;
    this.settled = true;
    clearTimeout(this.timer);
    this.timer = undefined;
    this.onSettled();
    this.close();
  }

  private sendRaw(frame: ArrayBuffer) {
    // 服务端对空包、奇数字节、超过 6400 字节一律判无效；这里先挡一道。
    if (frame.byteLength < 2 || frame.byteLength % 2 || frame.byteLength > 6400) return;
    if (this.socket.readyState !== WebSocket.OPEN) return;
    this.socket.send(frame);
  }

  private sendFinish() {
    if (this.socket.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ type: "finish" }));
  }

  private settle() {
    if (this.settled) return;
    this.settled = true;
    clearTimeout(this.timer);
    this.timer = undefined;
    this.onSettled();
  }

  private fail(message: string) {
    if (this.settled) return;
    this.settle();
    this.onError(message);
    this.close();
  }

  private close() {
    this.socket.onopen = null;
    this.socket.onmessage = null;
    this.socket.onerror = null;
    this.socket.onclose = null;
    if (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING) this.socket.close();
  }
}

export class VoiceLoop {
  private stream?: MediaStream;
  private context?: AudioContext;
  private processor?: AudioWorkletNode;
  private resetTimer?: ReturnType<typeof setInterval>;
  private readonly gate = new VadGate();
  /** 开口之前也在滚动保留的音频，用来补回被确认延迟吞掉的字头。 */
  private readonly preRoll: ArrayBuffer[] = [];
  private utterance?: UtteranceAsr;
  private utteranceFrames = 0;
  private playing = false;
  private stopped = false;
  private connection?: VoiceConnection;

  constructor(
    private readonly conversationId: string,
    private readonly handlers: VoiceLoopHandlers,
  ) {}

  /** 播报开始/结束时调用：播放期间回声残差更高，门限要跟着抬。 */
  setPlaying(playing: boolean) {
    if (playing === this.playing) return;
    this.playing = playing;
    this.gate.setPlaying(playing);
  }

  async start() {
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) {
        throw new Error("当前窗口不支持录音，请在桌面应用中使用");
      }
      this.handlers.onState("connecting");
      const resolved = await voiceConnection();
      this.connection = resolved;
      const status = await (await voiceFetch(resolved, "/status")).json() as VoiceStatus;
      if (!resolved.allowed || !status.enabled || !status.key_loaded
        || voiceConfigPending(resolved.config as VoiceConfig, status)) {
        throw new Error("请先在语音设置中启用并应用豆包配置");
      }
      await claimVoice();
      if (this.stopped) return;
      this.context = new AudioContext();
      await this.context.resume();
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (this.stopped) { stream.getTracks().forEach((track) => track.stop()); return; }
      this.stream = stream;
      stream.getTracks().forEach((track) => {
        track.onended = () => this.handlers.onError("麦克风连接已断开");
      });
      await this.context.audioWorklet.addModule(new URL("./pcmCapture.worklet.js", import.meta.url));
      if (this.stopped) return;
      const processor = new AudioWorkletNode(this.context, "tlb-pcm-capture");
      this.processor = processor;
      processor.port.onmessage = ({ data }) => {
        if (this.stopped) return;
        if (data.type === "pcm") this.onPcm(data.bytes as ArrayBuffer);
        else if (data.type === "limit") this.handlers.onError("麦克风采集已中断，请重新点一下机器人");
      };
      // worklet 自带 30 秒单次上限（原本是给「按住说一句」设计的）。常驻会话必须定期续期，
      // 否则到点就静默停止采集——界面还显示「我在听」，实际什么都收不到。
      this.resetTimer = setInterval(() => processor.port.postMessage({ type: "reset" }), 20_000);
      const source = this.context.createMediaStreamSource(stream);
      const sink = this.context.createGain();
      sink.gain.value = 0;
      source.connect(processor).connect(sink).connect(this.context.destination);
      this.handlers.onState("listening");
    } catch (error) {
      if (this.stopped) return;
      this.handlers.onError(error instanceof DOMException && error.name === "NotAllowedError"
        ? "麦克风权限被拒绝，请在系统设置中允许后重试"
        : error instanceof Error ? error.message : "无法开始语音会话");
    }
  }

  stop() {
    if (this.stopped) return;
    this.stopped = true;
    this.utterance?.cancel();
    this.utterance = undefined;
    this.stream?.getTracks().forEach((track) => { track.onended = null; track.stop(); });
    this.stream = undefined;
    this.processor?.disconnect();
    this.processor = undefined;
    if (this.resetTimer !== undefined) {
      clearInterval(this.resetTimer);
      this.resetTimer = undefined;
    }
    const context = this.context;
    this.context = undefined;
    if (context && context.state !== "closed") void context.close().catch(() => undefined);
  }

  private onPcm(bytes: ArrayBuffer) {
    const connection = this.connection;
    if (!connection) return;
    for (const frame of sliceFrames(bytes)) {
      const event = this.gate.push(rmsOf(frame));
      if (event === "started") {
        this.beginUtterance(connection, true);
      } else if (event === "ended") {
        this.endUtterance();
      }
      if (this.utterance) {
        this.utterance.push(frame);
        this.utteranceFrames += 1;
        if (this.utteranceFrames >= MAX_UTTERANCE_FRAMES) this.endUtterance();
      } else {
        this.preRoll.push(frame);
        if (this.preRoll.length > PRE_ROLL_FRAMES) this.preRoll.shift();
      }
    }
  }

  /** 开口：把预滚的音频补进去，否则第一个字会被 VAD 的确认延迟吃掉。 */
  private beginUtterance(connection: VoiceConnection, interrupting: boolean) {
    this.utteranceFrames = 0;
    this.handlers.onSpeechStart(interrupting && this.playing);
    let created: UtteranceAsr | undefined;
    // 回调里必须确认释放的是「自己这一句」：上一句的转写可能在新一句已经开始后才回来，
    // 那时无条件清空会把正在说的这句一起丢掉。
    const release = () => { if (created && this.utterance === created) this.utterance = undefined; };
    created = new UtteranceAsr(
      connection, this.conversationId,
      (text) => { release(); this.handlers.onState("listening"); this.handlers.onText(text); },
      (message) => { release(); this.handlers.onState("listening"); this.handlers.onError(message); },
      () => { this.utteranceFrames = 0; },
    );
    this.utterance = created;
    for (const frame of this.preRoll) created.push(frame);
    this.preRoll.length = 0;
  }

  /**
   * 说完：立刻把这一句交出去，并停止向它推帧。
   *
   * 必须马上清掉引用——否则句尾之后每一帧都会在 finish 之后再发一次，
   * 服务端把它当成流式协议违规，用户看到的就是「音频分包无效」。
   * 顺手也让预滚重新开始积累，下一句才不会丢掉字头。
   */
  private endUtterance() {
    const utterance = this.utterance;
    if (!utterance) return;
    this.utterance = undefined;
    this.handlers.onState("transcribing");
    this.handlers.onSpeechEnd();
    utterance.finish();
  }
}
