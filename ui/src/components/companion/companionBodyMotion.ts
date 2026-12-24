import type { VoiceScreenMode } from "./companionVoiceGlyph";

export interface BodyPose {
  x: number;
  y: number;
  pitch: number;
  yaw: number;
  roll: number;
  arm: number;
}

interface MotionState {
  voice: VoiceScreenMode;
  userSpeaking: boolean;
  idleSeconds: number;
  sleeping: boolean;
  restrained: boolean;
}

export const restingBodyPose = (): BodyPose => ({ x: 0, y: 0, pitch: 0, yaw: 0, roll: 0, arm: 0 });

// Short looks, a curious lean, and little buoyancy corrections. Each returns to
// neutral before a quiet interval, rather than continually orbiting the user.
const GESTURES = [
  { yaw: -0.18, pitch: 0.025, roll: 0.025, x: -0.065, y: 0.015 },
  { yaw: 0.18, pitch: -0.02, roll: -0.025, x: 0.065, y: 0.015 },
  { yaw: -0.055, pitch: -0.045, roll: 0.065, x: -0.04, y: 0.035 },
  { yaw: 0.055, pitch: -0.045, roll: -0.065, x: 0.04, y: 0.035 },
  { yaw: 0.025, pitch: -0.055, roll: 0.015, x: 0.025, y: 0.065 },
] as const;

/** One player per robot, advanced only by visible frames on a monotonic clock.
 * Reuse the pose object; no timers, frame-time React state, or per-frame random.
 */
export function createBodyMotionPlayer(random: () => number = Math.random) {
  const pose = restingBodyPose();
  const phase = random() * Math.PI * 2;
  let time = 0;
  let previousAt: number | null = null;
  let nextAt = 2 + random() * 4;
  let startedAt = -1;
  let duration = 4;
  let gesture = -1;

  return (now: number, state: MotionState): BodyPose => {
    // A hidden window or reset R3F clock must not fast-forward old gestures.
    if (previousAt !== null) time += Math.min(0.1, Math.max(0, now - previousAt));
    previousAt = now;
    pose.x = pose.y = pose.pitch = pose.yaw = pose.roll = pose.arm = 0;
    if (state.restrained) {
      startedAt = -1;
      nextAt = time + 3;
      return pose;
    }
    const speaking = state.voice === "speaking";
    const thinking = state.voice === "thinking";
    const listening = state.voice === "listening" && state.userSpeaking;
    const interacting = speaking || thinking || listening;
    const sleeping = !interacting && state.sleeping;
    const drowsy = !interacting && state.idleSeconds >= 90;
    const t = time + phase;
    if (sleeping || drowsy || interacting) {
      startedAt = -1;
      nextAt = time + 3;
    } else if (startedAt < 0 && time >= nextAt) {
      // Select a different gesture without drawing random numbers every frame.
      const pick = Math.floor(random() * (GESTURES.length - 1));
      gesture = gesture < 0 ? pick : (gesture + 1 + pick) % GESTURES.length;
      startedAt = time;
      duration = 3.2 + random() * 1.6;
    }
    if (sleeping) {
      pose.y = Math.sin(t * 0.9) * 0.006;
      return pose;
    }
    const energy = drowsy ? 0.22 : 1;
    pose.x = (Math.sin(t * 0.43) * 0.04 + Math.sin(t * 0.79) * 0.02) * energy;
    pose.y = (Math.sin(t * 1.4) * 0.03 + Math.sin(t * 0.73) * 0.014) * energy;
    pose.yaw = (Math.sin(t * 0.51) * 0.035 + Math.sin(t * 0.29) * 0.025) * energy;
    pose.pitch = Math.sin(t * 0.82) * 0.018 * energy;
    pose.roll = (Math.sin(t * 0.65) * 0.022 + Math.sin(t * 0.37) * 0.012) * energy;
    pose.arm = Math.sin(t * 1.1) * 0.035 * energy;
    if (startedAt >= 0) {
      const progress = Math.min(1, (time - startedAt) / duration);
      const weight = Math.sin(progress * Math.PI) ** 2;
      const action = GESTURES[gesture];
      pose.x += action.x * weight;
      pose.y += action.y * weight;
      pose.yaw += action.yaw * weight;
      pose.pitch += action.pitch * weight;
      pose.roll += action.roll * weight;
      pose.arm += weight * 0.075;
      if (progress >= 1) {
        startedAt = -1;
        nextAt = time + 4 + random() * 5;
      }
    }
    if (speaking) {
      pose.pitch += Math.sin(t * 3.7) * 0.026 + Math.sin(t * 2.1) * 0.014;
      pose.arm += Math.sin(t * 2.3) * 0.045;
    } else if (thinking) {
      pose.roll += 0.035;
      pose.yaw += Math.sin(t * 0.8) * 0.045;
    } else if (listening) {
      pose.pitch -= 0.04;
      pose.pitch += Math.sin(t * 1.9) * 0.012;
    }
    return pose;
  };
}
