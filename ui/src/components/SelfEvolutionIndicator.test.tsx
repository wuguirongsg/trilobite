import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { emptyBucket, type AgentRunState } from "../stores/agentStore";
import SelfEvolutionIndicator, { isSelfEvolutionActive } from "./SelfEvolutionIndicator";

const activeRun: AgentRunState = {
  runId: "run-1",
  conversationId: "conversation-1",
  targetMessageId: "message-1",
  status: "running",
};

describe("isSelfEvolutionActive", () => {
  it("is active only while a run has loaded the self-evolution skill", () => {
    expect(isSelfEvolutionActive({
      runsById: { [activeRun.runId]: activeRun },
      conversationsById: {
        [activeRun.conversationId]: {
          ...emptyBucket(),
          loadedSkills: [{ id: "self-evolution", name: "Self evolution" }],
        },
      },
    })).toBe(true);

    expect(isSelfEvolutionActive({
      runsById: { [activeRun.runId]: activeRun },
      conversationsById: {
        [activeRun.conversationId]: {
          ...emptyBucket(),
          loadedSkills: [{ id: "research", name: "Research" }],
        },
      },
    })).toBe(false);

    expect(isSelfEvolutionActive({
      runsById: {},
      conversationsById: {
        [activeRun.conversationId]: {
          ...emptyBucket(),
          loadedSkills: [{ id: "self-evolution", name: "Self evolution" }],
        },
      },
    })).toBe(false);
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
