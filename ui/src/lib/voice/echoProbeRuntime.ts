/**
 * AEC 回环探针的真实设备实现：麦克风常开，同时用现有 TTS 播报。
 *
 * 刻意用 `new Audio()` 播放，和线上播报走同一条通路（controller.ts 的 play 也是
 * new Audio(blob)）。如果这里换成 AudioContext 播放，测出来的就不是生产环境的
 * 回声情况了。
 *
 * 采集侧不依赖 VoiceCapture：那个类在 finish() 之后会 releaseMicrophone() 把
 * stream 和 AudioContext 全关掉，是一次性对象，满足不了「边播边录」。
 */
import { requestIdentity, voiceConnection, voiceFetch } from "./client";
import { runEchoProbe, rms, type EchoProbePhase, type EchoProbeResult } from "./echoProbe";

/**
 * 要盖住「静默段 1.2s + 说话段 1.4s + 预热」，所以文本得够长。
 * 约 60 字中文，正常语速下 10 秒以上，留足余量。
 */
const PROBE_TEXT =
  "这是一段用来测试回声的语音，我会持续说比较长的一段时间。" +
  "前半段请你保持安静，后半段请随便说一句话，说什么都可以，我要确认你说的话能不能被听见。";
const SAMPLE_INTERVAL_MS = 50;
/** 起播到扬声器真正出声还有几十毫秒，跳过这段避免把静音算成播放期能量。 */
const WARMUP_MS = 250;

export async function probeEcho(
  signal: AbortSignal,
  onPhase?: (phase: EchoProbePhase) => void,
): Promise<EchoProbeResult> {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("当前窗口不支持麦克风采集");
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const context = new AudioContext();
  await context.resume();
  const analyser = context.createAnalyser();
  analyser.fftSize = 2048;
  const source = context.createMediaStreamSource(stream);
  // analyser 只挂在 source 上时，macOS 一旦开始播报，这个 context 会被挂起，
  // getFloatTimeDomainData 全返 0，自检于是把「采集停了」误报成「麦克风被压制」。
  // 接一个 0 增益 sink 到 destination 维持调度，又不会把麦克风放出来。
  const sink = context.createGain();
  sink.gain.value = 0;
  source.connect(analyser);
  analyser.connect(sink);
  sink.connect(context.destination);

  const measure = async (durationMs: number, inner: AbortSignal) => {
    const buffer = new Float32Array(analyser.fftSize);
    const warmupUntil = performance.now() + WARMUP_MS;
    while (performance.now() < warmupUntil && !inner.aborted) {
      await new Promise((resolve) => setTimeout(resolve, SAMPLE_INTERVAL_MS));
    }
    const deadline = performance.now() + durationMs;
    let sum = 0;
    let count = 0;
    while (performance.now() < deadline && !inner.aborted) {
      analyser.getFloatTimeDomainData(buffer);
      sum += rms(buffer);
      count += 1;
      await new Promise((resolve) => setTimeout(resolve, SAMPLE_INTERVAL_MS));
    }
    return count ? sum / count : 0;
  };

  const preparePlayback = async () => {
    const connection = await voiceConnection();
    const id = crypto.randomUUID();
    const response = await voiceFetch(connection, "/tts",
      { ...requestIdentity(connection, id), text: PROBE_TEXT, tone: "自然" }, signal);
    const url = URL.createObjectURL(await response.blob());
    const audio = new Audio(url);
    return async (inner: AbortSignal) => {
      try {
        await new Promise<void>((resolve) => {
          audio.onended = () => resolve();
          audio.onerror = () => resolve();
          inner.addEventListener("abort", () => { audio.pause(); resolve(); }, { once: true });
          void audio.play().catch(() => resolve());
        });
      } finally {
        audio.removeAttribute("src");
        URL.revokeObjectURL(url);
      }
    };
  };

  try {
    return await runEchoProbe({ measure, preparePlayback, onPhase }, signal);
  } finally {
    stream.getTracks().forEach((track) => track.stop());
    source.disconnect();
    void context.close().catch(() => undefined);
  }
}
