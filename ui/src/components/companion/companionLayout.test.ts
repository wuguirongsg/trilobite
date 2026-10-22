import { describe, expect, it } from "vitest";
import {
  CHAT_MIN_WIDTH,
  DEFAULT_PANE_WIDTHS,
  SIDEBAR_MAX_WIDTH,
  SIDEBAR_MIN_WIDTH,
  TASKS_MAX_WIDTH,
  TASKS_MIN_WIDTH,
  clampSidebarWidth,
  clampTasksWidth,
  parsePaneWidths,
} from "./companionLayout";

describe("clampSidebarWidth", () => {
  it("never goes below the minimum", () => {
    expect(clampSidebarWidth(10, 1600, DEFAULT_PANE_WIDTHS.tasks)).toBe(SIDEBAR_MIN_WIDTH);
    expect(clampSidebarWidth(Number.NaN, 1600, DEFAULT_PANE_WIDTHS.tasks)).toBe(SIDEBAR_MIN_WIDTH);
  });

  it("stops at the absolute maximum on wide windows", () => {
    expect(clampSidebarWidth(2000, 2000, DEFAULT_PANE_WIDTHS.tasks)).toBe(SIDEBAR_MAX_WIDTH);
  });

  it("keeps the chat column usable by shrinking the allowed maximum", () => {
    // 820 - 380 - 360 = 80 → 低于左栏下限，因此由下限兜底。
    expect(clampSidebarWidth(400, 820, DEFAULT_PANE_WIDTHS.tasks)).toBe(SIDEBAR_MIN_WIDTH);
    // 1100 - 380 - 360 = 360 → 上限被中间栏最小宽度压到 360。
    expect(clampSidebarWidth(420, 1100, DEFAULT_PANE_WIDTHS.tasks)).toBe(360);
    expect(clampSidebarWidth(420, 1100, DEFAULT_PANE_WIDTHS.tasks) + DEFAULT_PANE_WIDTHS.tasks + CHAT_MIN_WIDTH)
      .toBe(1100);
  });

  it("rounds to whole pixels", () => {
    expect(clampSidebarWidth(250.6, 1600, DEFAULT_PANE_WIDTHS.tasks)).toBe(251);
  });
});

describe("clampTasksWidth", () => {
  it("never goes below the minimum", () => {
    expect(clampTasksWidth(10, 1600, DEFAULT_PANE_WIDTHS.sidebar)).toBe(TASKS_MIN_WIDTH);
  });

  it("stops at the absolute maximum on wide windows", () => {
    expect(clampTasksWidth(2000, 2400, DEFAULT_PANE_WIDTHS.sidebar)).toBe(TASKS_MAX_WIDTH);
  });

  it("shares the same chat protection as the sidebar", () => {
    // 1000 - 232 - 360 = 408 → 右栏最多 408，而不是 760。
    expect(clampTasksWidth(760, 1000, DEFAULT_PANE_WIDTHS.sidebar)).toBe(408);
  });
});

describe("parsePaneWidths", () => {
  it("falls back to the defaults for missing or broken payloads", () => {
    expect(parsePaneWidths(null)).toEqual(DEFAULT_PANE_WIDTHS);
    expect(parsePaneWidths("not json")).toEqual(DEFAULT_PANE_WIDTHS);
    expect(parsePaneWidths("[]")).toEqual(DEFAULT_PANE_WIDTHS);
    expect(parsePaneWidths(JSON.stringify({ sidebar: "260" }))).toEqual(DEFAULT_PANE_WIDTHS);
  });

  it("keeps valid numbers and only fills the missing side", () => {
    expect(parsePaneWidths(JSON.stringify({ sidebar: 260, tasks: 420 }))).toEqual({ sidebar: 260, tasks: 420 });
    expect(parsePaneWidths(JSON.stringify({ sidebar: 260 }))).toEqual({
      sidebar: 260,
      tasks: DEFAULT_PANE_WIDTHS.tasks,
    });
  });
});
