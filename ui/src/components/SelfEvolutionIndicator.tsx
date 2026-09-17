import type { CSSProperties } from "react";
import type { AgentRunState, EvolutionPhase } from "../stores/agentStore";

const HELIX_RUNG_COUNT = 9;

interface SelfEvolutionState {
  runsById: Record<string, AgentRunState>;
}

export function selectSelfEvolutionPhase(state: SelfEvolutionState): EvolutionPhase | null {
  for (const run of Object.values(state.runsById)) {
    if (run.evolution) return run.evolution.phase;
  }
  return null;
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
