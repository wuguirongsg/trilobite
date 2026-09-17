import type { CSSProperties } from "react";
import type { AgentRunState, ConversationBucket } from "../stores/agentStore";

const SELF_EVOLUTION_SKILL_ID = "self-evolution";
const HELIX_RUNG_COUNT = 9;

interface SelfEvolutionState {
  runsById: Record<string, AgentRunState>;
  conversationsById: Record<string, ConversationBucket>;
}

export function isSelfEvolutionActive(state: SelfEvolutionState): boolean {
  return Object.values(state.runsById).some((run) =>
    state.conversationsById[run.conversationId]?.loadedSkills.some(
      (skill) => skill.id === SELF_EVOLUTION_SKILL_ID,
    ),
  );
}

export default function SelfEvolutionIndicator({ label }: { label: string }) {
  return (
    <div
      className="self-evolution-indicator"
      role="status"
      aria-live="polite"
      aria-label={label}
      title={label}
    >
      <span className="self-evolution-dna" aria-hidden="true">
        {Array.from({ length: HELIX_RUNG_COUNT }, (_, index) => (
          <span
            key={index}
            className="self-evolution-rung"
            style={{ "--dna-phase": `${index * -0.15}s` } as CSSProperties}
          />
        ))}
      </span>
      <span className="self-evolution-label">{label}</span>
    </div>
  );
}
