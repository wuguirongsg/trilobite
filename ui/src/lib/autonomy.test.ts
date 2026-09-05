import { describe, expect, it } from "vitest";
import {
  deriveAutonomyPresentation,
  strongestDrives,
  type AutonomySnapshot,
} from "./autonomy";

function snapshot(overrides: Partial<AutonomySnapshot> = {}): AutonomySnapshot {
  return {
    mode: "observe_only",
    implemented: true,
    automatic_execution: false,
    drives: {
      uncertainty: 0,
      contradiction: 0,
      staleness: 0,
      unfinished: 0,
      failure: 0,
      opportunity: 0,
    },
    candidates: [],
    recent_events: [],
    seen_event_keys: 0,
    last_updated_at: 0,
    ...overrides,
  };
}

describe("autonomy presentation", () => {
  it("reports offline until a real snapshot is available", () => {
    expect(deriveAutonomyPresentation(null)).toEqual({ status: "offline", count: 0 });
  });

  it("does not describe observe-only candidates as executing", () => {
    const state = snapshot({
      candidates: [{
        id: "candidate-1",
        event_id: "event-1",
        drive: "failure",
        title: "Investigate failure",
        reason: "failure pressure",
        observation_intent: "Inspect the failure",
        activation: 0.8,
        expected_information_gain: 0.7,
        created_at: 1,
        status: "proposed",
      }],
    });

    expect(deriveAutonomyPresentation(state)).toEqual({ status: "candidates", count: 1 });
  });

  it("sorts the strongest drives", () => {
    expect(strongestDrives({
      uncertainty: 0.2,
      contradiction: 0.7,
      staleness: 0.1,
      unfinished: 0.5,
      failure: 0.9,
      opportunity: 0.3,
    }, 2)).toEqual([["failure", 0.9], ["contradiction", 0.7]]);
  });
});

