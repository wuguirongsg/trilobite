import { describe, expect, it } from "vitest";
import {
  AGENT_PANEL_DEFAULT_WIDTH,
  AGENT_PANEL_MAX_WIDTH,
  AGENT_PANEL_MIN_WIDTH,
  clampAgentPanelWidth,
} from "./agentPanelLayout";

describe("clampAgentPanelWidth", () => {
  it("keeps values at or above the minimum", () => {
    expect(clampAgentPanelWidth(100, 1600)).toBe(AGENT_PANEL_MIN_WIDTH);
    expect(clampAgentPanelWidth(AGENT_PANEL_MIN_WIDTH, 1600)).toBe(AGENT_PANEL_MIN_WIDTH);
  });

  it("allows a much wider panel than the old 480px cap (REQ-95)", () => {
    expect(AGENT_PANEL_MAX_WIDTH).toBe(960);
    expect(clampAgentPanelWidth(640, 1600)).toBe(640);
    expect(clampAgentPanelWidth(900, 1600)).toBe(900);
    expect(clampAgentPanelWidth(2000, 1600)).toBe(AGENT_PANEL_MAX_WIDTH);
  });

  it("still protects the editor on narrow windows via the viewport ratio", () => {
    // 1280 * 0.6 = 768，低于 960 的绝对上限，所以由比例决定。
    expect(clampAgentPanelWidth(2000, 1280)).toBe(768);
    // 1600 * 0.6 = 960，恰好等于绝对上限。
    expect(clampAgentPanelWidth(2000, 1600)).toBe(960);
  });

  it("keeps the default width inside the range", () => {
    expect(AGENT_PANEL_DEFAULT_WIDTH).toBeGreaterThanOrEqual(AGENT_PANEL_MIN_WIDTH);
    expect(AGENT_PANEL_DEFAULT_WIDTH).toBeLessThanOrEqual(AGENT_PANEL_MAX_WIDTH);
  });
});
