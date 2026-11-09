/**
 * Agent 运行时音效引擎（实验性，REQ-AUDIO-1）。
 *
 * 结构约束（来自 tmp/sfx-lab/agent-canon.html 的听感验证）：
 * - 和声与节拍固定：卡农进行 D-A-Bm-F#m-G-D-G-A，8 小节一轮，BPM 80。
 * - agent 事件不改变音符，只改「哪些声部在响」与音色明暗。
 * - 只有当前选中的会话发声；切走即淡出，不残留持续音。
 *
 * 这一层刻意不做多 agent 对位：用户在哪个会话上，就只播那个会话。
 */
import { useAgentStore } from "../../stores/agentStore";

const STORAGE_KEY = "tlb:agent-audio";

const BPM = 80;
const BEAT = 60 / BPM;
const BAR = BEAT * 4;

/** 无新事件多久后收尾（模型长思考可能几十秒没有事件，不能太短）。 */
const IDLE_FADE_MS = 90_000;
/** done 之后的自然收尾时长。 */
const TAIL_MS = 2600;
/** 高音闪烁的最小间隔，避免并行工具把提示音堆成噪音。 */
const HIGH_MIN_GAP_MS = 1200;

interface HarmonyBar {
  name: string;
  root: number;
  notes: [number, number, number];
}

/** 卡农和声，D 大调；每小节一个和弦，8 小节循环。 */
const HARMONY: HarmonyBar[] = [
  { name: "D", root: 38, notes: [62, 66, 69] },
  { name: "A", root: 45, notes: [61, 64, 69] },
  { name: "Bm", root: 47, notes: [62, 66, 71] },
  { name: "F#m", root: 42, notes: [61, 66, 69] },
  { name: "G", root: 43, notes: [62, 67, 71] },
  { name: "D", root: 38, notes: [62, 66, 69] },
  { name: "G", root: 43, notes: [62, 67, 71] },
  { name: "A", root: 45, notes: [61, 64, 69] },
];

/** Pachelbel 主题（二分音符），每小节两个音。 */
const MELODY: Array<[number, number]> = [
  [78, 76],
  [74, 73],
  [71, 69],
  [71, 73],
  [74, 73],
  [71, 69],
  [67, 66],
  [67, 64],
];

type LayerName = "bass" | "pad" | "arp" | "melody" | "high";

const LAYER_NAMES: LayerName[] = ["bass", "pad", "arp", "melody", "high"];

export interface AgentAudioSignal {
  /** SSE 事件类型：run_start / thought / tool_start / tool_end / commentary / done / error / cancelled */
  type: string;
  conversationId: string;
  /** tool_end 的成功标志；缺省视为成功。 */
  ok?: boolean;
  /** 工具名，用于区分普通工具与计划类工具。 */
  toolName?: string;
}

interface Layers {
  bass: number;
  pad: number;
  arp: number;
  melody: number;
  high: number;
}

function zeroLayers(): Layers {
  return { bass: 0, pad: 0, arp: 0, melody: 0, high: 0 };
}

const layers: Layers = zeroLayers();
const targets: Layers = zeroLayers();

let ctx: AudioContext | null = null;
let master: GainNode | null = null;
let music: GainNode | null = null;
let tone: BiquadFilterNode | null = null;
let noiseBuf: AudioBuffer | null = null;

let pumpTimer: number | null = null;
let running = false;
let nextBeatTime = 0;
let beatIndex = 0;

let activeConversationId: string | null = null;
let lastSignalAt = 0;
let lastHighAt = 0;
let successStreak = 0;
let tailTimer: number | null = null;

let tension = 0.15;
let targetTension = 0.15;

/* ---------------- 开关 ---------------- */

let enabled = readEnabled();

function readEnabled(): boolean {
  try {
    // 缺省开启：这是用户主动要求的功能；关掉过一次就记住。
    const raw = typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_KEY) : null;
    return raw !== "off";
  } catch {
    return false;
  }
}

export function isAgentAudioEnabled(): boolean {
  return enabled;
}

export function setAgentAudioEnabled(on: boolean): void {
  enabled = on;
  try {
    localStorage.setItem(STORAGE_KEY, on ? "on" : "off");
  } catch {
    /* 存储不可用时只影响下次启动 */
  }
  if (!on) stopEngine();
}

/* ---------------- 音频基础设施 ---------------- */

function mtof(midi: number): number {
  return 440 * Math.pow(2, (midi - 69) / 12);
}

function ensureContext(): AudioContext | null {
  if (ctx) return ctx;
  if (typeof window === "undefined") return null;
  const Ctor =
    window.AudioContext ??
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;

  const audio = new Ctor();
  const out = audio.createGain();
  out.gain.value = 0.0001;

  const comp = audio.createDynamicsCompressor();
  comp.threshold.value = -20;
  comp.knee.value = 12;
  comp.ratio.value = 3;
  comp.attack.value = 0.004;
  comp.release.value = 0.22;

  const filter = audio.createBiquadFilter();
  filter.type = "lowpass";
  filter.frequency.value = 4200;
  filter.Q.value = 0.6;

  const bus = audio.createGain();
  bus.gain.value = 1;

  out.connect(filter);
  filter.connect(comp);
  comp.connect(audio.destination);
  bus.connect(out);

  // 轻混响：只做一点空间感，反馈控制在 0.34 以内。
  const delay = audio.createDelay(1);
  delay.delayTime.value = 0.23;
  const feedback = audio.createGain();
  feedback.gain.value = 0.32;
  const wetFilter = audio.createBiquadFilter();
  wetFilter.type = "lowpass";
  wetFilter.frequency.value = 2400;
  const wet = audio.createGain();
  wet.gain.value = 0.18;

  bus.connect(delay);
  delay.connect(wetFilter);
  wetFilter.connect(feedback);
  feedback.connect(delay);
  delay.connect(wet);
  wet.connect(out);

  ctx = audio;
  master = out;
  music = bus;
  tone = filter;
  return ctx;
}

function noise(audio: AudioContext): AudioBuffer {
  if (noiseBuf) return noiseBuf;
  const frames = Math.floor(audio.sampleRate * 1.2);
  const buffer = audio.createBuffer(1, frames, audio.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < frames; i += 1) data[i] = Math.random() * 2 - 1;
  noiseBuf = buffer;
  return buffer;
}

/* ---------------- 音色 ---------------- */

function playBass(midi: number, when: number, dur: number, vel: number): void {
  if (!ctx || !music || vel < 0.01) return;
  const freq = mtof(midi);
  const end = when + dur;

  const osc = ctx.createOscillator();
  osc.type = "sine";
  osc.frequency.value = freq;

  const overtone = ctx.createOscillator();
  overtone.type = "triangle";
  overtone.frequency.value = freq * 2;
  const overtoneGain = ctx.createGain();
  overtoneGain.gain.value = 0.16;

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.03);
  env.gain.setValueAtTime(vel * 0.82, when + dur * 0.6);
  env.gain.exponentialRampToValueAtTime(0.0001, end);

  osc.connect(env);
  overtone.connect(overtoneGain);
  overtoneGain.connect(env);
  env.connect(music);

  osc.start(when);
  overtone.start(when);
  osc.stop(end);
  overtone.stop(end);
}

function playPad(notes: number[], when: number, dur: number, vel: number): void {
  if (!ctx || !music || vel < 0.01) return;
  const end = when + dur;

  const filter = ctx.createBiquadFilter();
  filter.type = "lowpass";
  filter.frequency.setValueAtTime(700, when);
  filter.frequency.linearRampToValueAtTime(1500, when + dur * 0.6);

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.35);
  env.gain.setValueAtTime(vel * 0.85, when + dur * 0.75);
  env.gain.exponentialRampToValueAtTime(0.0001, end);

  filter.connect(env);
  env.connect(music);

  notes.forEach((midi) => {
    [-5, 5].forEach((cents) => {
      const osc = ctx!.createOscillator();
      osc.type = "sawtooth";
      osc.frequency.value = mtof(midi) * Math.pow(2, cents / 1200);
      osc.connect(filter);
      osc.start(when);
      osc.stop(end);
    });
  });
}

function playArp(midi: number, when: number, vel: number): void {
  if (!ctx || !music || vel < 0.008) return;
  const end = when + 0.5;

  const osc = ctx.createOscillator();
  osc.type = "triangle";
  osc.frequency.value = mtof(midi);

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.004);
  env.gain.exponentialRampToValueAtTime(vel * 0.25, when + 0.1);
  env.gain.exponentialRampToValueAtTime(0.0001, end);

  osc.connect(env);
  env.connect(music);
  osc.start(when);
  osc.stop(end);
}

function playMelody(midi: number, when: number, dur: number, vel: number): void {
  if (!ctx || !music || vel < 0.01) return;
  const freq = mtof(midi);
  const end = when + dur * 0.96;

  const osc = ctx.createOscillator();
  osc.type = "sawtooth";
  osc.frequency.value = freq;

  const vibrato = ctx.createOscillator();
  vibrato.type = "sine";
  vibrato.frequency.value = 5.2;
  const vibratoGain = ctx.createGain();
  vibratoGain.gain.value = freq * 0.004;
  vibrato.connect(vibratoGain);
  vibratoGain.connect(osc.frequency);

  const filter = ctx.createBiquadFilter();
  filter.type = "lowpass";
  filter.frequency.setValueAtTime(1800, when);
  filter.frequency.linearRampToValueAtTime(2600, when + 0.2);
  filter.frequency.exponentialRampToValueAtTime(1200, end);
  filter.Q.value = 1.2;

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.06);
  env.gain.setValueAtTime(vel * 0.8, when + dur * 0.6);
  env.gain.exponentialRampToValueAtTime(0.0001, end);

  osc.connect(filter);
  filter.connect(env);
  env.connect(music);

  osc.start(when);
  vibrato.start(when);
  osc.stop(end);
  vibrato.stop(end);
}

function playHigh(midi: number, when: number, vel: number): void {
  if (!ctx || !music || vel < 0.008) return;
  const freq = mtof(midi);
  const end = when + 1;
  [1, 2.01].forEach((ratio, index) => {
    const osc = ctx!.createOscillator();
    osc.type = "sine";
    osc.frequency.value = freq * ratio;
    const env = ctx!.createGain();
    env.gain.setValueAtTime(0.0001, when);
    env.gain.linearRampToValueAtTime(vel / (index + 2), when + 0.005);
    env.gain.exponentialRampToValueAtTime(0.0001, end);
    osc.connect(env);
    env.connect(music!);
    osc.start(when);
    osc.stop(end);
  });
}

function playKick(when: number, vel: number): void {
  if (!ctx || !music || vel < 0.01) return;
  const osc = ctx.createOscillator();
  osc.type = "sine";
  osc.frequency.setValueAtTime(105, when);
  osc.frequency.exponentialRampToValueAtTime(40, when + 0.13);

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.007);
  env.gain.exponentialRampToValueAtTime(0.0001, when + 0.36);

  osc.connect(env);
  env.connect(music);
  osc.start(when);
  osc.stop(when + 0.4);
}

function playHat(when: number, vel: number): void {
  if (!ctx || !music || vel < 0.004) return;
  const source = ctx.createBufferSource();
  source.buffer = noise(ctx);

  const filter = ctx.createBiquadFilter();
  filter.type = "highpass";
  filter.frequency.value = 6800;

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.002);
  env.gain.exponentialRampToValueAtTime(0.0001, when + 0.05);

  source.connect(filter);
  filter.connect(env);
  env.connect(music);
  source.start(when);
  source.stop(when + 0.07);
}

/* ---------------- 调度 ---------------- */

function scheduleBeat(index: number, when: number): void {
  const bar = Math.floor(index / 4) % HARMONY.length;
  const beat = index % 4;
  const chord = HARMONY[bar];

  if (beat === 0) {
    playBass(chord.root, when, BAR * 0.94, 0.3 * layers.bass);
    playPad(chord.notes, when, BAR * 0.97, 0.05 * layers.pad);
  }

  if (layers.arp > 0.02) {
    const pattern = [0, 2, 1, 2];
    playArp(chord.notes[pattern[beat]] + 12, when, 0.04 * layers.arp);
    playArp(chord.notes[pattern[(beat + 1) % 4]] + 12, when + BEAT / 2, 0.032 * layers.arp);
  }

  if (beat === 0 && layers.melody > 0.02) {
    playMelody(MELODY[bar][0], when, BEAT * 2, 0.1 * layers.melody);
  }
  if (beat === 2 && layers.melody > 0.02) {
    playMelody(MELODY[bar][1], when, BEAT * 2, 0.094 * layers.melody);
  }

  if (layers.high > 0.02 && beat % 2 === 0) {
    playHigh(chord.notes[2] + 24, when + BEAT * 0.5, 0.045 * layers.high);
  }

  if (beat === 0 || beat === 2) {
    playKick(when, 0.07 * (0.45 + layers.bass * 0.55));
  }
  if (layers.arp > 0.05) {
    playHat(when, 0.012 * layers.arp);
    playHat(when + BEAT / 2, 0.008 * layers.arp);
  }
}

function pump(): void {
  if (!ctx || !running) return;

  // 预留 0.2 秒调度窗口，避免主线程抖动导致音符迟到。
  const horizon = ctx.currentTime + 0.2;
  let guard = 0;
  while (nextBeatTime < horizon && guard < 64) {
    scheduleBeat(beatIndex, nextBeatTime);
    nextBeatTime += BEAT;
    beatIndex += 1;
    guard += 1;
  }

  LAYER_NAMES.forEach((name) => {
    layers[name] += (targets[name] - layers[name]) * 0.12;
  });
  tension += (targetTension - tension) * 0.03;
  if (tone) {
    tone.frequency.setTargetAtTime(4400 - tension * 2600, ctx.currentTime, 0.3);
  }

  if (Date.now() - lastSignalAt > IDLE_FADE_MS) {
    tailOff();
  }
}

function startEngine(conversationId: string): void {
  const audio = ensureContext();
  if (!audio) return;
  if (audio.state === "suspended") void audio.resume();

  activeConversationId = conversationId;
  lastSignalAt = Date.now();
  successStreak = 0;
  tension = 0.15;
  targetTension = 0.15;
  layers.bass = 0;
  layers.pad = 0;
  layers.arp = 0;
  layers.melody = 0;
  layers.high = 0;
  targets.bass = 1;
  targets.pad = 1;
  targets.arp = 0;
  targets.melody = 0;
  targets.high = 0;

  if (tailTimer !== null) {
    globalThis.clearTimeout(tailTimer);
    tailTimer = null;
  }

  running = true;
  nextBeatTime = audio.currentTime + 0.12;
  beatIndex = 0;

  if (master) {
    master.gain.cancelScheduledValues(audio.currentTime);
    master.gain.setValueAtTime(Math.max(master.gain.value, 0.0001), audio.currentTime);
    master.gain.linearRampToValueAtTime(0.7, audio.currentTime + 1.2);
  }

  if (pumpTimer === null) {
    pumpTimer = globalThis.setInterval(pump, 40);
  }
}

function tailOff(): void {
  if (!running) return;
  running = false;
  activeConversationId = null;
  targets.bass = 0;
  targets.pad = 0;
  targets.arp = 0;
  targets.melody = 0;
  targets.high = 0;

  if (ctx && master) {
    const now = ctx.currentTime;
    master.gain.cancelScheduledValues(now);
    master.gain.setValueAtTime(Math.max(master.gain.value, 0.0001), now);
    master.gain.exponentialRampToValueAtTime(0.0001, now + TAIL_MS / 1000);
  }

  if (tailTimer !== null) globalThis.clearTimeout(tailTimer);
  tailTimer = globalThis.setTimeout(() => {
    tailTimer = null;
    if (pumpTimer !== null) {
      globalThis.clearInterval(pumpTimer);
      pumpTimer = null;
    }
    beatIndex = 0;
    layers.bass = 0;
    layers.pad = 0;
    layers.arp = 0;
    layers.melody = 0;
    layers.high = 0;
  }, TAIL_MS + 200);
}

function stopEngine(): void {
  running = false;
  activeConversationId = null;
  if (tailTimer !== null) {
    globalThis.clearTimeout(tailTimer);
    tailTimer = null;
  }
  if (pumpTimer !== null) {
    globalThis.clearInterval(pumpTimer);
    pumpTimer = null;
  }
  if (ctx && master) {
    const now = ctx.currentTime;
    master.gain.cancelScheduledValues(now);
    master.gain.setValueAtTime(0.0001, now);
  }
}

function flashHigh(amount: number, seconds: number): void {
  const now = Date.now();
  if (now - lastHighAt < HIGH_MIN_GAP_MS) return;
  lastHighAt = now;
  targets.high = Math.max(targets.high, amount);
  globalThis.setTimeout(() => {
    if (running) targets.high = Math.min(targets.high, 0.15);
  }, seconds * 1000);
}

function duck(seconds: number): void {
  if (!ctx || !music) return;
  const now = ctx.currentTime;
  const gain = music.gain;
  gain.cancelScheduledValues(now);
  gain.setValueAtTime(Math.max(gain.value, 0.05), now);
  gain.linearRampToValueAtTime(0.32, now + 0.12);
  gain.setValueAtTime(0.32, now + seconds);
  gain.linearRampToValueAtTime(1, now + seconds + 0.5);
}

/* ---------------- 事件映射 ---------------- */

const TERMINAL = new Set(["done", "error", "cancelled"]);

function applySignal(signal: AgentAudioSignal): void {
  switch (signal.type) {
    case "run_start":
      targets.bass = 1;
      targets.pad = 1;
      break;

    case "thought":
      // 思考时收回织体，只留骨架，留出「在想」的空间感。
      targets.arp = 0.15;
      targets.high = 0;
      break;

    case "tool_start":
      targets.arp = 1;
      targets.pad = Math.max(targets.pad, 0.9);
      break;

    case "tool_end": {
      if (signal.ok === false) {
        tension = Math.min(1, tension + 0.5);
        targetTension = tension;
        successStreak = 0;
        targets.arp = 0.35;
        targets.pad = 0.7;
        targets.melody = 0;
        targets.high = 0;
      } else {
        tension = Math.max(0.15, tension - 0.12);
        targetTension = tension;
        targets.arp = 1;
        targets.pad = 0.9;
        successStreak += 1;
        // 连续成功才让主题旋律逐步进来，避免第一个工具就「到高潮」。
        if (successStreak >= 3) targets.melody = Math.min(1, targets.melody + 0.4);
      }
      flashHigh(0.5, 1.4);
      break;
    }

    case "commentary":
      duck(1.6);
      break;

    case "done":
      targets.bass = 1;
      targets.pad = 1;
      targets.arp = 1;
      targets.melody = 1;
      targets.high = 0.9;
      targetTension = 0.15;
      flashHigh(0.9, 2.4);
      break;

    default:
      break;
  }
}

/**
 * 运行事件入口。由 SSE 分发处调用，非当前会话的事件不会出声。
 *
 * 音效是增强层：任何异常都必须被吞掉，不能让 agent 事件分发中断。
 */
export function notifyAgentAudio(signal: AgentAudioSignal): void {
  try {
    handleSignal(signal);
  } catch {
    stopEngine();
  }
}

function handleSignal(signal: AgentAudioSignal): void {
  if (!enabled) return;

  const selected = useAgentStore.getState().selectedConversationId;

  if (TERMINAL.has(signal.type)) {
    if (activeConversationId === signal.conversationId) tailOff();
    return;
  }

  if (signal.conversationId !== selected) {
    // 用户已经切到别的会话：为旧会话发的声音必须停下来。
    if (activeConversationId === signal.conversationId) tailOff();
    return;
  }

  lastSignalAt = Date.now();

  if (!running) {
    startEngine(signal.conversationId);
  }

  applySignal(signal);
}

/** 会话切换时调用：切走的会话立刻收尾，切回来的会话若仍在跑则重新起奏。 */
export function focusAgentAudio(conversationId: string): void {
  if (!enabled) return;
  if (activeConversationId && activeConversationId !== conversationId) {
    tailOff();
  }
  if (!running) {
    const state = useAgentStore.getState();
    if (state.activeRunByConversation[conversationId]) {
      startEngine(conversationId);
    }
  }
}

/** 供设置页/调试读取当前声部状态。 */
export function getAgentAudioState(): {
  enabled: boolean;
  running: boolean;
  layers: Layers;
} {
  return { enabled, running, layers: { ...layers } };
}

// 在没有用户手势的异步流里，AudioContext 可能处于 suspended。
// 任何指针事件都顺手恢复一次，成本极低。
if (typeof window !== "undefined") {
  const resume = () => {
    if (ctx && ctx.state === "suspended") void ctx.resume();
  };
  window.addEventListener("pointerdown", resume, { passive: true });
  if (typeof document !== "undefined") {
    document.addEventListener("keydown", resume);
  }
}
