/** Bounded PCM16 scheduler. stop() synchronously silences every scheduled node. */
export class PcmPlayer {
  private nodes = new Map<AudioBufferSourceNode, number>();
  private scheduled = 0;
  private tail = 0;
  private markers: { through: number; complete: () => void }[] = [];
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
      this.nodes.set(source, ++this.scheduled);
      source.onended = () => {
        if (generation !== this.generation) return;
        if (!this.nodes.delete(source)) return;
        source.disconnect();
        // AudioContext.currentTime can trail a node's ended event by a render
        // quantum. Only ended callbacks prove completion, including if they
        // arrive out of order. Later sentences cannot hold earlier markers.
        const through = (this.nodes.values().next().value ?? this.scheduled + 1) - 1;
        const finished = this.markers.filter((marker) => marker.through <= through);
        this.markers = this.markers.filter((marker) => !finished.includes(marker));
        finished.forEach((marker) => marker.complete());
        if (!this.playing) this.onPlaying(false);
      };
      source.start(at);
      if (!wasPlaying) this.onPlaying(true);
    }
  }

  markSentence(complete: () => void) {
    if (!this.playing) complete();
    else this.markers.push({ through: this.scheduled, complete });
  }

  async drain(signal: AbortSignal) {
    while (this.playing && !signal.aborted) await new Promise<void>((resolve) => setTimeout(resolve, 20));
  }

  stop() {
    this.generation++;
    for (const source of this.nodes.keys()) {
      source.onended = null;
      source.stop();
      source.disconnect();
    }
    this.nodes.clear();
    this.markers = [];
    this.tail = 0;
    this.scheduled = 0;
    this.onPlaying(false);
  }
}
