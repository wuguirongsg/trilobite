import { useI18n } from "../../i18n";
import type {
  DeepAnalysisInteraction,
  DeepAnalysisRun,
  DeepAnalysisStage,
} from "./types";

/** 纯 reducer 没有 React 作用域，取当前 locale 的 t（随语言切换实时生效）。 */
const t = () => useI18n.getState().t;

type SseLikeEvent = Record<string, unknown>;

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function numberValue(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function recordValue(value: unknown): Record<string, unknown> | undefined {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : undefined;
}

function stageFromPlan(value: unknown): DeepAnalysisStage | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as Record<string, unknown>;
  if (typeof raw.id !== "string" || typeof raw.title !== "string") return null;
  const lensRequirements = Array.isArray(raw.lens_requirements)
    ? (raw.lens_requirements as Array<Record<string, unknown>>)
        .map((req) => ({
          lens_id: String(req.lens_id ?? ""),
          hook: String(req.hook ?? ""),
          instructions: String(req.instructions ?? ""),
        }))
        .filter((req) => Boolean(req.lens_id))
    : undefined;
  return {
    id: raw.id,
    title: raw.title,
    strategy: typeof raw.strategy === "string" ? raw.strategy : undefined,
    dependsOn: strings(raw.depends_on),
    lensRequirements,
    status: "pending",
  };
}

const MAX_THOUGHT_CHARS = 12000;
const TERMINAL_STAGE_STATUS = new Set(["completed", "error"]);

function appendThought(previous: string | undefined, delta: string): string {
  const next = `${previous ?? ""}${delta}`;
  return next.length > MAX_THOUGHT_CHARS ? next.slice(-MAX_THOUGHT_CHARS) : next;
}

function updateStage(
  run: DeepAnalysisRun,
  stageId: string,
  update: Partial<DeepAnalysisStage>,
): DeepAnalysisRun {
  const index = run.stages.findIndex((stage) => stage.id === stageId);
  if (index < 0) {
    return {
      ...run,
      stages: [
        ...run.stages,
        { id: stageId, title: stageId, status: "pending", ...update },
      ],
    };
  }
  const current = run.stages[index];
  if (
    TERMINAL_STAGE_STATUS.has(current.status) &&
    (update.status === "running" || update.status === "pending")
  ) {
    return run;
  }
  const stages = [...run.stages];
  stages[index] = { ...current, ...update };
  return { ...run, stages };
}

function upsertInteraction(
  run: DeepAnalysisRun,
  stageId: string,
  interaction: DeepAnalysisInteraction,
): { run: DeepAnalysisRun; inserted: boolean } {
  const stage = run.stages.find((item) => item.id === stageId);
  const interactions = stage?.interactions ?? [];
  const index = interactions.findIndex((item) => item.id === interaction.id);
  if (index < 0) {
    return {
      run: updateStage(run, stageId, { interactions: [...interactions, interaction] }),
      inserted: true,
    };
  }
  const next = [...interactions];
  next[index] = { ...next[index], ...interaction };
  return {
    run: updateStage(run, stageId, { interactions: next }),
    inserted: false,
  };
}

function withUsageIncrement(
  run: DeepAnalysisRun,
  field: "modelCalls" | "toolCalls",
  increment: boolean,
): DeepAnalysisRun {
  if (!increment) return run;
  return {
    ...run,
    usage: {
      ...run.usage,
      [field]: (run.usage?.[field] ?? 0) + 1,
    },
  };
}

function settleRunningInteractions(
  stages: DeepAnalysisStage[],
  status: "error" | "cancelled",
  error?: string,
): DeepAnalysisStage[] {
  return stages.map((stage) => ({
    ...stage,
    interactions: stage.interactions?.map((interaction) => (
      interaction.status === "running"
        ? { ...interaction, status, error: error ?? interaction.error }
        : interaction
    )),
  }));
}

function mergePlanStages(
  previous: DeepAnalysisStage[],
  incoming: DeepAnalysisStage[],
): DeepAnalysisStage[] {
  return incoming.map((stage) => {
    const existing = previous.find((item) => item.id === stage.id);
    if (!existing || existing.status === "pending") return stage;
    return { ...stage, ...existing, title: stage.title };
  });
}

export function applyDeepAnalysisEvent(
  previous: DeepAnalysisRun[],
  event: SseLikeEvent,
): DeepAnalysisRun[] {
  const runId = typeof event.run_id === "string" ? event.run_id : "";
  if (!runId) return previous;
  const type = String(event.type ?? "");
  const existingIndex = previous.findIndex((run) => run.runId === runId);
  const base: DeepAnalysisRun = existingIndex >= 0
    ? previous[existingIndex]
    : {
        runId,
        parentRunId: typeof event.parent_run_id === "string" ? event.parent_run_id : undefined,
        method: typeof event.method === "string" ? event.method : "systems_thinking",
        methodDisplayName: typeof event.method_display_name === "string"
          ? event.method_display_name
          : undefined,
        supportingLenses: strings(event.supporting_lenses),
        status: "planning",
        stages: [],
      };

  let next = base;
  if (type === "deep_analysis_start") {
    next = {
      ...base,
      status: "planning",
      supportingLenses: strings(event.supporting_lenses) ?? base.supportingLenses,
    };
  } else if (type === "deep_analysis_plan") {
    const planned = Array.isArray(event.stages)
      ? event.stages.map(stageFromPlan).filter((stage): stage is DeepAnalysisStage => stage !== null)
      : [];
    const plannerModelCalls = numberValue(event.model_calls_used);
    next = {
      ...base,
      status: "running",
      supportingLenses: strings(event.supporting_lenses) ?? base.supportingLenses,
      selectionReason: typeof event.selection_reason === "string" ? event.selection_reason : undefined,
      stages: planned.length > 0 ? mergePlanStages(base.stages, planned) : base.stages,
      plannerModelCalls,
      usage: plannerModelCalls === undefined
        ? base.usage
        : { ...base.usage, modelCalls: plannerModelCalls },
    };
  } else if (type === "deep_analysis_thought") {
    const delta = typeof event.content === "string" ? event.content : "";
    if (delta) {
      const stageId = String(event.stage_id ?? "");
      if (!stageId) {
        next = { ...base, planningThought: appendThought(base.planningThought, delta) };
      } else {
        const existing = base.stages.find((stage) => stage.id === stageId);
        const interactionId = typeof event.interaction_id === "string" ? event.interaction_id : "";
        const target = interactionId
          ? existing?.interactions?.find((item) => item.id === interactionId)
          : [...(existing?.interactions ?? [])].reverse().find(
              (item) => item.kind === "model" && item.status === "running",
            );
        if (target) {
          next = upsertInteraction(base, stageId, {
            ...target,
            thought: appendThought(target.thought, delta),
          }).run;
        } else {
          next = updateStage(base, stageId, { thought: appendThought(existing?.thought, delta) });
        }
      }
    }
  } else if (type === "deep_analysis_stage_start") {
    const stageId = String(event.stage_id ?? "");
    if (stageId) next = updateStage(base, stageId, { status: "running" });
  } else if (type === "deep_analysis_model_start") {
    const stageId = String(event.stage_id ?? "");
    if (stageId) {
      const interactionId = typeof event.interaction_id === "string"
        ? event.interaction_id
        : `${stageId}:model:${String(event.turn ?? "")}`;
      const result = upsertInteraction(base, stageId, {
        id: interactionId,
        kind: "model",
        status: "running",
        turn: numberValue(event.turn),
        modelCallIndex: numberValue(event.model_call_index),
      });
      next = withUsageIncrement(result.run, "modelCalls", result.inserted);
    }
  } else if (type === "deep_analysis_model_complete" || type === "deep_analysis_model_error") {
    const stageId = String(event.stage_id ?? "");
    if (stageId) {
      const interactionId = typeof event.interaction_id === "string"
        ? event.interaction_id
        : `${stageId}:model:${String(event.turn ?? "")}`;
      next = upsertInteraction(base, stageId, {
        id: interactionId,
        kind: "model",
        status: type === "deep_analysis_model_complete" ? "completed" : "error",
        turn: numberValue(event.turn),
        modelCallIndex: numberValue(event.model_call_index),
        durationMs: numberValue(event.duration_ms),
        summary: typeof event.summary === "string" ? event.summary : undefined,
        error: typeof event.error_summary === "string" ? event.error_summary : undefined,
      }).run;
    }
  } else if (type === "deep_analysis_evidence_needed") {
    const stageId = String(event.stage_id ?? "");
    if (stageId) {
      const interactionId = typeof event.interaction_id === "string"
        ? event.interaction_id
        : `${stageId}:tool:${String(event.turn ?? "")}:${String(event.tool_name ?? "")}`;
      const result = upsertInteraction(base, stageId, {
        id: interactionId,
        kind: "tool",
        status: "running",
        turn: numberValue(event.turn),
        toolName: typeof event.tool_name === "string" ? event.tool_name : t()("agent.deep.tool_call"),
        input: recordValue(event.input),
      });
      next = withUsageIncrement(result.run, "toolCalls", result.inserted);
    }
  } else if (type === "deep_analysis_evidence_complete" || type === "deep_analysis_evidence_error") {
    const stageId = String(event.stage_id ?? "");
    if (stageId) {
      const interactionId = typeof event.interaction_id === "string"
        ? event.interaction_id
        : `${stageId}:tool:${String(event.turn ?? "")}:${String(event.tool_name ?? "")}`;
      next = upsertInteraction(base, stageId, {
        id: interactionId,
        kind: "tool",
        status: type === "deep_analysis_evidence_complete" ? "completed" : "error",
        turn: numberValue(event.turn),
        toolName: typeof event.tool_name === "string" ? event.tool_name : t()("agent.deep.tool_call"),
        output: typeof event.output === "string" ? event.output : undefined,
        durationMs: numberValue(event.duration_ms),
        error: typeof event.error_summary === "string"
          ? event.error_summary
          : typeof event.reason === "string" ? event.reason : undefined,
      }).run;
    }
  } else if (type === "deep_analysis_stage_complete") {
    const stageId = String(event.stage_id ?? "");
    if (stageId) {
      next = updateStage(base, stageId, {
        status: "completed",
        summary: typeof event.summary === "string" ? event.summary : undefined,
        evidenceRefs: strings(event.evidence_refs),
        assumptions: strings(event.assumptions),
        unknowns: strings(event.unknowns),
      });
    }
  } else if (type === "deep_analysis_stage_error") {
    const stageId = String(event.stage_id ?? "");
    if (stageId) {
      next = updateStage(base, stageId, {
        status: "error",
        error: typeof event.error_summary === "string"
          ? event.error_summary
          : String(event.reason ?? t()("agent.deep.stage_failed")),
      });
    }
  } else if (type === "deep_analysis_complete") {
    const status = event.status === "partial" ? "partial" : "completed";
    const usage = event.usage && typeof event.usage === "object"
      ? event.usage as Record<string, unknown>
      : {};
    const lensOutputs = event.lens_outputs && typeof event.lens_outputs === "object"
      ? (event.lens_outputs as Record<string, unknown>)
      : base.lensOutputs;
    next = {
      ...base,
      status,
      summary: typeof event.summary === "string" ? event.summary : undefined,
      stopReason: typeof event.stop_reason === "string" ? event.stop_reason : undefined,
      unresolvedQuestions: strings(event.unresolved_questions),
      supportingLenses: strings(event.supporting_lenses) ?? base.supportingLenses,
      lensOutputs,
      usage: {
        modelCalls: numberValue(usage.model_calls) ?? base.usage?.modelCalls,
        toolCalls: numberValue(usage.tool_calls) ?? base.usage?.toolCalls,
        elapsedSeconds: numberValue(usage.elapsed_seconds) ?? base.usage?.elapsedSeconds,
      },
    };
  } else if (type === "deep_analysis_cancelled") {
    next = {
      ...base,
      status: "cancelled",
      stages: settleRunningInteractions(base.stages, "cancelled", t()("agent.deep.analysis_cancelled")),
    };
  } else if (type === "deep_analysis_error") {
    const error = typeof event.error === "string" ? event.error : t()("agent.deep.failed");
    next = {
      ...base,
      status: "error",
      error,
      stages: settleRunningInteractions(base.stages.map((stage) => (
        stage.status === "running"
          ? { ...stage, status: "error", error }
          : stage
      )), "error", error),
    };
  }

  const result = [...previous];
  if (existingIndex >= 0) result[existingIndex] = next;
  else result.push(next);
  return result;
}
