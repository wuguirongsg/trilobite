import { CheckCircle2, Circle, Loader2, PauseCircle, PlayCircle, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import {
  createAgentPlan,
  listAgentPlans,
  loadAgentPlan,
  runAgentPlanStep,
  updateAgentPlanStepStatus,
  type PlanListItem,
  type PlanMode,
  type PlanRun,
  type PlanStepStatus,
} from "../../lib/agentPlans";

const MODE_OPTIONS: Array<{ value: PlanMode; label: string }> = [
  { value: "mixed", label: "混合" },
  { value: "research", label: "研究" },
  { value: "plan", label: "规划" },
  { value: "write", label: "写作" },
  { value: "review", label: "审阅" },
];

const STEP_STATUS_OPTIONS: Array<{ value: PlanStepStatus; label: string }> = [
  { value: "pending", label: "待开始" },
  { value: "in_progress", label: "进行中" },
  { value: "waiting_review", label: "待审阅" },
  { value: "completed", label: "已完成" },
  { value: "blocked", label: "阻塞" },
  { value: "cancelled", label: "已取消" },
];

const STEP_STATUS_STYLE: Record<PlanStepStatus, string> = {
  pending: "bg-surface-container text-on-surface-variant",
  in_progress: "bg-primary/10 text-primary",
  waiting_review: "bg-tertiary/15 text-tertiary",
  completed: "bg-primary/15 text-primary",
  blocked: "bg-error/10 text-error",
  cancelled: "bg-on-surface-variant/10 text-on-surface-variant",
};

function statusLabel(status: PlanStepStatus): string {
  return STEP_STATUS_OPTIONS.find((item) => item.value === status)?.label ?? status;
}

function StepIcon({ status }: { status: PlanStepStatus }) {
  if (status === "completed") return <CheckCircle2 size={14} className="text-primary" />;
  if (status === "in_progress") return <PlayCircle size={14} className="text-primary" />;
  if (status === "waiting_review") return <PauseCircle size={14} className="text-tertiary" />;
  return <Circle size={14} className="text-on-surface-variant/35" />;
}

export function PlanModePanel({ variant = "panel" }: { variant?: "panel" | "page" }) {
  const [goal, setGoal] = useState("");
  const [mode, setMode] = useState<PlanMode>("mixed");
  const [plans, setPlans] = useState<PlanListItem[]>([]);
  const [activePlan, setActivePlan] = useState<PlanRun | null>(null);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [runningStepId, setRunningStepId] = useState<string | null>(null);
  const [stepOutput, setStepOutput] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const completedCount = useMemo(() => {
    return activePlan?.steps.filter((step) => step.status === "completed").length ?? 0;
  }, [activePlan]);

  async function refreshPlans(selectId?: string) {
    setLoading(true);
    setError(null);
    try {
      const items = await listAgentPlans();
      setPlans(items);
      const targetId = selectId ?? activePlan?.id ?? items[0]?.id;
      if (targetId) {
        setActivePlan(await loadAgentPlan(targetId));
      } else {
        setActivePlan(null);
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refreshPlans();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleCreatePlan() {
    const trimmed = goal.trim();
    if (!trimmed || creating) return;
    setCreating(true);
    setError(null);
    try {
      const plan = await createAgentPlan({ goal: trimmed, mode });
      setGoal("");
      await refreshPlans(plan.id);
    } catch (e) {
      setError(String(e));
    } finally {
      setCreating(false);
    }
  }

  async function handleSelectPlan(planId: string) {
    setLoading(true);
    setError(null);
    try {
      setActivePlan(await loadAgentPlan(planId));
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }

  async function handleStepStatus(stepId: string, status: PlanStepStatus) {
    if (!activePlan) return;
    setError(null);
    try {
      const updated = await updateAgentPlanStepStatus(activePlan.id, stepId, status);
      setActivePlan(updated);
      setPlans((prev) =>
        prev.map((item) =>
          item.id === updated.id ? { ...item, status: updated.status, updated_at: updated.updated_at } : item,
        ),
      );
    } catch (e) {
      setError(String(e));
    }
  }

  async function handleRunStep(stepId: string) {
    if (!activePlan || runningStepId) return;
    setRunningStepId(stepId);
    setError(null);
    setStepOutput((prev) => ({ ...prev, [stepId]: "" }));
    try {
      await runAgentPlanStep(activePlan.id, stepId, "", async (event) => {
        if (event.type === "token") {
          const content = String(event.content ?? "");
          setStepOutput((prev) => ({ ...prev, [stepId]: (prev[stepId] ?? "") + content }));
        } else if (event.type === "error") {
          setError(String(event.message ?? "步骤执行失败"));
        } else if (event.type === "done") {
          const updated = await loadAgentPlan(activePlan.id);
          setActivePlan(updated);
          setPlans((prev) =>
            prev.map((item) =>
              item.id === updated.id ? { ...item, status: updated.status, updated_at: updated.updated_at } : item,
            ),
          );
        }
      });
    } catch (e) {
      setError(String(e));
    } finally {
      setRunningStepId(null);
    }
  }

  return (
    <div className={`h-full flex flex-col ${variant === "page" ? "bg-background" : "bg-surface-container-low"}`}>
      <div className="p-4 border-b border-outline-variant/15 space-y-3 flex-shrink-0">
        <div className="flex items-center justify-between gap-2">
          <div>
            <div className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/70">
              Plan Mode
            </div>
            <div className="mt-0.5 text-2xs text-on-surface-variant/45">
              先规划，再分步骤推进
            </div>
          </div>
          <button
            type="button"
            onClick={() => void refreshPlans()}
            disabled={loading}
            className="p-2 rounded-lg text-on-surface-variant/45 hover:text-primary hover:bg-surface-container transition-colors disabled:opacity-40"
            title="刷新计划"
          >
            {loading ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />}
          </button>
        </div>

        <div className="rounded-xl border border-outline-variant/25 bg-surface-container-lowest p-3 space-y-2">
          <textarea
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            rows={3}
            className="w-full resize-none bg-transparent text-sm text-on-surface placeholder:text-on-surface-variant/35 focus:outline-none leading-relaxed"
            placeholder="例如：规划一本关于本地优先知识库的书，并先写第一章细纲"
          />
          <div className="flex items-center gap-2">
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as PlanMode)}
              className="h-8 rounded-lg border border-outline-variant/25 bg-surface-container text-xs text-on-surface px-2 focus:outline-none focus:border-primary/45"
            >
              {MODE_OPTIONS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => void handleCreatePlan()}
              disabled={!goal.trim() || creating}
              className="h-8 flex-1 rounded-lg bg-primary text-on-primary text-xs font-medium hover:opacity-90 disabled:opacity-35 disabled:cursor-not-allowed transition-colors"
            >
              {creating ? "创建中..." : "创建计划"}
            </button>
          </div>
        </div>

        {error && (
          <div className="rounded-lg border border-error/20 bg-error/5 px-3 py-2 text-xs text-error">
            {error}
          </div>
        )}
      </div>

      <div className="flex-1 min-h-0 flex">
        <div className="w-[116px] border-r border-outline-variant/15 overflow-y-auto p-2 space-y-1">
          {plans.length === 0 && !loading ? (
            <div className="px-2 py-3 text-2xs text-on-surface-variant/40 leading-relaxed">
              暂无计划
            </div>
          ) : (
            plans.map((plan) => (
              <button
                key={plan.id}
                type="button"
                onClick={() => void handleSelectPlan(plan.id)}
                className={`w-full text-left rounded-lg px-2 py-2 transition-colors ${
                  activePlan?.id === plan.id
                    ? "bg-primary/10 text-primary"
                    : "text-on-surface-variant/65 hover:bg-surface-container hover:text-on-surface"
                }`}
              >
                <div className="text-xs font-medium truncate">{plan.title}</div>
                <div className="mt-0.5 text-2xs opacity-60 truncate">{plan.mode}</div>
              </button>
            ))
          )}
        </div>

        <div className="flex-1 min-w-0 overflow-y-auto p-4">
          {!activePlan ? (
            <div className="h-full flex items-center justify-center text-xs text-on-surface-variant/40 text-center leading-relaxed px-4">
              创建一个计划后，步骤会显示在这里。
            </div>
          ) : (
            <div className="space-y-4">
              <div>
                <h3 className="text-sm font-semibold text-on-surface leading-snug">
                  {activePlan.title}
                </h3>
                <p className="mt-1 text-xs text-on-surface-variant/60 leading-relaxed">
                  {activePlan.goal}
                </p>
                <div className="mt-2 flex items-center gap-2 text-2xs text-on-surface-variant/45">
                  <span>{MODE_OPTIONS.find((item) => item.value === activePlan.mode)?.label ?? activePlan.mode}</span>
                  <span>·</span>
                  <span>{completedCount}/{activePlan.steps.length} 完成</span>
                </div>
              </div>

              <div className="space-y-2">
                {activePlan.steps.map((step) => (
                  <div
                    key={step.id}
                    className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-3"
                  >
                    <div className="flex items-start gap-2">
                      <div className="mt-0.5 flex-shrink-0">
                        <StepIcon status={step.status} />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-start justify-between gap-2">
                          <div className="text-sm font-medium text-on-surface leading-snug">
                            {step.index}. {step.title}
                          </div>
                          <span className={`text-2xs px-2 py-0.5 rounded-full flex-shrink-0 ${STEP_STATUS_STYLE[step.status]}`}>
                            {statusLabel(step.status)}
                          </span>
                        </div>
                        <p className="mt-1 text-xs text-on-surface-variant/60 leading-relaxed">
                          {step.description}
                        </p>
                        {stepOutput[step.id] && (
                          <div className="mt-2 max-h-36 overflow-y-auto rounded-lg border border-outline-variant/15 bg-surface-container px-3 py-2 text-xs text-on-surface-variant/75 whitespace-pre-wrap leading-relaxed">
                            {stepOutput[step.id]}
                          </div>
                        )}
                        {step.artifact_refs.length > 0 && (
                          <div className="mt-2 text-2xs text-primary">
                            已生成 {step.artifact_refs.length} 个待审阅产物
                          </div>
                        )}
                        <div className="mt-2 flex items-center gap-2">
                          <select
                            value={step.status}
                            onChange={(e) => void handleStepStatus(step.id, e.target.value as PlanStepStatus)}
                            disabled={runningStepId === step.id}
                            className="h-8 min-w-0 flex-1 rounded-lg border border-outline-variant/20 bg-surface-container text-xs text-on-surface px-2 focus:outline-none focus:border-primary/45 disabled:opacity-50"
                          >
                            {STEP_STATUS_OPTIONS.map((item) => (
                              <option key={item.value} value={item.value}>
                                {item.label}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            onClick={() => void handleRunStep(step.id)}
                            disabled={!!runningStepId}
                            className="h-8 px-3 rounded-lg bg-primary text-on-primary text-xs font-medium hover:opacity-90 disabled:opacity-35 disabled:cursor-not-allowed transition-colors"
                          >
                            {runningStepId === step.id ? "运行中" : "运行"}
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>

              {activePlan.artifacts.length > 0 && (
                <div className="space-y-2">
                  <div className="text-xs font-semibold text-on-surface-variant/70">
                    待审阅产物
                  </div>
                  {activePlan.artifacts.slice().reverse().map((artifact) => (
                    <div
                      key={artifact.id}
                      className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="text-sm font-medium text-on-surface truncate">{artifact.title}</div>
                        <span className="text-2xs px-2 py-0.5 rounded-full bg-primary/10 text-primary">
                          {artifact.kind}
                        </span>
                      </div>
                      {typeof artifact.content.markdown === "string" && (
                        <div className="mt-2 max-h-32 overflow-y-auto text-xs text-on-surface-variant/65 whitespace-pre-wrap leading-relaxed">
                          {artifact.content.markdown}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
