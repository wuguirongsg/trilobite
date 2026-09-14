import { describe, expect, it } from "vitest";
import {
  CHATS_RATIO_MAX,
  CHATS_RATIO_MIN,
  SIDEBAR_MAX_WIDTH,
  SIDEBAR_MIN_WIDTH,
  chatsRatioFromPointer,
  clampChatsRatio,
  clampSidebarWidth,
  sectionFlexStyle,
} from "./sidebarLayout";

describe("clampSidebarWidth", () => {
  it("keeps values inside the VS Code-like sidebar range", () => {
    expect(clampSidebarWidth(100)).toBe(SIDEBAR_MIN_WIDTH);
    expect(clampSidebarWidth(900)).toBe(SIDEBAR_MAX_WIDTH);
    expect(clampSidebarWidth(300)).toBe(300);
  });
});

describe("clampChatsRatio", () => {
  it("rejects non-finite and out-of-range ratios", () => {
    expect(clampChatsRatio(Number.NaN)).toBeGreaterThan(0);
    expect(clampChatsRatio(0)).toBe(CHATS_RATIO_MIN);
    expect(clampChatsRatio(1)).toBe(CHATS_RATIO_MAX);
    expect(clampChatsRatio(0.5)).toBe(0.5);
  });
});

describe("chatsRatioFromPointer", () => {
  it("grows the chats pane as the pointer moves down", () => {
    const top = 100;
    const height = 400;
    const header = 32;
    const splitter = 6;
    const upper = chatsRatioFromPointer(top + header + 40, top, height, header, splitter);
    const lower = chatsRatioFromPointer(top + header + 200, top, height, header, splitter);
    expect(lower).toBeGreaterThan(upper);
  });

  it("clamps when the pointer is on a header", () => {
    expect(chatsRatioFromPointer(100, 100, 400)).toBe(CHATS_RATIO_MIN);
  });
});

describe("sectionFlexStyle", () => {
  it("uses integer grow so the chats pane cannot collapse to zero", () => {
    const style = sectionFlexStyle(0.42, 128);
    expect(style.flexGrow).toBe(42);
    expect(style.minHeight).toBe(128);
    expect(style.flexBasis).toBe(0);
  });
});
