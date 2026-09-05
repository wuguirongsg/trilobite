import { describe, expect, it } from "vitest";
import { applyDeepAnalysisEvent } from "./deepAnalysis";

describe("applyDeepAnalysisEvent", () => {
  it("builds a visible dynamic plan and advances a stage", () => {
    let runs = applyDeepAnalysisEvent([], {
      type: "deep_analysis_start",
      run_id: "da-1",
      method: "systems_thinking",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_plan",
      run_id: "da-1",
      selection_reason: "存在反馈回路",
      stages: [
        { id: "boundary", title: "划定边界", strategy: "sequential_analysis", depends_on: [] },
        { id: "loops", title: "识别反馈", strategy: "sequential_analysis", depends_on: ["boundary"] },
      ],
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_complete",
      run_id: "da-1",
      stage_id: "boundary",
      summary: "边界已确定",
      assumptions: ["口径一致"],
    });

    expect(runs[0].status).toBe("running");
    expect(runs[0].stages).toHaveLength(2);
    expect(runs[0].stages[0]).toMatchObject({ status: "completed", summary: "边界已确定" });
    expect(runs[0].stages[1].status).toBe("pending");
  });

  it("does not let a later stage_start reopen a completed stage", () => {
    let runs = applyDeepAnalysisEvent([], {
      type: "deep_analysis_plan",
      run_id: "da-1",
      stages: [
        { id: "boundary", title: "划定边界", strategy: "sequential_analysis", depends_on: [] },
        { id: "loops", title: "识别反馈", strategy: "sequential_analysis", depends_on: ["boundary"] },
      ],
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_complete",
      run_id: "da-1",
      stage_id: "boundary",
      summary: "边界已确定",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_start",
      run_id: "da-1",
      stage_id: "boundary",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_complete",
      run_id: "da-1",
      stage_id: "loops",
      summary: "反馈已识别",
    });

    expect(runs[0].stages[0]).toMatchObject({ status: "completed", summary: "边界已确定" });
    expect(runs[0].stages[1]).toMatchObject({ status: "completed", summary: "反馈已识别" });
  });

  it("keeps already-recorded stage progress if the plan event arrives again", () => {
    let runs = applyDeepAnalysisEvent([], {
      type: "deep_analysis_plan",
      run_id: "da-1",
      stages: [
        { id: "boundary", title: "划定边界", strategy: "sequential_analysis", depends_on: [] },
        { id: "loops", title: "识别反馈", strategy: "sequential_analysis", depends_on: ["boundary"] },
        { id: "side_effects", title: "副作用", strategy: "sequential_analysis", depends_on: ["loops"] },
        { id: "leverage", title: "杠杆点", strategy: "sequential_analysis", depends_on: ["side_effects"] },
      ],
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_complete",
      run_id: "da-1",
      stage_id: "boundary",
      summary: "边界已确定",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_plan",
      run_id: "da-1",
      stages: [
        { id: "boundary", title: "划定边界", strategy: "sequential_analysis", depends_on: [] },
        { id: "loops", title: "识别反馈", strategy: "sequential_analysis", depends_on: ["boundary"] },
        { id: "side_effects", title: "副作用", strategy: "sequential_analysis", depends_on: ["loops"] },
        { id: "leverage", title: "杠杆点", strategy: "sequential_analysis", depends_on: ["side_effects"] },
      ],
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_complete",
      run_id: "da-1",
      stage_id: "loops",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_complete",
      run_id: "da-1",
      stage_id: "side_effects",
    });

    expect(runs[0].stages.map((stage) => stage.status)).toEqual([
      "completed",
      "completed",
      "completed",
      "pending",
    ]);
  });

  it("marks the in-flight stage as error when the whole run times out", () => {
    let runs = applyDeepAnalysisEvent([], {
      type: "deep_analysis_plan",
      run_id: "da-1",
      stages: [
        { id: "boundary", title: "划定边界", strategy: "sequential_analysis", depends_on: [] },
        { id: "loops", title: "识别反馈", strategy: "sequential_analysis", depends_on: ["boundary"] },
      ],
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_complete",
      run_id: "da-1",
      stage_id: "boundary",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_start",
      run_id: "da-1",
      stage_id: "loops",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_error",
      run_id: "da-1",
      error: "deep_analysis_timeout",
    });

    expect(runs[0].status).toBe("error");
    expect(runs[0].stages[0].status).toBe("completed");
    expect(runs[0].stages[1]).toMatchObject({ status: "error", error: "deep_analysis_timeout" });
  });

  it("streams planning and stage thoughts without resetting progress", () => {
    let runs = applyDeepAnalysisEvent([], {
      type: "deep_analysis_start",
      run_id: "da-1",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_thought",
      run_id: "da-1",
      content: "先拆成边界和反馈",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_plan",
      run_id: "da-1",
      stages: [
        { id: "boundary", title: "划定边界", strategy: "sequential_analysis", depends_on: [] },
      ],
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_start",
      run_id: "da-1",
      stage_id: "boundary",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_thought",
      run_id: "da-1",
      stage_id: "boundary",
      content: "事实是研发增加了",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_thought",
      run_id: "da-1",
      stage_id: "boundary",
      content: "，活跃却在下降",
    });

    expect(runs[0].planningThought).toBe("先拆成边界和反馈");
    expect(runs[0].stages[0]).toMatchObject({
      status: "running",
      thought: "事实是研发增加了，活跃却在下降",
    });
  });

  it("keeps partial completion and usage", () => {
    const runs = applyDeepAnalysisEvent([], {
      type: "deep_analysis_complete",
      run_id: "da-2",
      status: "partial",
      summary: "仅完成第一阶段",
      stop_reason: "stage_timeout",
      usage: { model_calls: 2, elapsed_seconds: 58.2 },
    });

    expect(runs[0]).toMatchObject({
      status: "partial",
      stopReason: "stage_timeout",
      usage: { modelCalls: 2, elapsedSeconds: 58.2 },
    });
  });

  it("tracks model rounds and tool interactions without double counting", () => {
    let runs = applyDeepAnalysisEvent([], {
      type: "deep_analysis_plan",
      run_id: "da-visible",
      model_calls_used: 1,
      stages: [{ id: "scope", title: "界定边界", depends_on: [] }],
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_model_start",
      run_id: "da-visible",
      stage_id: "scope",
      interaction_id: "scope:model:1",
      turn: 1,
      model_call_index: 2,
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_model_start",
      run_id: "da-visible",
      stage_id: "scope",
      interaction_id: "scope:model:1",
      turn: 1,
      model_call_index: 2,
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_model_complete",
      run_id: "da-visible",
      stage_id: "scope",
      interaction_id: "scope:model:1",
      turn: 1,
      model_call_index: 2,
      duration_ms: 1250,
      summary: "本轮计划调用工具：read_note。",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_evidence_needed",
      run_id: "da-visible",
      stage_id: "scope",
      interaction_id: "scope:tool:1:1",
      turn: 1,
      tool_name: "read_note",
      input: { path: "a.md" },
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_evidence_complete",
      run_id: "da-visible",
      stage_id: "scope",
      interaction_id: "scope:tool:1:1",
      turn: 1,
      tool_name: "read_note",
      output: "内容摘要",
      duration_ms: 42,
    });

    expect(runs[0].plannerModelCalls).toBe(1);
    expect(runs[0].usage).toMatchObject({ modelCalls: 2, toolCalls: 1 });
    expect(runs[0].stages[0].interactions).toEqual([
      expect.objectContaining({
        id: "scope:model:1",
        kind: "model",
        status: "completed",
        durationMs: 1250,
        summary: "本轮计划调用工具：read_note。",
      }),
      expect.objectContaining({
        id: "scope:tool:1:1",
        kind: "tool",
        status: "completed",
        input: { path: "a.md" },
        output: "内容摘要",
      }),
    ]);
  });

  it("streams thought deltas onto the current model round", () => {
    let runs = applyDeepAnalysisEvent([], {
      type: "deep_analysis_plan",
      run_id: "da-thought",
      stages: [{ id: "scope", title: "界定边界", depends_on: [] }],
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_stage_start",
      run_id: "da-thought",
      stage_id: "scope",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_model_start",
      run_id: "da-thought",
      stage_id: "scope",
      interaction_id: "scope:model:5",
      turn: 5,
      model_call_index: 7,
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_thought",
      run_id: "da-thought",
      stage_id: "scope",
      interaction_id: "scope:model:5",
      content: "先核对 vault 里的公开可信度数据",
    });
    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_thought",
      run_id: "da-thought",
      stage_id: "scope",
      interaction_id: "scope:model:5",
      content: "，再写入提交 JSON。",
    });

    expect(runs[0].stages[0].interactions?.[0]).toMatchObject({
      id: "scope:model:5",
      kind: "model",
      status: "running",
      thought: "先核对 vault 里的公开可信度数据，再写入提交 JSON。",
    });
  });

  it("extracts supportingLenses, stage lensRequirements and final lensOutputs", () => {
    let runs = applyDeepAnalysisEvent([], {
      type: "deep_analysis_start",
      run_id: "da-lens-stream",
      method: "critical_thinking",
      method_display_name: "批判性思维",
      supporting_lenses: ["steelman", "premortem"],
    });

    expect(runs[0].supportingLenses).toEqual(["steelman", "premortem"]);

    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_plan",
      run_id: "da-lens-stream",
      supporting_lenses: ["steelman", "premortem"],
      stages: [
        {
          id: "audit",
          title: "审查论点",
          strategy: "sequential_analysis",
          lens_requirements: [
            { lens_id: "steelman", hook: "claim_review", instructions: "钢人化" },
            { lens_id: "premortem", hook: "risk_review", instructions: "失败预演" },
          ],
        },
      ],
    });

    expect(runs[0].stages[0].lensRequirements).toEqual([
      { lens_id: "steelman", hook: "claim_review", instructions: "钢人化" },
      { lens_id: "premortem", hook: "risk_review", instructions: "失败预演" },
    ]);

    runs = applyDeepAnalysisEvent(runs, {
      type: "deep_analysis_complete",
      run_id: "da-lens-stream",
      summary: "分析结论",
      supporting_lenses: ["steelman", "premortem"],
      lens_outputs: {
        steelman: {
          strongest_interpretation: "局部有效",
          key_counterexamples: ["反例1"],
          conclusion_adjustment_space: "范围修正",
        },
        premortem: {
          failure_scenarios: ["级联雪崩"],
          hidden_triggers: ["隐蔽诱因1"],
          preventive_safeguards: ["熔断机制"],
        },
      },
    });

    expect(runs[0].status).toBe("completed");
    expect(runs[0].lensOutputs?.steelman).toMatchObject({
      strongest_interpretation: "局部有效",
    });
    expect(runs[0].lensOutputs?.premortem).toMatchObject({
      failure_scenarios: ["级联雪崩"],
    });
  });
});
