import type { CSSProperties } from "react";
import type { AgentRunState, EvolutionPhase } from "../stores/agentStore";

const HELIX_RUNG_COUNT = 9;

interface SelfEvolutionState {
  runsById: Record<string, AgentRunState>;
  selectedConversationId: string;
}

/**
 * Only the *currently viewed* conversation may light up the indicator.
 *
 * Backend correctness is not enough: a stale run from an already-finished
 * self-source chat would otherwise keep the animation on after the user
 * switches to another project. Filtering by `selectedConversationId` keeps
 * the signal tied to what the user is actually looking at.
 */
export function selectSelfEvolutionPhase(state: SelfEvolutionState): EvolutionPhase | null {
  const activeRunId = state.runsById === undefined
    ? undefined
    : Object.values(state.runsById).find(
        (run) => run.conversationId === state.selectedConversationId && run.evolution,
      )?.runId;
  if (!activeRunId) return null;
  return state.runsById[activeRunId].evolution?.phase ?? null;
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
