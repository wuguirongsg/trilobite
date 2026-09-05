import {
  AlertTriangle,
  Bot,
  BrainCircuit,
  CheckCircle2,
  ChevronDown,
  Circle,
  LoaderCircle,
  Wrench,
  XCircle,
} from "lucide-react";
import { useEffect, useRef } from "react";
import type {
  DeepAnalysisInteraction,
  DeepAnalysisRun,
  DeepAnalysisStage,
} from "./types";

function stageIcon(stage: DeepAnalysisStage) {
  if (stage.status === "completed") return <CheckCircle2 size={14} className="text-emerald-600" />;
  if (stage.status === "running") return <LoaderCircle size={14} className="animate-spin text-primary" />;
  if (stage.status === "error") return <XCircle size={14} className="text-error" />;
  return <Circle size={14} className="text-on-surface-variant/35" />;
}

function statusLabel(run: DeepAnalysisRun): string {
  if (run.status === "planning") return "正在生成计划";
  if (run.status === "running") return "分析中";
  if (run.status === "completed") return "已完成";
  if (run.status === "partial") return "部分完成";
  if (run.status === "cancelled") return "已取消";
  return "执行失败";
}

function formatDuration(durationMs: number | undefined): string {
  if (durationMs === undefined) return "";
  return durationMs < 1000 ? `${Math.round(durationMs)}ms` : `${(durationMs / 1000).toFixed(1)}s`;
}

function interactionIcon(interaction: DeepAnalysisInteraction) {
  if (interaction.status === "running") {
    return <LoaderCircle size={12} className="animate-spin text-primary" />;
  }
  if (interaction.status === "error") return <XCircle size={12} className="text-error" />;
  if (interaction.status === "cancelled") {
    return <XCircle size={12} className="text-on-surface-variant/45" />;
  }
  return <CheckCircle2 size={12} className="text-emerald-600" />;
}

// Persisted cards created before method presentation metadata was introduced
// only contain the stable id. Keep their existing systems-thinking label while
// all new methods are rendered from backend registry metadata.
function methodDisplayName(run: DeepAnalysisRun): string {
  if (run.methodDisplayName) return run.methodDisplayName;
  if (run.method === "systems_thinking") return "系统思考";
  if (run.method === "first_principles") return "第一性原理";
  if (run.method === "critical_thinking") return "批判性思维";
  return run.method;
}

function lensDisplayName(lensId: string): string {
  if (lensId === "steelman") return "钢人化";
  if (lensId === "premortem") return "失败预演";
  return lensId;
}

function ThoughtStream({ thought, streaming }: { thought: string; streaming?: boolean }) {
  const ref = useRef<HTMLPreElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.scrollTop = ref.current.scrollHeight;
  }, [thought]);
  if (!thought && !streaming) return null;
  return (
    <div className="ml-5 mt-1 border-l border-outline-variant/20 pl-2">
      <div className="mb-0.5 text-[10px] text-on-surface-variant/45">
        {streaming ? "正在思考" : "思考过程"}
      </div>
      {thought ? (
        <pre
          ref={ref}
          className="max-h-40 overflow-y-auto whitespace-pre-wrap text-[10px] leading-relaxed text-on-surface-variant/70"
        >
          {thought}
        </pre>
      ) : (
        <p className="text-[10px] text-on-surface-variant/40">等待模型输出思考…</p>
      )}
    </div>
  );
}

function InteractionRow({ interaction }: { interaction: DeepAnalysisInteraction }) {
  const label = interaction.kind === "model"
    ? `第 ${interaction.turn ?? "?"} 轮模型分析`
    : interaction.toolName ?? "工具调用";
  const hasToolDetails = interaction.input || interaction.output || interaction.error;
  const showThought = interaction.kind === "model"
    && (Boolean(interaction.thought) || interaction.status === "running");

  return (
    <div className="rounded-md border border-outline-variant/15 bg-surface-container-lowest/65 px-2 py-1.5">
      <div className="flex items-center gap-1.5 text-[10px] text-on-surface-variant/65">
        {interaction.kind === "model"
          ? <Bot size={12} className="text-primary/75" />
          : <Wrench size={12} className="text-primary/75" />}
        <span className="shrink-0">{interactionIcon(interaction)}</span>
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {interaction.modelCallIndex !== undefined && (
          <span className="shrink-0 text-on-surface-variant/40">#{interaction.modelCallIndex}</span>
        )}
        {interaction.durationMs !== undefined && (
          <span className="shrink-0 text-on-surface-variant/40">
            {formatDuration(interaction.durationMs)}
          </span>
        )}
      </div>
      {showThought && (
        <ThoughtStream
          thought={interaction.thought ?? ""}
          streaming={interaction.status === "running"}
        />
      )}
      {interaction.kind === "model" && (interaction.summary || interaction.error) && (
        <div className="ml-5 mt-1 border-l border-outline-variant/20 pl-2 text-[10px] leading-relaxed text-on-surface-variant/70">
          {interaction.summary && <p>{interaction.summary}</p>}
          {interaction.error && <p className="text-error">{interaction.error}</p>}
        </div>
      )}
      {hasToolDetails && interaction.kind === "tool" && (
        <details className="group/interaction mt-1">
          <summary className="flex cursor-pointer list-none items-center gap-1 pl-5 text-[10px] text-on-surface-variant/45 [&::-webkit-details-marker]:hidden">
            查看交互
            <ChevronDown size={10} className="transition-transform group-open/interaction:rotate-180" />
          </summary>
          <div className="ml-5 mt-1.5 space-y-1.5 border-l border-outline-variant/20 pl-2 text-[10px] leading-relaxed">
            {interaction.input && (
              <div>
                <span className="text-on-surface-variant/45">输入</span>
                <pre className="mt-0.5 max-h-28 overflow-auto whitespace-pre-wrap break-all text-on-surface-variant/70">
                  {JSON.stringify(interaction.input, null, 2)}
                </pre>
              </div>
            )}
            {interaction.output && (
              <div>
                <span className="text-on-surface-variant/45">输出摘要</span>
                <pre className="mt-0.5 max-h-32 overflow-auto whitespace-pre-wrap break-words text-on-surface-variant/70">
                  {interaction.output}
                </pre>
              </div>
            )}
            {interaction.error && <p className="text-error">{interaction.error}</p>}
          </div>
        </details>
      )}
    </div>
  );
}

export function DeepAnalysisCard({ run }: { run: DeepAnalysisRun }) {
  const completed = run.stages.filter((stage) => stage.status === "completed").length;
  const isWarning = run.status === "partial" || run.status === "error" || run.status === "cancelled";

  return (
    <details
      open={run.status === "planning" || run.status === "running"}
      className="group w-full overflow-hidden rounded-xl border border-primary/20 bg-primary/[0.035]"
    >
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2.5 hover:bg-primary/[0.05] [&::-webkit-details-marker]:hidden">
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <BrainCircuit size={16} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-xs font-semibold text-on-surface">
            {run.supportingLenses && run.supportingLenses.length > 0
              ? `深度分析 · 主方法：${methodDisplayName(run)}`
              : `深度分析 · ${methodDisplayName(run)}`}
            {run.supportingLenses && run.supportingLenses.length > 0 && (
              <span className="ml-2 font-normal text-primary/85">
                辅助视角：{run.supportingLenses.map(lensDisplayName).join("、")}
              </span>
            )}
          </span>
          <span className={`block text-2xs ${isWarning ? "text-amber-700" : "text-on-surface-variant/65"}`}>
            {statusLabel(run)}{run.stages.length > 0 ? ` · ${completed}/${run.stages.length}` : ""}
            {run.usage?.modelCalls !== undefined ? ` · ${run.usage.modelCalls} 模型` : ""}
            {run.usage?.toolCalls !== undefined ? ` · ${run.usage.toolCalls} 工具` : ""}
          </span>
        </span>
        {isWarning && <AlertTriangle size={14} className="text-amber-600" />}
        <ChevronDown size={14} className="text-on-surface-variant/45 transition-transform group-open:rotate-180" />
      </summary>

      <div className="border-t border-primary/10 px-3 py-3">
        {run.selectionReason && (
          <p className="mb-3 text-2xs leading-relaxed text-on-surface-variant/75">
            {run.selectionReason}
          </p>
        )}

        {run.planningThought && (run.status === "planning" || run.stages.length === 0) && (
          <pre className="mb-3 max-h-40 overflow-y-auto whitespace-pre-wrap text-2xs leading-relaxed text-on-surface-variant/70">
            {run.planningThought}
          </pre>
        )}

        {run.plannerModelCalls !== undefined && (
          <div className="mb-2 flex items-center gap-1.5 rounded-lg bg-surface-container-lowest/55 px-2.5 py-1.5 text-[10px] text-on-surface-variant/60">
            <Bot size={12} className="text-primary/75" />
            <CheckCircle2 size={12} className="text-emerald-600" />
            <span className="flex-1">生成分析计划</span>
            <span>{run.plannerModelCalls} 次模型调用</span>
          </div>
        )}

        <div className="space-y-2">
          {run.stages.map((stage) => (
            <div key={stage.id} className="rounded-lg bg-surface-container-lowest/75 px-2.5 py-2">
              <div className="flex items-start gap-2">
                <span className="mt-0.5 shrink-0">{stageIcon(stage)}</span>
                <span className="min-w-0 flex-1 text-xs text-on-surface flex items-center gap-1.5 flex-wrap">
                  <span>{stage.title}</span>
                  {stage.lensRequirements?.map((req) => (
                    <span
                      key={req.lens_id}
                      className="rounded bg-primary/10 px-1 py-0.5 text-[9px] font-medium text-primary"
                    >
                      +{lensDisplayName(req.lens_id)}
                    </span>
                  ))}
                </span>
              </div>
              {stage.status === "running" && stage.thought && (
                <pre className="ml-5 mt-2 max-h-40 overflow-y-auto whitespace-pre-wrap text-2xs leading-relaxed text-on-surface-variant/70">
                  {stage.thought}
                </pre>
              )}
              {(stage.summary || stage.error || stage.assumptions?.length || stage.unknowns?.length || stage.interactions?.length || (stage.status !== "running" && stage.thought)) && (
                <details open={stage.status === "running"} className="group/stage mt-1">
                  <summary className="ml-5 flex cursor-pointer list-none items-center gap-1 text-2xs text-on-surface-variant/45 [&::-webkit-details-marker]:hidden">
                    查看详情
                    <ChevronDown size={12} className="transition-transform group-open/stage:rotate-180" />
                  </summary>
                  <div className="ml-5 mt-2 space-y-2 border-l border-outline-variant/20 pl-3 text-2xs leading-relaxed text-on-surface-variant/75">
                    {stage.interactions && stage.interactions.length > 0 && (
                      <div className="space-y-1.5">
                        <div className="text-[10px] font-medium text-on-surface-variant/55">
                          执行过程 · {stage.interactions.filter((item) => item.kind === "model").length} 次模型 · {stage.interactions.filter((item) => item.kind === "tool").length} 次工具
                        </div>
                        {stage.interactions.map((interaction) => (
                          <InteractionRow key={interaction.id} interaction={interaction} />
                        ))}
                      </div>
                    )}
                    {stage.status !== "running" && stage.thought && (
                      <pre className="max-h-32 overflow-y-auto whitespace-pre-wrap text-on-surface-variant/70">
                        {stage.thought}
                      </pre>
                    )}
                    {stage.summary && <p>{stage.summary}</p>}
                    {stage.error && <p className="text-error">{stage.error}</p>}
                    {stage.assumptions && stage.assumptions.length > 0 && (
                      <div><span className="font-medium">假设：</span>{stage.assumptions.join("；")}</div>
                    )}
                    {stage.unknowns && stage.unknowns.length > 0 && (
                      <div><span className="font-medium">未知项：</span>{stage.unknowns.join("；")}</div>
                    )}
                  </div>
                </details>
              )}
            </div>
          ))}
        </div>

        {run.summary && (
          <div className="mt-3 rounded-lg bg-surface-container/70 px-3 py-2 text-xs leading-relaxed text-on-surface">
            {run.summary}
          </div>
        )}

        {run.lensOutputs && Object.keys(run.lensOutputs).length > 0 && (
          <div className="mt-3 space-y-2 border-t border-primary/15 pt-2.5">
            <div className="text-2xs font-semibold text-primary">
              辅助视角输出
            </div>
            {Object.entries(run.lensOutputs).map(([lensId, raw]) => {
              const data = (raw && typeof raw === "object" ? raw : {}) as Record<string, any>;
              return (
                <div
                  key={lensId}
                  className="rounded-lg border border-primary/15 bg-surface-container-lowest/85 p-2.5 text-2xs space-y-1.5"
                >
                  <div className="flex items-center gap-1.5 font-semibold text-on-surface">
                    <span className="inline-block h-1.5 w-1.5 rounded-full bg-primary" />
                    {lensDisplayName(lensId)}视角
                  </div>
                  {lensId === "steelman" && (
                    <div className="space-y-1 pl-3 text-on-surface-variant/85">
                      {data.strongest_interpretation && (
                        <p><span className="font-medium text-on-surface">最强合理解释：</span>{data.strongest_interpretation}</p>
                      )}
                      {Array.isArray(data.key_counterexamples) && data.key_counterexamples.length > 0 && (
                        <p><span className="font-medium text-on-surface">关键反例：</span>{data.key_counterexamples.join("；")}</p>
                      )}
                      {data.conclusion_adjustment_space && (
                        <p><span className="font-medium text-on-surface">结论调整空间：</span>{data.conclusion_adjustment_space}</p>
                      )}
                    </div>
                  )}
                  {lensId === "premortem" && (
                    <div className="space-y-1 pl-3 text-on-surface-variant/85">
                      {Array.isArray(data.failure_scenarios) && data.failure_scenarios.length > 0 && (
                        <p><span className="font-medium text-on-surface">失败情景：</span>{data.failure_scenarios.join("；")}</p>
                      )}
                      {Array.isArray(data.hidden_triggers) && data.hidden_triggers.length > 0 && (
                        <p><span className="font-medium text-on-surface">隐蔽诱因：</span>{data.hidden_triggers.join("；")}</p>
                      )}
                      {Array.isArray(data.preventive_safeguards) && data.preventive_safeguards.length > 0 && (
                        <p><span className="font-medium text-on-surface">预防熔断动作：</span>{data.preventive_safeguards.join("；")}</p>
                      )}
                    </div>
                  )}
                  {lensId !== "steelman" && lensId !== "premortem" && (
                    <pre className="whitespace-pre-wrap pl-3 font-sans text-on-surface-variant/75">
                      {JSON.stringify(data, null, 2)}
                    </pre>
                  )}
                </div>
              );
            })}
          </div>
        )}
        {(run.error || run.stopReason) && (
          <div className="mt-2 text-2xs text-amber-700">
            {run.error || `停止原因：${run.stopReason}`}
          </div>
        )}
        {run.usage && (
          <div className="mt-2 text-right text-[10px] text-on-surface-variant/40">
            {run.usage.elapsedSeconds !== undefined ? `${run.usage.elapsedSeconds.toFixed(1)}s` : ""}
            {run.usage.modelCalls !== undefined ? `${run.usage.elapsedSeconds !== undefined ? " · " : ""}${run.usage.modelCalls} 次模型调用` : ""}
            {run.usage.toolCalls !== undefined ? ` · ${run.usage.toolCalls} 次工具交互` : ""}
          </div>
        )}
      </div>
    </details>
  );
}
