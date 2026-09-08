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
    goals: [],
    recent_events: [],
    seen_event_keys: 0,
    last_updated_at: 0,
    paused: false,
    next_wake_at: null,
    wait_reason: null,
    observations: [],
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

  it("uses structured proposed goals for the candidate count", () => {
    const state = snapshot({
      goals: [{
        id: "goal-1",
        dedupe_key: "failure:test",
        drive: "failure",
        title: "Investigate failure",
        reason: "failure pressure",
        observation_intent: "Inspect the failure",
        evidence_refs: ["trace:1"],
        expected_value: 0.7,
        urgency: 0.8,
        estimated_cost: 0.1,
        budget: {
          max_wall_seconds: 300,
          max_tokens: 4000,
          max_tool_calls: 5,
          max_network_requests: 0,
        },
        stop_conditions: ["Cause isolated"],
        candidate_ids: ["candidate-1"],
        created_at: 1,
        updated_at: 1,
        next_check_at: null,
        status: "proposed",
      }],
    });

    expect(deriveAutonomyPresentation(state)).toEqual({ status: "candidates", count: 1 });
  });

  it("does not count paused or dismissed goals as candidates", () => {
    const baseGoal = {
      id: "goal-1",
      dedupe_key: "failure:test",
      drive: "failure" as const,
      title: "Investigate failure",
      reason: "failure pressure",
      observation_intent: "Inspect the failure",
      evidence_refs: ["trace:1"],
      expected_value: 0.7,
      urgency: 0.8,
      estimated_cost: 0.1,
      budget: {
        max_wall_seconds: 300,
        max_tokens: 4000,
        max_tool_calls: 5,
        max_network_requests: 0,
      },
      stop_conditions: ["Cause isolated"],
      candidate_ids: ["candidate-1"],
      created_at: 1,
      updated_at: 1,
      next_check_at: null,
    };
    const state = snapshot({
      goals: [
        { ...baseGoal, id: "paused", status: "paused" },
        { ...baseGoal, id: "dismissed", status: "dismissed" },
      ],
    });

    expect(deriveAutonomyPresentation(state)).toEqual({ status: "observing", count: 0 });
  });

  it("reports paused when the scheduler is globally paused", () => {
    expect(deriveAutonomyPresentation(snapshot({ paused: true }))).toEqual({
      status: "paused",
      count: 0,
    });
  });

  it("reports waiting when a goal is waiting for the next check", () => {
    const state = snapshot({
      next_wake_at: 999,
      wait_reason: "scheduled",
      goals: [{
        id: "goal-1",
        dedupe_key: "failure:test",
        drive: "failure",
        title: "Investigate failure",
        reason: "failure pressure",
        observation_intent: "Inspect the failure",
        evidence_refs: ["trace:1"],
        expected_value: 0.7,
        urgency: 0.8,
        estimated_cost: 0.1,
        budget: {
          max_wall_seconds: 300,
          max_tokens: 4000,
          max_tool_calls: 5,
          max_network_requests: 0,
        },
        stop_conditions: ["Cause isolated"],
        candidate_ids: ["candidate-1"],
        created_at: 1,
        updated_at: 1,
        next_check_at: 999,
        status: "waiting",
      }],
    });

    expect(deriveAutonomyPresentation(state)).toEqual({ status: "waiting", count: 1 });
  });

  it("reports exploring while a bounded observation is active", () => {
    const state = snapshot({
      automatic_execution: false,
      goals: [{
        id: "goal-1",
        dedupe_key: "test-run:pytest tests/test_foo.py",
        drive: "failure",
        title: "Investigate failure",
        reason: "failure pressure",
        observation_intent: "Inspect the failure",
        evidence_refs: ["test-log:1"],
        expected_value: 0.7,
        urgency: 0.8,
        estimated_cost: 0.1,
        budget: {
          max_wall_seconds: 300,
          max_tokens: 4000,
          max_tool_calls: 5,
          max_network_requests: 0,
        },
        stop_conditions: ["Cause isolated"],
        candidate_ids: ["candidate-1"],
        created_at: 1,
        updated_at: 1,
        next_check_at: 1,
        status: "active",
      }],
    });

    expect(deriveAutonomyPresentation(state)).toEqual({ status: "exploring", count: 1 });
  });

  it("reports attention for pending high-value outcomes", () => {
    const state = snapshot({
      attention_items: [{
        id: "att-1",
        title: "Test passed",
        summary: "whitelist test exited 0",
        kind: "result",
        outcome_id: "out-1",
        goal_id: "goal-1",
        created_at: 1,
        status: "pending",
        enter_chat: true,
      }],
    });

    expect(deriveAutonomyPresentation(state)).toEqual({ status: "attention", count: 1 });
  });

  it("does not describe queued observe-only goals as executing", () => {
    const state = snapshot({
      goals: [{
        id: "goal-1",
        dedupe_key: "failure:test",
        drive: "failure",
        title: "Investigate failure",
        reason: "failure pressure",
        observation_intent: "Inspect the failure",
        evidence_refs: ["trace:1"],
        expected_value: 0.7,
        urgency: 0.8,
        estimated_cost: 0.1,
        budget: {
          max_wall_seconds: 300,
          max_tokens: 4000,
          max_tool_calls: 5,
          max_network_requests: 0,
        },
        stop_conditions: ["Cause isolated"],
        candidate_ids: ["candidate-1"],
        created_at: 1,
        updated_at: 1,
        next_check_at: 1,
        status: "queued",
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
