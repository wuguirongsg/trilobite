import { describe, expect, it } from "vitest";
import {
  NAV_RAIL_ORDER,
  NAV_RAIL_WIDTH,
  SIDEBAR_DEFAULT_WIDTH,
  SIDEBAR_MAX_WIDTH,
  SIDEBAR_MIN_WIDTH,
  clampSidebarWidth,
  sidebarPanelContent,
} from "./sidebarLayout";

describe("clampSidebarWidth", () => {
  it("keeps values inside the VS Code-like sidebar range", () => {
    expect(clampSidebarWidth(100)).toBe(SIDEBAR_MIN_WIDTH);
    expect(clampSidebarWidth(900)).toBe(SIDEBAR_MAX_WIDTH);
    expect(clampSidebarWidth(300)).toBe(300);
  });

  it("allows a wide file panel (REQ-95)", () => {
    expect(SIDEBAR_MAX_WIDTH).toBe(800);
    expect(clampSidebarWidth(640)).toBe(640);
  });

  it("falls back to the default width when nothing is stored", () => {
    expect(SIDEBAR_DEFAULT_WIDTH).toBeGreaterThanOrEqual(SIDEBAR_MIN_WIDTH);
    expect(SIDEBAR_DEFAULT_WIDTH).toBeLessThanOrEqual(SIDEBAR_MAX_WIDTH);
  });
});

describe("NAV_RAIL_ORDER", () => {
  it("puts Agent on top and Workspace below Projects (REQ-72)", () => {
    expect(NAV_RAIL_ORDER).toEqual(["agent", "gallery", "projects", "workspace"]);
  });

  it("uses a fixed rail width that fits icon-only buttons", () => {
    expect(NAV_RAIL_WIDTH).toBe(48);
  });
});

describe("sidebarPanelContent", () => {
  it("shows the conversation list only for the Agent view", () => {
    expect(sidebarPanelContent("agent")).toBe("chats");
  });

  it("shows the file tree only for the Workspace view", () => {
    expect(sidebarPanelContent("workspace")).toBe("files");
  });

  it("leaves no panel for Gallery / Projects / Git / Settings", () => {
    expect(sidebarPanelContent("gallery")).toBeNull();
    expect(sidebarPanelContent("projects")).toBeNull();
    expect(sidebarPanelContent("git")).toBeNull();
    expect(sidebarPanelContent("settings")).toBeNull();
  });
});
