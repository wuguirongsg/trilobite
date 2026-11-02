import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { AgentRunState } from "../stores/agentStore";
import SelfEvolutionIndicator, { selectSelfEvolutionPhase } from "./SelfEvolutionIndicator";

const activeRun: AgentRunState = {
  runId: "run-1",
  conversationId: "conversation-1",
  targetMessageId: "message-1",
  status: "running",
};

describe("selectSelfEvolutionPhase", () => {
  it("uses the explicit runtime lifecycle instead of loaded skills", () => {
    expect(selectSelfEvolutionPhase({
      selectedConversationId: "conversation-1",
      runsById: {
        [activeRun.runId]: {
          ...activeRun,
          evolution: { phase: "modifying", detail: "ui/src/App.tsx" },
        },
      },
    })).toBe("modifying");

    expect(selectSelfEvolutionPhase({
      selectedConversationId: "conversation-1",
      runsById: { [activeRun.runId]: activeRun },
    })).toBeNull();

    expect(selectSelfEvolutionPhase({
      selectedConversationId: "conversation-1",
      runsById: {},
    })).toBeNull();
  });

  it("ignores runs belonging to other conversations", () => {
    // Regression: after switching to a non-source project (e.g. TuiCode), a
    // leftover self-source run must not keep the indicator lit.
    expect(selectSelfEvolutionPhase({
      selectedConversationId: "conversation-tuicode",
      runsById: {
        [activeRun.runId]: {
          ...activeRun,
          conversationId: "conversation-trilobite",
          evolution: { phase: "modifying" },
        },
      },
    })).toBeNull();
  });
});


describe("SelfEvolutionIndicator", () => {
  it("renders an accessible animated DNA status", () => {
    const html = renderToStaticMarkup(<SelfEvolutionIndicator label="自我进化中" />);

    expect(html).toContain('role="status"');
    expect(html).toContain('aria-label="自我进化中"');
    expect(html).toContain("self-evolution-dna");
    expect(html.match(/self-evolution-rung/g)).toHaveLength(9);
  });

  it("shows only the helix: no border frame and no visible label text", () => {
    // 需求：顶部只保留双螺旋动画，去掉外框与后面的描述文字；
    // 阶段文案只留在 aria-label / title 里，不做可见文本。
    const html = renderToStaticMarkup(<SelfEvolutionIndicator label="自我进化中" />);

    expect(html).not.toContain("self-evolution-label");
    expect(html.replace(/<[^>]*>/g, "").trim()).toBe("");
  });
});
