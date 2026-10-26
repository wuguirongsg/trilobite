// Incremental area resampler: fractional phase survives render quanta at 44.1/48 kHz.
export class PcmResampler {
  constructor(rate, emit, limit = 480000) {
    this.ratio = rate / 16000;
    this.remaining = this.ratio;
    this.sum = 0;
    this.samples = 0;
    this.frame = [];
    this.emit = emit;
    this.limit = limit;
  }
  push(input) {
    for (const sample of input) {
      let weight = 1;
      while (weight > 1e-9 && this.samples < this.limit) {
        const used = Math.min(weight, this.remaining);
        this.sum += sample * used;
        weight -= used;
        this.remaining -= used;
        if (this.remaining < 1e-9) {
          const value = Math.max(-1, Math.min(1, this.sum / this.ratio));
          this.frame.push(Math.round(value < 0 ? value * 32768 : value * 32767));
          this.samples++;
          this.sum = 0;
          this.remaining = this.ratio;
          if (this.frame.length === 3200) this.flush();
        }
      }
    }
  }
  flush() {
    if (!this.frame.length) return;
    const bytes = new ArrayBuffer(this.frame.length * 2);
    const view = new DataView(bytes);
    this.frame.forEach((value, i) => view.setInt16(i * 2, value, true));
    this.frame = [];
    this.emit(bytes);
  }
}
if (typeof AudioWorkletProcessor !== "undefined") {
  class CaptureProcessor extends AudioWorkletProcessor {
    constructor() {
      super();
      this.stopped = false;
      this.resampler = new PcmResampler(sampleRate, (bytes) => this.port.postMessage({ type: "pcm", bytes }, [bytes]));
      this.port.onmessage = (event) => {
        // 常驻采集由宿主定期续期。不续期就只有 30 秒（见 limit），而全双工会话是
        // 「一直听着」——30 秒后采集静默停掉、界面却还写着「我在听」，比报错更难发现。
        if (event?.data?.type === "reset") {
          this.resampler.samples = 0;
          return;
        }
        this.stopped = true;
        this.resampler.flush();
        this.port.postMessage({ type: "flushed" });
      };
    }
    process(inputs) {
      if (this.stopped) return false;
      const input = inputs[0]?.[0];
      if (input) this.resampler.push(input);
      if (this.resampler.samples >= this.resampler.limit) {
        this.stopped = true;
        this.port.postMessage({ type: "limit" });
      }
      return true;
    }
  }
  registerProcessor("tlb-pcm-capture", CaptureProcessor);
}
