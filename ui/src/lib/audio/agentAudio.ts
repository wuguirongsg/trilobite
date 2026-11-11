/**
 * Agent 运行时音效引擎（REQ-AUDIO-1 / REQ-211）。
 *
 * 两段结构：
 * - 运行期间：情绪层。Dm-Bb-F-C 小调循环、76 BPM。三个状态量
 *   （tension / activity / brightness）由事件加减，音乐随之改变配器密度、
 *   音区与低频脉冲。音符与和声固定，事件不作曲。
 * - agent 完成（done）：切换为 D 大调卡农主题 4 小节（D-A-Bm-F#m），100 BPM，
 *   约 9.6 秒，随后淡出。情绪层是 Dm 小调、卡农是 D 大调，同主音由暗转明，
 *   收尾本身就是「解决」，不需要额外终止式。
 *
 * 约束：
 * - 只有当前选中的会话发声；切走即收尾，不残留持续音。
 * - 音效是增强层，任何异常都必须被吞掉，不能中断 agent 事件分发。
 */
import { useAgentStore } from "../../stores/agentStore";

const STORAGE_KEY = "tlb:agent-audio";

/* ---------------- 情绪层（运行期间） ---------------- */

const MOOD_BPM = 76;
const MOOD_BEAT = 60 / MOOD_BPM;
/** 半步调度：八分音符网格。 */
const MOOD_STEP = MOOD_BEAT / 2;

/** Dm - Bb - F - C，每两小节换一次。 */
const MOOD_CHORDS: Array<{ name: string; notes: [number, number, number] }> = [
  { name: "Dm", notes: [50, 53, 57] },
  { name: "Bb", notes: [46, 50, 53] },
  { name: "F", notes: [53, 57, 60] },
  { name: "C", notes: [48, 52, 55] },
];

const ARP_PATTERN = [0, 1, 2, 1, 0, 2, 1, 2];

/* ---------------- 卡农收尾（done 之后） ---------------- */

const CANON_BPM = 100;
const CANON_BEAT = 60 / CANON_BPM;
const CANON_BASS = [50, 45, 47, 42];
const CANON_CHORDS: Array<[number, number, number]> = [
  [62, 66, 69], // D   : D4 F#4 A4
  [57, 61, 64], // A   : A3 C#4 E4
  [59, 62, 66], // Bm  : B3 D4 F#4
  [54, 57, 61], // F#m : F#3 A3 C#4
];
/** 主题前四小节：F#5 E5 | D5 C#5 | B4 A4 | B4 C#5 */
const CANON_MELODY: Array<[number, number]> = [
  [78, 76],
  [74, 73],
  [71, 69],
  [71, 73],
];
const CANON_LEAD_IN = 0.3;
const CANON_SECONDS = CANON_MELODY.length * CANON_BEAT * 4; // 9.6s
const CANON_BARS = CANON_MELODY.length;

/** 无新事件多久后收尾（长思考可能几十秒没有事件，不能太短）。 */
const IDLE_FADE_MS = 90_000;
/** 切换 / 错误时的收尾时长。 */
const TAIL_MS = 2600;
/** 卡农播完后让混响衰减、再关总线的时长。 */
const CANON_DECAY_MS = 1200;

type Phase = "idle" | "run" | "canon";

export interface AgentAudioSignal {
  /**
   * SSE 事件类型：run_start / thought / tool_start / tool_end / commentary / done / error / cancelled。
   *
   * 另有本地合成的 `stopped`：手动停止与流异常不会产生终止事件，
   * 由 run 收口处（finalizeRun）补发，避免音乐一直响。
   */
  type: string;
  conversationId: string;
  /** tool_end 的成功标志；缺省视为成功。 */
  ok?: boolean;
  /** 工具名，保留给后续细分，目前不参与判断。 */
  toolName?: string;
}

/** 三个状态量：失败推高紧张，成功推高明亮，事件密集推高活跃。 */
interface MoodState {
  tension: number;
  activity: number;
  brightness: number;
}

const mood: MoodState = { tension: 0.2, activity: 0.2, brightness: 0.3 };

function clamp01(value: number): number {
  return Math.max(0, Math.min(1, value));
}

/* ---------------- 引擎状态 ---------------- */

let ctx: AudioContext | null = null;
let master: GainNode | null = null;
let music: GainNode | null = null;
let canonBus: GainNode | null = null;
let tone: BiquadFilterNode | null = null;
let noiseBuf: AudioBuffer | null = null;

let pumpTimer: number | null = null;
let tailTimer: number | null = null;
let canonTimer: number | null = null;

let phase: Phase = "idle";
let running = false;
let nextStepTime = 0;
let stepIndex = 0;

let activeConversationId: string | null = null;
let lastSignalAt = 0;
let successStreak = 0;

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

  /* 情绪层总线：ducking 作用在这里 */
  const bus = audio.createGain();
  bus.gain.value = 1;

  /* 卡农总线：独立，done 之后淡入 */
  const canon = audio.createGain();
  canon.gain.value = 0.0001;

  bus.connect(out);
  canon.connect(out);
  out.connect(filter);
  filter.connect(comp);
  comp.connect(audio.destination);

  // 轻混响：两条总线共用空间感，反馈控制在 0.34 以内。
  const delay = audio.createDelay(1);
  delay.delayTime.value = 0.21;
  const feedback = audio.createGain();
  feedback.gain.value = 0.32;
  const wetFilter = audio.createBiquadFilter();
  wetFilter.type = "lowpass";
  wetFilter.frequency.value = 2600;
  const wet = audio.createGain();
  wet.gain.value = 0.2;

  bus.connect(delay);
  canon.connect(delay);
  delay.connect(wetFilter);
  wetFilter.connect(feedback);
  feedback.connect(delay);
  delay.connect(wet);
  wet.connect(out);

  ctx = audio;
  master = out;
  music = bus;
  canonBus = canon;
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

/* ---------------- 情绪层音色 ---------------- */

/** 和弦铺底：三音，带轻微失谐。 */
function playPad(notes: number[], when: number, dur: number, vel: number): void {
  if (!ctx || !music || vel < 0.005) return;
  const end = when + dur;

  const filter = ctx.createBiquadFilter();
  filter.type = "lowpass";
  filter.frequency.setValueAtTime(560, when);
  filter.frequency.linearRampToValueAtTime(1280, when + dur * 0.5);

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.5);
  env.gain.setValueAtTime(vel * 0.85, when + dur * 0.75);
  env.gain.exponentialRampToValueAtTime(0.0001, end);

  filter.connect(env);
  env.connect(music);

  notes.forEach((midi) => {
    [-6, 6].forEach((cents) => {
      const osc = ctx!.createOscillator();
      osc.type = "sawtooth";
      osc.frequency.value = mtof(midi) * Math.pow(2, cents / 1200);
      osc.connect(filter);
      osc.start(when);
      osc.stop(end);
    });
  });
}

/** 琶音：三角波拨弦，短促。 */
function playPluck(midi: number, when: number, vel: number): void {
  if (!ctx || !music || vel < 0.004) return;
  const freq = mtof(midi);
  const end = when + 0.7;

  const osc = ctx.createOscillator();
  osc.type = "triangle";
  osc.frequency.value = freq;

  const second = ctx.createOscillator();
  second.type = "sine";
  second.frequency.value = freq * 2.005;
  const secondGain = ctx.createGain();
  secondGain.gain.value = 0.22;

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.005);
  env.gain.exponentialRampToValueAtTime(vel * 0.3, when + 0.13);
  env.gain.exponentialRampToValueAtTime(0.0001, end);

  osc.connect(env);
  second.connect(secondGain);
  secondGain.connect(env);
  env.connect(music);

  osc.start(when);
  second.start(when);
  osc.stop(end);
  second.stop(end);
}

/** 事件铃：四个泛音，衰减长一些。 */
function playBell(midi: number, when: number, vel: number): void {
  if (!ctx || !music || vel < 0.004) return;
  const freq = mtof(midi);
  const end = when + 1.4;

  [1, 2.01, 3.02, 4.07].forEach((ratio, index) => {
    const osc = ctx!.createOscillator();
    osc.type = "sine";
    osc.frequency.value = freq * ratio;

    const env = ctx!.createGain();
    env.gain.setValueAtTime(0.0001, when);
    env.gain.linearRampToValueAtTime(vel / (index + 1.6), when + 0.006);
    env.gain.exponentialRampToValueAtTime(0.0001, end - index * 0.2);

    osc.connect(env);
    env.connect(music!);
    osc.start(when);
    osc.stop(end);
  });
}

function playKick(when: number, vel: number): void {
  if (!ctx || !music || vel < 0.006) return;
  const osc = ctx.createOscillator();
  osc.type = "sine";
  osc.frequency.setValueAtTime(110, when);
  osc.frequency.exponentialRampToValueAtTime(38, when + 0.14);

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.008);
  env.gain.exponentialRampToValueAtTime(0.0001, when + 0.42);

  osc.connect(env);
  env.connect(music);
  osc.start(when);
  osc.stop(when + 0.45);
}

function playHat(when: number, vel: number): void {
  if (!ctx || !music || vel < 0.003) return;
  const source = ctx.createBufferSource();
  source.buffer = noise(ctx);

  const filter = ctx.createBiquadFilter();
  filter.type = "highpass";
  filter.frequency.value = 7000;

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(vel, when + 0.002);
  env.gain.exponentialRampToValueAtTime(0.0001, when + 0.055);

  source.connect(filter);
  filter.connect(env);
  env.connect(music);
  source.start(when);
  source.stop(when + 0.08);
}

/** 低频轰鸣：失败时压一下。 */
function playRumble(when: number, dur: number): void {
  if (!ctx || !music) return;
  const osc = ctx.createOscillator();
  osc.type = "sine";
  osc.frequency.setValueAtTime(58, when);
  osc.frequency.linearRampToValueAtTime(44, when + dur);

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.linearRampToValueAtTime(0.09, when + 0.1);
  env.gain.exponentialRampToValueAtTime(0.0001, when + dur);

  osc.connect(env);
  env.connect(music);
  osc.start(when);
  osc.stop(when + dur + 0.1);
}

/* ---------------- 卡农音色 ---------------- */

/**
 * 合成钢琴：FM 调制指数 0.45 秒内从 3.0 收到 0.10（琴槌敲击感），
 * 高音区加第二根弦 2.5 cents 失谐，产生真实钢琴的缓慢拍频。
 */
function playPiano(
  midi: number,
  when: number,
  dur: number,
  vel: number,
  doubleString: boolean,
): void {
  if (!ctx || !canonBus || vel < 0.004) return;
  const freq = mtof(midi);

  const carrier = ctx.createOscillator();
  carrier.type = "sine";
  carrier.frequency.value = freq;

  const modulator = ctx.createOscillator();
  modulator.type = "sine";
  modulator.frequency.value = freq * 2;

  const modDepth = ctx.createGain();
  modDepth.gain.setValueAtTime(freq * 3.0, when);
  modDepth.gain.exponentialRampToValueAtTime(freq * 0.1, when + 0.45);
  modulator.connect(modDepth);
  modDepth.connect(carrier.frequency);

  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, when);
  env.gain.exponentialRampToValueAtTime(Math.max(0.0002, vel), when + 0.005);
  env.gain.exponentialRampToValueAtTime(0.0001, when + dur);

  carrier.connect(env);
  env.connect(canonBus);
  carrier.start(when);
  modulator.start(when);
  carrier.stop(when + dur + 0.2);
  modulator.stop(when + dur + 0.2);

  if (doubleString) {
    const second = ctx.createOscillator();
    second.type = "sine";
    second.frequency.value = freq;
    second.detune.value = 2.5;

    const secondEnv = ctx.createGain();
    secondEnv.gain.setValueAtTime(0.0001, when);
    secondEnv.gain.exponentialRampToValueAtTime(Math.max(0.0002, vel * 0.4), when + 0.005);
    secondEnv.gain.exponentialRampToValueAtTime(0.0001, when + dur);

    second.connect(secondEnv);
    secondEnv.connect(canonBus);
    second.start(when);
    second.stop(when + dur + 0.2);
  }
}

/* ---------------- 情绪层调度 ---------------- */

function scheduleStep(index: number, when: number): void {
  const bar = Math.floor(index / 8);
  const pos = index % 8;
  const chord = MOOD_CHORDS[Math.floor(bar / 2) % MOOD_CHORDS.length];

  // 和弦铺底：每两小节换一次
  if (pos === 0 && bar % 2 === 0) {
    const dur = 2 * 4 * MOOD_BEAT;
    playPad(chord.notes, when, dur, 0.038);
    playPad([chord.notes[0] - 12], when, dur, 0.05);
  }

  // 琶音：密度跟活跃度
  if (pos % 2 === 0 || mood.activity > 0.52) {
    const idx = ARP_PATTERN[pos % ARP_PATTERN.length];
    const octave = mood.brightness > 0.62 ? 12 : 0;
    playPluck(chord.notes[idx] + 12 + octave, when, 0.028 + 0.042 * mood.activity);
  }

  // 高帽：活跃度上来之后才有
  if (mood.activity > 0.42 && pos % 2 === 1) {
    playHat(when, 0.012 + 0.018 * mood.activity);
  }

  // 低频脉冲：紧张时
  if (mood.tension > 0.48 && pos === 0 && bar % 2 === 1) {
    playKick(when, 0.055 * mood.tension);
  }
}

function pump(): void {
  if (!ctx || phase !== "run") return;

  const horizon = ctx.currentTime + 0.2;
  let guard = 0;
  while (nextStepTime < horizon && guard < 64) {
    scheduleStep(stepIndex, nextStepTime);
    nextStepTime += MOOD_STEP;
    stepIndex += 1;
    guard += 1;
  }

  // 状态量缓慢回落，避免一直停在高位
  mood.tension = clamp01(mood.tension * 0.985 + 0.004);
  mood.activity = clamp01(mood.activity * 0.982 + 0.004);
  mood.brightness = clamp01(mood.brightness * 0.99 + 0.003);

  if (tone) {
    tone.frequency.setTargetAtTime(4400 - mood.tension * 2400, ctx.currentTime, 0.3);
  }

  if (Date.now() - lastSignalAt > IDLE_FADE_MS) {
    tailOff();
  }
}

function startEngine(conversationId: string): void {
  const audio = ensureContext();
  if (!audio) return;
  if (audio.state === "suspended") void audio.resume();

  clearTimers();

  activeConversationId = conversationId;
  lastSignalAt = Date.now();
  successStreak = 0;
  mood.tension = 0.2;
  mood.activity = 0.2;
  mood.brightness = 0.3;

  phase = "run";
  running = true;
  nextStepTime = audio.currentTime + 0.12;
  stepIndex = 0;

  if (music) {
    music.gain.cancelScheduledValues(audio.currentTime);
    music.gain.setValueAtTime(1, audio.currentTime);
  }
  if (canonBus) {
    canonBus.gain.cancelScheduledValues(audio.currentTime);
    canonBus.gain.setValueAtTime(0.0001, audio.currentTime);
  }

  if (master) {
    master.gain.cancelScheduledValues(audio.currentTime);
    master.gain.setValueAtTime(Math.max(master.gain.value, 0.0001), audio.currentTime);
    master.gain.linearRampToValueAtTime(0.7, audio.currentTime + 1.2);
  }

  if (pumpTimer === null) {
    pumpTimer = globalThis.setInterval(pump, 40);
  }
}

/* ---------------- 收尾 ---------------- */

function clearTimers(): void {
  if (tailTimer !== null) {
    globalThis.clearTimeout(tailTimer);
    tailTimer = null;
  }
  if (canonTimer !== null) {
    globalThis.clearTimeout(canonTimer);
    canonTimer = null;
  }
  if (pumpTimer !== null) {
    globalThis.clearInterval(pumpTimer);
    pumpTimer = null;
  }
}

/** 直接收尾：切换会话、出错、取消。 */
function tailOff(): void {
  clearTimers();
  const wasActive = running || phase !== "idle";
  running = false;
  activeConversationId = null;

  if (phase === "run") phase = "idle";

  if (!wasActive || !ctx || !master) return;

  const now = ctx.currentTime;
  master.gain.cancelScheduledValues(now);
  master.gain.setValueAtTime(Math.max(master.gain.value, 0.0001), now);
  master.gain.exponentialRampToValueAtTime(0.0001, now + TAIL_MS / 1000);

  tailTimer = globalThis.setTimeout(() => {
    tailTimer = null;
    phase = "idle";
    stepIndex = 0;
  }, TAIL_MS + 200);
}

/** 完成：情绪层淡出，D 大调卡农主题 4 小节淡入。 */
function playCanon(): void {
  const audio = ctx;
  if (!audio || phase === "canon") return;

  if (pumpTimer !== null) {
    globalThis.clearInterval(pumpTimer);
    pumpTimer = null;
  }
  if (tailTimer !== null) {
    globalThis.clearTimeout(tailTimer);
    tailTimer = null;
  }

  phase = "canon";
  running = true;

  const now = audio.currentTime;

  // 情绪层 1.1 秒淡出；卡农 0.7 秒淡入，中间留 0.4 秒重叠。
  if (music) {
    const gain = music.gain;
    gain.cancelScheduledValues(now);
    gain.setValueAtTime(Math.max(gain.value, 0.0001), now);
    gain.linearRampToValueAtTime(0.0001, now + 1.1);
  }
  if (canonBus) {
    const gain = canonBus.gain;
    gain.cancelScheduledValues(now);
    gain.setValueAtTime(0.0001, now);
    gain.linearRampToValueAtTime(1, now + 0.7);
  }

  const t0 = now + CANON_LEAD_IN;
  const barDur = CANON_BEAT * 4;

  for (let i = 0; i < CANON_BARS; i += 1) {
    const t = t0 + i * barDur;

    // 低音：持续音，不反复弹
    playPiano(CANON_BASS[i], t, CANON_BEAT * 3.2, 0.22, false);

    // 和弦：2.2 拍，避免和下一小节糊在一起
    CANON_CHORDS[i].forEach((midi) => playPiano(midi, t, CANON_BEAT * 2.2, 0.1, false));

    // 旋律：二分音符
    const notes = CANON_MELODY[i];
    const step = barDur / notes.length;
    notes.forEach((midi, j) => {
      playPiano(midi, t + j * step, step * 1.3, 0.27, true);
    });
  }

  const endAt = t0 + CANON_SECONDS;
  const fadeInMs = (endAt - now) * 1000 + 200;

  canonTimer = globalThis.setTimeout(() => {
    canonTimer = null;
    running = false;
    activeConversationId = null;
    if (ctx && master) {
      const t = ctx.currentTime;
      master.gain.cancelScheduledValues(t);
      master.gain.setValueAtTime(Math.max(master.gain.value, 0.0001), t);
      master.gain.exponentialRampToValueAtTime(0.0001, t + CANON_DECAY_MS / 1000);
    }
    tailTimer = globalThis.setTimeout(() => {
      tailTimer = null;
      phase = "idle";
      stepIndex = 0;
    }, CANON_DECAY_MS + 200);
  }, fadeInMs);
}

function stopEngine(): void {
  clearTimers();
  running = false;
  phase = "idle";
  activeConversationId = null;
  if (ctx && master) {
    const now = ctx.currentTime;
    master.gain.cancelScheduledValues(now);
    master.gain.setValueAtTime(0.0001, now);
  }
}

function duck(seconds: number): void {
  if (phase !== "run" || !ctx || !music) return;
  const now = ctx.currentTime;
  const gain = music.gain;
  gain.cancelScheduledValues(now);
  gain.setValueAtTime(Math.max(gain.value, 0.05), now);
  gain.linearRampToValueAtTime(0.3, now + 0.12);
  gain.setValueAtTime(0.3, now + seconds);
  gain.linearRampToValueAtTime(1, now + seconds + 0.5);
}

/* ---------------- 事件映射 ---------------- */

const TERMINAL = new Set(["done", "error", "cancelled"]);

function applySignal(signal: AgentAudioSignal): void {
  if (!ctx) return;
  const now = ctx.currentTime + 0.02;

  switch (signal.type) {
    case "run_start":
      playPad([38], now, 3.2, 0.05);
      playBell(62, now + 0.12, 0.05);
      break;

    case "thought":
      mood.activity = clamp01(mood.activity + 0.06);
      mood.tension = clamp01(mood.tension + 0.02);
      break;

    case "tool_start":
      mood.activity = clamp01(mood.activity + 0.2);
      // 用工具名散列挑一个音，让每次调用略有不同（不是模型作曲，参数固定）。
      playPluck(60 + (hashName(signal.toolName ?? "tool") % 12), now, 0.09);
      break;

    case "tool_end":
      if (signal.ok === false) {
        mood.tension = clamp01(mood.tension + 0.38);
        mood.brightness = clamp01(mood.brightness * 0.55);
        successStreak = 0;
        playBell(58, now, 0.1);
        playBell(57, now + 0.15, 0.09);
        playRumble(now, 1.5);
      } else {
        mood.brightness = clamp01(mood.brightness + 0.13);
        mood.tension = clamp01(mood.tension * 0.88);
        successStreak += 1;
        playBell(72, now, 0.05);
        playBell(76, now + 0.085, 0.04);
      }
      break;

    case "commentary":
      duck(1.5);
      mood.brightness = clamp01(mood.brightness + 0.05);
      break;

    default:
      break;
  }
}

function hashName(name: string): number {
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) hash = (hash * 31 + name.charCodeAt(i)) | 0;
  return Math.abs(hash);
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

  // 本地收口信号：手动停止、流异常、请求失败都不会产生终止事件。
  // 已在卡农收尾时忽略，避免打断正常的完成音效。
  if (signal.type === "stopped") {
    if (activeConversationId !== signal.conversationId) return;
    if (phase === "canon") return;
    tailOff();
    return;
  }

  if (TERMINAL.has(signal.type)) {
    if (activeConversationId !== signal.conversationId) return;
    if (signal.type === "done") {
      // 完成：进入卡农收尾（约 9.6 秒），而不是立刻静音。
      playCanon();
    } else {
      tailOff();
    }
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

/** 供设置页/调试读取当前状态。 */
export function getAgentAudioState(): {
  enabled: boolean;
  phase: Phase;
  running: boolean;
  mood: MoodState;
} {
  return { enabled, phase, running, mood: { ...mood } };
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
