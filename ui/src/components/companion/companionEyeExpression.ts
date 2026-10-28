import type { RobotEmotion, RobotMood } from "./companionStatusText";

/** 展示眼神和真实运行状态分开，普通眨眼由绘制层叠加。 */
export type EyeExpression = RobotEmotion
  | "wink" | "curious" | "focused" | "drowsy" | "sparkle"
  | "dizzy" | "unimpressed" | "glare" | "pleading" | "puzzled" | "furious";

export function selectEyeExpression({ mood, elapsed, idleSeconds, hovered, reducedMotion }: {
  mood: RobotMood;
  elapsed: number;
  idleSeconds: number;
  hovered: boolean;
  reducedMotion: boolean;
}): EyeExpression {
  const quiet = !mood.attention && ["idle", "sleep", "happy"].includes(mood.emotion);
  if (!quiet) {
    return mood.emotion === "burning" && !reducedMotion && elapsed % 8 < 3
      ? "focused" : mood.emotion;
  }
  if (hovered) return !reducedMotion && elapsed % 6 < 0.8 ? "wink" : "happy";
  if (idleSeconds >= 180) return "sleep";
  if (idleSeconds >= 90) return "drowsy";

  // 旧sleep映射也先保持清醒；睡眠只由无交互时长决定。
  const awake = mood.emotion === "happy" ? "happy" : "idle";
  if (reducedMotion) return awake;
  const phase = elapsed % 60;
  if (phase >= 54 && phase < 56) return "furious";
  if (phase >= 48 && phase < 50) return "puzzled";
  if (phase >= 42 && phase < 44) return "pleading";
  if (phase >= 36 && phase < 38) return "glare";
  if (phase >= 30 && phase < 32) return "unimpressed";
  if (phase >= 24 && phase < 26) return "dizzy";
  if (phase > 20 && phase < 21.5) return "sparkle";
  if (phase > 16 && phase < 18) return "happy";
  if (phase > 12 && phase < 12.8) return "wink";
  if (phase > 6 && phase < 8.5) return "curious";
  return awake;
}
