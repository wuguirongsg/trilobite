import { describe, expect, it } from "vitest";
import { COMPANION_CLIPS, pickRandomClip } from "./companionClips";

describe("companion clips", () => {
  it("bundles the three project clips with unique ids and resolvable sources", () => {
    expect(COMPANION_CLIPS).toHaveLength(3);
    expect(new Set(COMPANION_CLIPS.map((clip) => clip.id)).size).toBe(3);
    for (const clip of COMPANION_CLIPS) {
      expect(clip.title.length).toBeGreaterThan(0);
      expect(clip.src.length).toBeGreaterThan(0);
    }
  });

  it("returns null for an empty list so callers keep the current view", () => {
    expect(pickRandomClip([], undefined, () => 0.5)).toBeNull();
  });

  it("returns the only clip regardless of the roll", () => {
    const single = COMPANION_CLIPS.slice(0, 1);
    expect(pickRandomClip(single, single[0].id, () => 0.99)?.id).toBe(single[0].id);
  });

  it("never repeats the excluded clip across the whole roll range", () => {
    const excluded = COMPANION_CLIPS[0].id;
    for (const roll of [0, 0.25, 0.5, 0.75, 0.999, 1]) {
      expect(pickRandomClip(COMPANION_CLIPS, excluded, () => roll)?.id).not.toBe(excluded);
    }
  });

  it("maps the roll onto the candidate list instead of the full list", () => {
    const excluded = COMPANION_CLIPS[0].id;
    // 剔除第一条后剩下的顺序稳定，所以固定 roll 就能断言具体结果。
    expect(pickRandomClip(COMPANION_CLIPS, excluded, () => 0)?.id).toBe(COMPANION_CLIPS[1].id);
    expect(pickRandomClip(COMPANION_CLIPS, excluded, () => 0.99)?.id).toBe(COMPANION_CLIPS[2].id);
  });

  it("treats an unknown excluded id as no exclusion", () => {
    expect(pickRandomClip(COMPANION_CLIPS, "missing", () => 0)?.id).toBe(COMPANION_CLIPS[0].id);
  });
});
