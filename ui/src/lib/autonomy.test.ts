import { describe, expect, it } from "vitest";
import {
  deriveAutonomyPresentation,
  eventDayKey,
  evidenceTarget,
  groupEventsByDay,
  isInvestigableEvent,
  strongestDrives,
  visibleSituationFacts,
  type AutonomyEventRecord,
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

  it("does not treat chat-side candidates as an agenda", () => {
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
        dedupe_key: "tool:search_files:failure",
      }],
    });

    expect(deriveAutonomyPresentation(state)).toEqual({ status: "observing", count: 0 });
  });

  it("counts investigable candidates as an agenda", () => {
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
        dedupe_key: "test-run:pytest tests/test_foo.py",
      }],
    });

    expect(deriveAutonomyPresentation(state)).toEqual({ status: "candidates", count: 1 });
  });

  it("uses structured proposed goals for the candidate count", () => {
    const state = snapshot({
      goals: [{
        id: "goal-1",
        dedupe_key: "test-run:pytest tests/test_foo.py",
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
        dedupe_key: "test-run:pytest tests/test_foo.py",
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
        dedupe_key: "test-run:pytest tests/test_foo.py",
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

  it("shows recent events when the sidecar has not compiled a situation yet", () => {
    const state = snapshot({
      recent_events: [{
        id: "e1",
        source: "tool",
        kind: "tool_result",
        summary: "search_files found 50 matches",
        salience: 0.45,
        novelty: 0.65,
        confidence: 0.9,
        cost: 0,
        risk: 0,
        dedupe_key: "tool:search_files:result",
        payload_ref: "chat:1",
        related_goal_ids: [],
        observed_at: 1,
      }],
    });

    const facts = visibleSituationFacts(state);
    expect(facts).toHaveLength(1);
    expect(facts[0]?.summary).toBe("search_files found 50 matches");
    expect(facts[0]?.disposition).toBe("recorded");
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

function event(overrides: Partial<AutonomyEventRecord>): AutonomyEventRecord {
  return {
    id: "e1",
    source: "web",
    kind: "new_evidence",
    summary: "title",
    salience: 0.5,
    novelty: 0.5,
    confidence: 0.5,
    cost: 0.1,
    risk: 0.1,
    dedupe_key: "web:1",
    payload_ref: "https://example.com/a",
    related_goal_ids: [],
    observed_at: 1_700_000_000,
    ...overrides,
  };
}

describe("observation evidence", () => {
  it("classifies urls, test logs, workspace paths and event refs", () => {
    expect(evidenceTarget("https://a.com/x", "e1")).toEqual({
      kind: "url",
      href: "https://a.com/x",
    });
    expect(evidenceTarget("test-log:abc", "e1")).toEqual({
      kind: "test-log",
      runId: "abc",
    });
    expect(evidenceTarget("docs/a.md", "e1")).toEqual({
      kind: "workspace",
      path: "docs/a.md",
    });
    expect(evidenceTarget("", "e1")).toEqual({ kind: "none", ref: "event:e1" });
    expect(evidenceTarget("event:e1", "e1")).toEqual({
      kind: "none",
      ref: "event:e1",
    });
  });

  it("groups consecutive observations by calendar day", () => {
    const day1 = Date.UTC(2024, 0, 1, 12) / 1000;
    const day2 = Date.UTC(2024, 0, 2, 12) / 1000;
    const groups = groupEventsByDay([
      event({ id: "a", observed_at: day1 }),
      event({ id: "b", observed_at: day1 }),
      event({ id: "c", observed_at: day2 }),
    ]);

    expect(groups.map((group) => group.items.length)).toEqual([2, 1]);
    expect(groups[0].key).toBe(eventDayKey(day1));
  });

  it("only treats test-run dedupe keys as investigable", () => {
    expect(isInvestigableEvent(event({ dedupe_key: "test-run:pytest" }))).toBe(true);
    expect(isInvestigableEvent(event({ dedupe_key: "web:1" }))).toBe(false);
  });
});
