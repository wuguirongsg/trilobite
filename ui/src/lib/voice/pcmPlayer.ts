/** Bounded PCM16 scheduler. stop() synchronously silences every scheduled node. */
export class PcmPlayer {
  private nodes = new Set<AudioBufferSourceNode>();
  private tail = 0;
  private markers: { end: number; complete: () => void }[] = [];
  private generation = 0;

  constructor(private readonly context: AudioContext, private readonly onPlaying: (playing: boolean) => void) {}

  get playing(): boolean { return this.nodes.size > 0; }

  async append(pcm: Uint8Array, signal: AbortSignal) {
    if (pcm.byteLength % 2) throw new Error("语音音频分包无效");
    const generation = this.generation;
    const view = new DataView(pcm.buffer, pcm.byteOffset, pcm.byteLength);
    // Even a large provider chunk must not create an unbounded playback queue.
    for (let offset = 0; offset < pcm.byteLength; offset += 4800) {
      while (this.tail - this.context.currentTime > 1 && !signal.aborted && generation === this.generation) {
        await new Promise<void>((resolve) => setTimeout(resolve, 20));
      }
      if (signal.aborted || generation !== this.generation) return;
      const samples = Math.min(4800, pcm.byteLength - offset) / 2;
      const buffer = this.context.createBuffer(1, samples, 24000);
      const output = buffer.getChannelData(0);
      for (let i = 0; i < samples; i++) output[i] = view.getInt16(offset + i * 2, true) / 32768;
      const source = this.context.createBufferSource();
      source.buffer = buffer;
      source.connect(this.context.destination);
      const at = Math.max(this.context.currentTime + 0.01, this.tail);
      this.tail = at + buffer.duration;
      const wasPlaying = this.playing;
      this.nodes.add(source);
      source.onended = () => {
        if (generation !== this.generation) return;
        this.nodes.delete(source);
        source.disconnect();
        const finished = this.markers.filter((marker) => marker.end <= this.context.currentTime + 0.002);
        this.markers = this.markers.filter((marker) => !finished.includes(marker));
        finished.forEach((marker) => marker.complete());
        if (!this.playing) this.onPlaying(false);
      };
      source.start(at);
      if (!wasPlaying) this.onPlaying(true);
    }
  }

  markSentence(complete: () => void) {
    if (this.tail <= this.context.currentTime && !this.playing) complete();
    else this.markers.push({ end: this.tail, complete });
  }

  async drain(signal: AbortSignal) {
    while (this.playing && !signal.aborted) await new Promise<void>((resolve) => setTimeout(resolve, 20));
  }

  stop() {
    this.generation++;
    for (const source of this.nodes) {
      source.onended = null;
      source.stop();
      source.disconnect();
    }
    this.nodes.clear();
    this.markers = [];
    this.tail = 0;
    this.onPlaying(false);
  }
}
