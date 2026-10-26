import { describe, expect, it } from "vitest";
import type { CompanionRun, CompanionRunEvent } from "./companionMessagesClient";
import { NARRATION_MAX_AGE_MS, narrationCues } from "./companionNarration";

const NOW = 1_800_000_000_000;

function run(over: Partial<CompanionRun> = {}): CompanionRun {
  return {
    run_id: "r1", conversation_id: "companion:b:home", turn_id: "t1", status: "running",
    created_at: NOW / 1000, last_event_seq: 0, lane_kind: "companion_b", task_id: null, ...over,
  };
}

function event(type: string, seq: number): CompanionRunEvent {
  return { type, seq };
}

describe("narrationCues", () => {
  it("announces the start of a run that is still working", () => {
    expect(narrationCues([run()], {}, NOW)).toEqual([
      { runId: "r1", sourceSeq: 0, kind: "start" },
    ]);
  });

  it("stays quiet about runs older than the freshness window", () => {
    // 窗口一打开就把历史结果念一遍，是最劝退的体验。
    const stale = run({ status: "completed", created_at: (NOW - NARRATION_MAX_AGE_MS - 1) / 1000 });
    expect(narrationCues([stale], { r1: [event("done", 9)] }, NOW)).toEqual([]);
  });

  it("speaks the result only when the done event is actually there", () => {
    const done = run({ status: "completed" });
    expect(narrationCues([done], { r1: [event("tool_end", 3), event("done", 4)] }, NOW))
      .toEqual([{ runId: "r1", sourceSeq: 4, kind: "done" }]);
    // 没有 done 事件时后端会返回空，请求本身注定白跑，所以这里就不发。
    expect(narrationCues([done], { r1: [event("tool_end", 3)] }, NOW)).toEqual([]);
  });

  it("reports a failure only when an error event exists", () => {
    const failed = run({ status: "failed" });
    expect(narrationCues([failed], { r1: [event("error", 7)] }, NOW))
      .toEqual([{ runId: "r1", sourceSeq: 7, kind: "error" }]);
    expect(narrationCues([failed], {}, NOW)).toEqual([]);
  });

  it("raises the newest pending approval, not every one it has seen", () => {
    const waiting = run();
    const cues = narrationCues([waiting], { r1: [event("auth_required", 2), event("auth_required", 5)] }, NOW);
    expect(cues.filter((cue) => cue.kind === "auth_required"))
      .toEqual([{ runId: "r1", sourceSeq: 5, kind: "auth_required" }]);
  });

  it("ignores runs from lanes that are not the executing side", () => {
    expect(narrationCues([run({ lane_kind: "companion_a" })], {}, NOW)).toEqual([]);
  });

  it("does not announce the start of a run that already settled", () => {
    const completed = run({ status: "completed" });
    expect(narrationCues([completed], { r1: [event("done", 4)] }, NOW))
      .toEqual([{ runId: "r1", sourceSeq: 4, kind: "done" }]);
  });
});
