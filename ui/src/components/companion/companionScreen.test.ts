import { describe, expect, it } from "vitest";
import { useI18n } from "../../i18n";
import {
  DRAG_MIN_THRESHOLD,
  SCREEN_LABEL_MAX,
  SWIPE_MIN_THRESHOLD,
  WHEEL_STEP_PX,
  accumulateWheel,
  buildScreenPages,
  clampPage,
  clearMediaOffPage,
  dragThreshold,
  easeOutCubic,
  markMediaEnded,
  resolveSwipe,
  stepMenu,
  stepPage,
  swipeThreshold,
  toggleScreenMedia,
} from "./companionScreen";

// 断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就随环境漂移。
useI18n.setState({ locale: "zh-CN" });
const t = useI18n.getState().t;

describe("screen media", () => {
  it("starts the video the user picked on the first tap", () => {
    expect(toggleScreenMedia(null, "/Users/me/moonbox.mp4"))
      .toEqual({ src: "/Users/me/moonbox.mp4", playing: true, ended: false });
  });

  it("pauses and resumes the same video on later taps", () => {
    const playing = toggleScreenMedia(null, "/Users/me/moonbox.mp4");
    const paused = toggleScreenMedia(playing, "/Users/me/jan16.mp4");
    expect(paused).toEqual({ src: "/Users/me/moonbox.mp4", playing: false, ended: false });
    expect(toggleScreenMedia(paused, null)).toEqual({ src: "/Users/me/moonbox.mp4", playing: true, ended: false });
  });

  it("stays idle when the user picked nothing", () => {
    expect(toggleScreenMedia(null, null)).toBeNull();
  });

  it("only records the end when a video finishes, never starting the next one", () => {
    // 片子只能由用户点「影片」页发起：播完只留「已结束」，不自动续播。
    expect(markMediaEnded({ src: "/Users/me/moonbox.mp4", playing: true }))
      .toEqual({ src: "/Users/me/moonbox.mp4", playing: false, ended: true });
    expect(markMediaEnded(null)).toBeNull();
  });

  it("plays a freshly picked video after the previous one ended", () => {
    const ended = markMediaEnded({ src: "/Users/me/moonbox.mp4", playing: true });
    expect(toggleScreenMedia(ended, "/Users/me/jan16.mp4"))
      .toEqual({ src: "/Users/me/jan16.mp4", playing: true, ended: false });
    // 取消选片就退回重放当前这段，屏上不会永远卡在结束态。
    expect(toggleScreenMedia(ended, null)).toEqual({ src: "/Users/me/moonbox.mp4", playing: true, ended: false });
  });

  it("stops on any page other than the video page, or when the menu closes", () => {
    const media = { src: "/Users/me/feb12.mp4", playing: true };
    expect(clearMediaOffPage(media, true, "video")).toEqual(media);
    expect(clearMediaOffPage(media, true, "workspace")).toBeNull();
    expect(clearMediaOffPage(media, false, "video")).toBeNull();
    expect(clearMediaOffPage(null, true, "video")).toBeNull();
  });
});

describe("screen pages", () => {
  it("hides the pending page when nothing awaits a decision", () => {
    expect(buildScreenPages(0, t).map((page) => page.id)).toEqual(["talk", "video", "workspace"]);
  });

  it("inserts the pending page with a clamped count", () => {
    const pages = buildScreenPages(12, t);
    expect(pages.map((page) => page.id)).toEqual(["talk", "decide", "video", "workspace"]);
    expect(pages[1].label).toBe("待定9");
  });

  it("keeps the video page right before the workspace exit", () => {
    const pages = buildScreenPages(3, t);
    expect(pages[pages.length - 2]?.id).toBe("video");
    expect(pages[pages.length - 1]?.id).toBe("workspace");
  });

  it("keeps every label within the four-character budget the screen can draw", () => {
    for (const pending of [0, 1, 9, 40]) {
      for (const page of buildScreenPages(pending, t)) {
        expect(page.label.length).toBeLessThanOrEqual(SCREEN_LABEL_MAX);
      }
    }
  });
});

describe("swipe resolution", () => {
  it("maps vertical travel to page direction", () => {
    expect(resolveSwipe(0, -20)).toBe("next");
    expect(resolveSwipe(0, 20)).toBe("prev");
  });

  it("keeps sub-threshold movement as a tap", () => {
    expect(resolveSwipe(0, 4)).toBe("none");
    expect(resolveSwipe(3, -5)).toBe("none");
  });

  it("ignores mostly horizontal drags", () => {
    expect(resolveSwipe(40, -12)).toBe("none");
  });

  it("does not treat missing coordinates as a swipe", () => {
    expect(resolveSwipe(Number.NaN, -20)).toBe("none");
  });
});

describe("page stepping", () => {
  it("stops at both ends instead of wrapping", () => {
    expect(stepPage(0, 3, "prev")).toBe(0);
    expect(stepPage(2, 3, "next")).toBe(2);
    expect(stepPage(1, 3, "next")).toBe(2);
  });

  it("clamps indexes after the page count shrinks", () => {
    expect(clampPage(3, 2)).toBe(1);
    expect(clampPage(-2, 3)).toBe(0);
    expect(clampPage(Number.NaN, 3)).toBe(0);
    expect(clampPage(1, 0)).toBe(0);
  });

  it("leaves the index untouched when the gesture is not a swipe", () => {
    expect(stepPage(1, 3, "none")).toBe(1);
  });
});


describe("menu swipe outcome", () => {
  it("exits the menu when swiping down on the first page", () => {
    expect(stepMenu(0, 3, "prev")).toEqual({ kind: "exit" });
  });

  it("moves one page before hitting the exit edge", () => {
    expect(stepMenu(1, 3, "prev")).toEqual({ kind: "page", index: 0 });
    expect(stepMenu(0, 3, "next")).toEqual({ kind: "page", index: 1 });
  });

  it("holds at the last page instead of wrapping", () => {
    expect(stepMenu(2, 3, "next")).toEqual({ kind: "hold" });
  });

  it("holds when the gesture is not a swipe", () => {
    expect(stepMenu(1, 3, "none")).toEqual({ kind: "hold" });
  });

  it("keeps the exit gesture on a two-page menu", () => {
    expect(stepMenu(0, 2, "prev")).toEqual({ kind: "exit" });
    expect(stepMenu(1, 2, "next")).toEqual({ kind: "hold" });
  });
});

describe("swipe easing", () => {
  it("runs from 0 to 1 with an ease-out shape", () => {
    expect(easeOutCubic(0)).toBe(0);
    expect(easeOutCubic(1)).toBe(1);
    expect(easeOutCubic(0.5)).toBeCloseTo(0.875);
    expect(easeOutCubic(0.5)).toBeGreaterThan(0.5);
  });

  it("clamps out-of-range and non-finite progress", () => {
    expect(easeOutCubic(-1)).toBe(0);
    expect(easeOutCubic(2)).toBe(1);
    expect(easeOutCubic(Number.NaN)).toBe(1);
  });
});


describe("swipe threshold scaling", () => {
  it("keeps the minimum threshold when the screen height is unknown", () => {
    expect(swipeThreshold(0)).toBe(SWIPE_MIN_THRESHOLD);
    expect(swipeThreshold(Number.NaN)).toBe(SWIPE_MIN_THRESHOLD);
  });

  it("scales with the screen height so a doubled widget is not over-sensitive", () => {
    expect(swipeThreshold(50)).toBeCloseTo(6);
    expect(swipeThreshold(100)).toBeCloseTo(12);
    expect(swipeThreshold(200)).toBeCloseTo(24);
  });

  it("never drops below the minimum on a shrunken screen", () => {
    expect(swipeThreshold(20)).toBe(SWIPE_MIN_THRESHOLD);
  });
});


describe("drag threshold scaling", () => {
  it("falls back to the minimum when the screen height is unknown", () => {
    expect(dragThreshold(0)).toBe(DRAG_MIN_THRESHOLD);
    expect(dragThreshold(Number.NaN)).toBe(DRAG_MIN_THRESHOLD);
  });

  it("starts dragging earlier than the old swipe threshold", () => {
    // 拖动要跟手：同一块屏上拖动阈值必须比原来的滑动阈值更小。
    expect(dragThreshold(50)).toBeCloseTo(4);
    expect(dragThreshold(50)).toBeLessThan(swipeThreshold(50));
    expect(dragThreshold(100)).toBeCloseTo(8);
  });

  it("never drops below the minimum on a shrunken screen", () => {
    expect(dragThreshold(20)).toBe(DRAG_MIN_THRESHOLD);
  });
});

describe("wheel accumulation", () => {
  it("keeps carrying small deltas until a full step is reached", () => {
    let state = accumulateWheel(0, 15);
    expect(state).toEqual({ carried: 15, direction: "none" });
    state = accumulateWheel(state.carried, 15);
    expect(state.direction).toBe("none");
    state = accumulateWheel(state.carried, 15);
    expect(state).toEqual({ carried: 0, direction: "next" });
  });

  it("reads wheel-down as the next page and wheel-up as the previous one", () => {
    expect(accumulateWheel(0, WHEEL_STEP_PX).direction).toBe("next");
    expect(accumulateWheel(0, -WHEEL_STEP_PX).direction).toBe("prev");
  });

  it("resets the carry after a page turn so a long scroll cannot bank extra pages", () => {
    const turned = accumulateWheel(WHEEL_STEP_PX * 2, WHEEL_STEP_PX);
    expect(turned).toEqual({ carried: 0, direction: "next" });
  });

  it("treats missing deltas as no movement", () => {
    expect(accumulateWheel(0, Number.NaN)).toEqual({ carried: 0, direction: "none" });
    expect(accumulateWheel(Number.NaN, WHEEL_STEP_PX).direction).toBe("next");
  });
});
