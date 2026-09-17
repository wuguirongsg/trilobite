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
      runsById: {
        [activeRun.runId]: {
          ...activeRun,
          evolution: { phase: "modifying", detail: "ui/src/App.tsx" },
        },
      },
    })).toBe("modifying");

    expect(selectSelfEvolutionPhase({
      runsById: { [activeRun.runId]: activeRun },
    })).toBeNull();

    expect(selectSelfEvolutionPhase({ runsById: {} })).toBeNull();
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
});
