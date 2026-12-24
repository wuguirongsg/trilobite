import { describe, expect, it, vi } from "vitest";
import { createBodyMotionPlayer, restingBodyPose } from "./companionBodyMotion";

const idle = { voice: "idle" as const, userSpeaking: false, idleSeconds: 0, sleeping: false, restrained: false };

describe("body life motion", () => {
  it("varies translation, turns and limbs within the compact widget's bounds", () => {
    const random = vi.fn(() => 0.4);
    const sample = createBodyMotionPlayer(random);
    const poses = Array.from({ length: 2400 }, (_, frame) => ({ ...sample(frame / 60, idle) }));
    for (const pose of poses) {
      expect(Math.abs(pose.x)).toBeLessThanOrEqual(0.13);
      expect(Math.abs(pose.y)).toBeLessThanOrEqual(0.11);
      expect(Math.abs(pose.yaw)).toBeLessThanOrEqual(0.25);
      expect(Math.abs(pose.pitch)).toBeLessThanOrEqual(0.08);
      expect(Math.abs(pose.roll)).toBeLessThanOrEqual(0.10);
    }
    expect(Math.max(...poses.map(p => p.yaw)) - Math.min(...poses.map(p => p.yaw))).toBeGreaterThan(0.15);
    expect(Math.max(...poses.map(p => p.x)) - Math.min(...poses.map(p => p.x))).toBeGreaterThan(0.08);
    expect(Math.max(...poses.map(p => p.arm))).toBeGreaterThan(0.06);
    expect(random.mock.calls.length).toBeLessThan(25); // no random jitter per frame
  });

  it("keeps the head, reduced motion, pressing, menus and video steady", () => {
    const sample = createBodyMotionPlayer(() => 0.4);
    for (let time = 0; time < 10; time += 0.05) {
      expect(sample(time, { ...idle, restrained: true })).toEqual(restingBodyPose());
    }
  });

  it("rests without drifting or turning, but wakes for real voice interaction", () => {
    const sample = createBodyMotionPlayer(() => 0.4);
    sample(0, idle);
    const sleeping = { ...sample(0.05, { ...idle, sleeping: true, idleSeconds: 180 }) };
    expect(sleeping.x).toBe(0);
    expect(sleeping.yaw).toBe(0);
    expect(sleeping.arm).toBe(0);
    expect(Math.abs(sleeping.y)).toBeLessThanOrEqual(0.006);
    const speaking = sample(0.1, { ...idle, voice: "speaking", sleeping: true, idleSeconds: 999 });
    expect(speaking.arm).not.toBe(0);
    expect(speaking.yaw).not.toBe(0);
  });

  it("uses real listening, thinking and speaking states for different gestures", () => {
    const pose = (voice: "idle" | "listening" | "speaking" | "thinking", userSpeaking = false) =>
      ({ ...createBodyMotionPlayer(() => 0.4)(0, { ...idle, voice, userSpeaking }) });
    expect(pose("listening")).toEqual(pose("idle"));
    expect(pose("listening", true).pitch).toBeLessThan(pose("idle").pitch);
    expect(pose("thinking").roll).toBeGreaterThan(pose("idle").roll);
    expect(pose("speaking").arm).not.toBe(pose("idle").arm);
  });

  it("resumes from hidden frames or a reset clock without replaying missed gestures", () => {
    const resumed = createBodyMotionPlayer(() => 0.4);
    const uninterrupted = createBodyMotionPlayer(() => 0.4);
    for (let frame = 0; frame < 300; frame++) {
      resumed(frame / 60, idle);
      uninterrupted(frame / 60, idle);
    }
    expect(resumed(7200, idle)).toEqual(uninterrupted(5.1, idle));
    const beforeReset = { ...resumed(7200.01, idle) };
    expect(resumed(0, idle)).toEqual(beforeReset);
  });

  it("is independent of rendering at 30 or 60 fps", () => {
    const at30 = createBodyMotionPlayer(() => 0.4);
    const at60 = createBodyMotionPlayer(() => 0.4);
    for (let frame = 0; frame <= 60; frame++) at60(frame / 60, idle);
    let pose = restingBodyPose();
    for (let frame = 0; frame <= 30; frame++) pose = at30(frame / 30, idle);
    const expected = at60(1, idle);
    for (const key of Object.keys(pose) as (keyof typeof pose)[]) expect(pose[key]).toBeCloseTo(expected[key], 8);
  });
});
