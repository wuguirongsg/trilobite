import type { Frame } from "./source";

export interface Change { before: Frame; after: Frame }
export const HISTORY_LIMIT = 8;
const WIDTH = 384, HEIGHT = 216;

// A local tile can carry an important word even when most of the screen is
// unchanged. Compare with the last settled frame, not just the previous sample.
export function changed(a: Uint8ClampedArray, b: Uint8ClampedArray) {
  const tiles = new Uint16Array(WIDTH * HEIGHT / 64);
  let total = 0;
  for (let i = 0; i < a.length; i += 4) {
    const delta = Math.max(Math.abs(a[i] - b[i]), Math.abs(a[i + 1] - b[i + 1]), Math.abs(a[i + 2] - b[i + 2]));
    if (delta < 32) continue;
    const p = i / 4;
    const tile = Math.floor(p / (8 * WIDTH)) * (WIDTH / 8) + Math.floor((p % WIDTH) / 8);
    if (++tiles[tile] >= 10 || ++total >= 160) return true;
  }
  return false;
}

type Sample = { frame: Frame; pixels: Uint8ClampedArray };

// Camera exposure and sensor noise need a different threshold from small
// desktop text. Remove uniform brightness drift before measuring motion.
export function cameraChanged(a: Uint8ClampedArray, b: Uint8ClampedArray) {
  const count = a.length / 4;
  let brightness = 0;
  const luminance = (pixels: Uint8ClampedArray, i: number) =>
    (pixels[i] + 2 * pixels[i + 1] + pixels[i + 2]) / 4;
  for (let i = 0; i < a.length; i += 4) brightness += luminance(b, i) - luminance(a, i);
  brightness /= count;
  let changedPixels = 0;
  for (let i = 0; i < a.length; i += 4) {
    if (Math.abs(luminance(b, i) - luminance(a, i) - brightness) >= 24) changedPixels++;
  }
  return changedPixels >= count * .02;
}

export function changeDetector(onChange: (event: Change) => void, camera = false) {
  const differs = camera ? cameraChanged : changed;
  let anchor: Sample | undefined;
  let previous: Sample | undefined;
  let quiet: number | undefined, deadline: number | undefined;
  function clear() {
    window.clearTimeout(quiet);
    window.clearTimeout(deadline);
    quiet = deadline = undefined;
  }
  function settle() {
    clear();
    if (!anchor || !previous || !differs(anchor.pixels, previous.pixels)) return;
    const before = anchor.frame;
    anchor = previous;
    onChange({ before, after: previous.frame });
  }
  return {
    push(sample: Sample) {
      if (!anchor || anchor.frame.session !== sample.frame.session) {
        clear();
        anchor = previous = sample;
        return;
      }
      if (previous && sample.frame.sequence <= previous.frame.sequence) return;
      const moving = previous && differs(previous.pixels, sample.pixels);
      previous = sample;
      if (!differs(anchor.pixels, sample.pixels)) {
        clear();
        return;
      }
      // ScreenCaptureKit may send no further image when the screen settles.
      deadline ??= window.setTimeout(settle, camera ? 1000 : 2200);
      if (moving || quiet === undefined) {
        window.clearTimeout(quiet);
        quiet = window.setTimeout(settle, 600);
      }
    },
    stop() { clear(); anchor = previous = undefined; },
  };
}

// Decode in memory, keeping one pending frame if the decoder falls behind.
export function observeChanges(onChange: (change: Change) => void, onError: () => void, camera = false) {
  const detector = changeDetector(onChange, camera);
  const canvas = document.createElement("canvas");
  canvas.width = WIDTH;
  canvas.height = HEIGHT;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  let pending: Frame | undefined;
  let busy = false, stopped = false;
  async function drain() {
    busy = true;
    try {
      while (!stopped && pending) {
        const frame = pending;
        pending = undefined;
        const image = new Image();
        image.src = frame.jpeg;
        await image.decode();
        if (stopped) return;
        if (!ctx) throw new Error("canvas");
        ctx.drawImage(image, 0, 0, WIDTH, HEIGHT);
        detector.push({ frame, pixels: ctx.getImageData(0, 0, WIDTH, HEIGHT).data });
      }
    } catch {
      if (!stopped) onError();
    } finally {
      busy = false;
    }
  }
  return {
    push(frame: Frame) {
      if (stopped) return;
      pending = frame;
      if (!busy) void drain();
    },
    stop() {
      stopped = true;
      pending = undefined;
      detector.stop();
      canvas.width = canvas.height = 0;
    },
  };
}
