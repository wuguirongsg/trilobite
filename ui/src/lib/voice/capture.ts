import type { VoiceConnection } from "./client";

export class VoiceCapture {
  private stopped = false;
  private finishing = false;
  private socket?: WebSocket;
  private stream?: MediaStream;
  private context?: AudioContext;
  private processor?: AudioWorkletNode;
  private timer?: ReturnType<typeof setTimeout>;
  private flush?: () => void;
  private ready?: () => void;
  private rejectReady?: (error: Error) => void;
  readonly id = crypto.randomUUID();
  constructor(private onText: (text: string) => void, private onError: (error: string) => void,
    private onRecording: () => void, private onFinishing: () => void, private conversationId: string) {}

  async start(connection: VoiceConnection) {
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) throw new Error("当前窗口不支持录音，请在桌面应用中使用");
      this.context = new AudioContext();
      await this.context.resume();
      const stream = await navigator.mediaDevices.getUserMedia({ audio: {
        channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true,
      } });
      if (this.stopped) { stream.getTracks().forEach((track) => track.stop()); return; }
      this.stream = stream;
      stream.getTracks().forEach((track) => { track.onended = () => this.fail("麦克风连接已断开，请重新录音"); });
      await this.context.audioWorklet.addModule(new URL("./pcmCapture.worklet.js", import.meta.url));
      if (this.stopped) return;
      const socket = new WebSocket(`ws://localhost:${connection.port}/voice/asr`);
      this.socket = socket;
      const ready = new Promise<void>((resolve, reject) => { this.ready = resolve; this.rejectReady = reject; });
      this.timer = setTimeout(() => this.fail("语音连接超时，请重试"), 15000);
      socket.onopen = () => socket.send(JSON.stringify({ type: "start", token: connection.token,
        capture_id: this.id, window_id: connection.window_id, conversation_id: this.conversationId,
        audio: { sample_rate: 16000, channels: 1, encoding: "pcm_s16le" } }));
      socket.onmessage = (event) => {
        if (this.stopped) return;
        let message;
        try { message = JSON.parse(event.data); } catch { this.fail("语音响应格式异常"); return; }
        if (message.capture_id !== this.id) return;
        if (message.type === "ready") { clearTimeout(this.timer); this.ready?.(); }
        else if (message.type === "transcript") { const text = String(message.text); this.cancel(); this.onText(text); }
        else if (message.type === "error") this.fail(message.message ?? "转写失败，请重试");
      };
      socket.onerror = () => this.fail("语音连接失败，请检查设置与网络");
      socket.onclose = () => { if (!this.stopped) this.fail("语音连接已断开，请重试"); };
      await ready;
      if (this.stopped) return;
      const processor = new AudioWorkletNode(this.context, "tlb-pcm-capture");
      this.processor = processor;
      processor.port.onmessage = ({ data }) => {
        if (this.stopped) return;
        if (data.type === "pcm") {
          if (socket.readyState !== WebSocket.OPEN || socket.bufferedAmount > 32000) { this.fail("语音网络跟不上录音，请重试"); return; }
          socket.send(data.bytes);
        } else if (data.type === "flushed") this.flush?.();
        else if (data.type === "limit") void this.finish();
      };
      const source = this.context.createMediaStreamSource(stream);
      const silence = this.context.createGain();
      silence.gain.value = 0;
      source.connect(processor).connect(silence).connect(this.context.destination);
      this.onRecording();
      this.timer = setTimeout(() => void this.finish(), 30000);
    } catch (error) {
      if (!this.stopped) this.fail(error instanceof DOMException && error.name === "NotAllowedError"
        ? "麦克风权限被拒绝，请在系统设置中允许后重试" : error instanceof Error ? error.message : "无法开始录音");
    }
  }
  async finish() {
    if (this.stopped || this.finishing || !this.processor) return;
    this.finishing = true;
    clearTimeout(this.timer);
    this.onFinishing();
    const flushed = new Promise<void>((resolve) => { this.flush = resolve; });
    this.processor.port.postMessage("flush");
    let timeout: ReturnType<typeof setTimeout> | undefined;
    const complete = await Promise.race([flushed.then(() => true), new Promise<boolean>((resolve) => { timeout = setTimeout(() => resolve(false), 1000); })]);
    clearTimeout(timeout);
    if (!complete) { this.fail("录音尾包处理超时，请重新录音"); return; }
    this.releaseMicrophone();
    if (this.stopped) return;
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ type: "finish" }));
    this.timer = setTimeout(() => this.fail("转写超时，请重新录音"), 16000);
  }
  private releaseMicrophone() {
    this.stream?.getTracks().forEach((track) => { track.onended = null; track.stop(); });
    this.stream = undefined;
    this.processor?.disconnect();
    this.processor = undefined;
    const context = this.context;
    this.context = undefined;
    if (context && context.state !== "closed") void context.close().catch(() => undefined);
  }
  cancel() {
    if (this.stopped) return;
    this.stopped = true;
    clearTimeout(this.timer);
    this.rejectReady?.(new Error("cancelled"));
    this.flush?.();
    this.releaseMicrophone();
    this.socket?.close();
  }
  private fail(error: string) { if (!this.stopped) { this.cancel(); this.onError(error); } }
}
