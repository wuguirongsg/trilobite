export class PcmResampler {
  constructor(rate: number, emit: (bytes: ArrayBuffer) => void, limit?: number, frameSamples?: number);
  push(input: Float32Array): void;
  flush(): void;
  samples: number;
}
