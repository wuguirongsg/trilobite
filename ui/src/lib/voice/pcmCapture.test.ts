import { describe, expect, it } from "vitest";
import { PcmResampler } from "./pcmCapture.worklet.js";
import { mergeTranscript } from "./client";

describe("microphone PCM", () => {
  for (const rate of [44100, 48000]) it(`resamples ${rate}Hz quanta to 16kHz little-endian mono`, () => {
    const frames: ArrayBuffer[] = [];
    const encoder = new PcmResampler(rate, (frame) => frames.push(frame));
    const input = new Float32Array(rate).fill(0.5);
    for (let i = 0; i < input.length; i += 128) encoder.push(input.subarray(i, i + 128));
    encoder.flush();
    expect(encoder.samples).toBe(16000);
    expect(frames.reduce((sum, frame) => sum + frame.byteLength, 0)).toBe(32000);
    expect(frames.every((frame) => frame.byteLength <= 6400)).toBe(true);
    expect(new DataView(frames[0]).getInt16(0, true)).toBe(16384);
  });
  it("limits capture to thirty seconds and flushes a partial final frame", () => {
    const frames: ArrayBuffer[] = [];
    const encoder = new PcmResampler(48000, (frame) => frames.push(frame));
    encoder.push(new Float32Array(48000 * 31)); encoder.flush();
    expect(frames.reduce((n, frame) => n + frame.byteLength, 0)).toBe(960000);
    const short = new PcmResampler(16000, (frame) => frames.push(frame));
    short.push(new Float32Array([-2, 2])); short.flush();
    expect(Array.from(new Uint8Array(frames[frames.length - 1]))).toEqual([0, 128, 255, 127]);
  });
  it("supports a continuous session with real 50ms packets beyond thirty seconds", () => {
    const frames: ArrayBuffer[] = [];
    const encoder = new PcmResampler(16000, (frame) => frames.push(frame), Number.POSITIVE_INFINITY, 800);
    encoder.push(new Float32Array(16000 * 31));
    expect(encoder.samples).toBe(16000 * 31);
    expect(frames).toHaveLength(620);
    expect(frames.every((frame) => frame.byteLength === 1600)).toBe(true);
  });
});
describe("transcript preview", () => {
  it("preserves the draft on append and replaces only on explicit choice", () => {
    expect(mergeTranscript("原有草稿", "识别结果", false)).toBe("原有草稿\n识别结果");
    expect(mergeTranscript("原有草稿", "改过的结果", true)).toBe("改过的结果");
  });
});
