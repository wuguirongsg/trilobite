import { CheckCircle2, Circle, ChevronDown, ChevronUp, Loader2, Play, PlayCircle, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../../lib/tauri";
import { resolveSidecarPort } from "../../lib/sidecar";
import {
  cancelAgentPlan,
  cancelAgentRun,
  loadAgentPlan,
  runAgentPlanFull,
  runAgentPlanStep,
  updateAgentPlanStepStatus,
  type PlanArtifact,
  type PlanRun,
  type PlanStep,
  type PlanStepStatus,
} from "../../lib/agentPlans";
import { AuthDialog } from "./AuthDialog";
import { loadConvMessages, saveConv } from "./convStorage";
import { ToolCallBlock } from "./ToolCallBlock";
import type { AuthRequest, Message } from "./types";
import { useAgentStore } from "../../stores/agentStore";
import { usePlanExecState, usePlanExecutionStore } from "../../stores/planExecutionStore";

/**
 * 计划执行完成后，把进度概要作为一条消息写回它所属的对话历史（若该计划绑定了 conversation_id）。
 *
 * 背景：/chat 跨轮次只保留纯文本内容，不含工具调用细节；「执行全部」走独立的
 * /plans/{id}/run 会话，执行过程完全不会进入对话历史。不写这条概要的话，用户执行完计划
 * 后在对话里追问（如"帮我把结果保存成笔记"），Agent 对刚才发生的事情一无所知，容易重新执行
 * 整个计划。这里只写简要进度和产物标题，不内联完整内容——需要时 Agent 自己调用
 * get_plan_artifacts 读取，避免把大段正文重复灌入历史。
 */
async function appendPlanSummaryToConversation(plan: PlanRun) {
  const convId = plan.conversation_id;
  if (!convId) return;

  const completed = plan.steps.filter((s) => s.status === "completed").length;
  const artifactLines = plan.artifacts.length
    ? plan.artifacts.map((a) => `- ${a.title}`).join("\n")
    : "（暂无产出）";
  const summary: Message = {
    role: "assistant",
    content: `[计划「${plan.title}」执行进度：${completed}/${plan.steps.length} 步骤已完成]\n产出：\n${artifactLines}\n（需要查看具体内容可调用 get_plan_artifacts）`,
  };

  const store = useAgentStore.getState();
  if (store.convId === convId) {
    const next = [...store.messages, summary];
    store.setMessages(next);
    await saveConv(convId, next, "对话");
  } else {
    const existing = await loadConvMessages(convId);
    await saveConv(convId, [...existing, summary], "对话");
  }
}

function StepIcon({ status, running }: { status: PlanStepStatus; running: boolean }) {
  if (running) return <Loader2 size={13} className="animate-spin text-primary flex-shrink-0 mt-0.5" />;
  if (status === "completed") return <CheckCircle2 size={13} className="text-primary flex-shrink-0 mt-0.5" />;
  if (status === "in_progress") return <PlayCircle size={13} className="text-primary flex-shrink-0 mt-0.5" />;
  return <Circle size={13} className="text-on-surface-variant/30 flex-shrink-0 mt-0.5" />;
}

function StepRow({
  step,
  output,
  running,
  onRun,
  disableRun,
}: {
  step: PlanStep;
  output: string;
  running: boolean;
  onRun: (stepId: string) => void;
  disableRun: boolean;
}) {
  const canRun = !disableRun && (step.status === "pending" || step.status === "blocked");

  return (
    <div className="flex gap-2.5 py-2">
      <StepIcon status={step.status} running={running} />
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-2">
          <span
            className={`text-xs leading-snug ${
              step.status === "completed"
                ? "text-on-surface-variant/50 line-through"
                : "text-on-surface"
            }`}
          >
            {step.index}. {step.title}
          </span>
          {canRun && (
            <button
              type="button"
              onClick={() => onRun(step.id)}
              className="h-6 px-2 rounded-md bg-primary/10 text-primary text-2xs font-medium hover:bg-primary/20 transition-colors flex-shrink-0"
            >
              运行
            </button>
          )}
        </div>
        {step.description && step.status !== "completed" && (
          <p className="mt-0.5 text-2xs text-on-surface-variant/45 leading-snug">{step.description}</p>
        )}
        {output && (
          <div className="mt-1.5 max-h-32 overflow-y-auto rounded-lg bg-surface-container px-2.5 py-2 text-2xs text-on-surface-variant/70 whitespace-pre-wrap leading-relaxed">
            {output}
          </div>
        )}
      </div>
    </div>
  );
}

export function PlanCard({ planId }: { planId: string }) {
  const [plan, setPlan] = useState<PlanRun | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [authRequest, setAuthRequest] = useState<AuthRequest | null>(null);
  const [authPort, setAuthPort] = useState<number | null>(null);
  const activeRunRef = useRef<{ runId: string; controller: AbortController; stepId?: string } | null>(null);

  // 执行期间的实时状态（思考文本/工具调用/流式输出）存在全局 store 里而非本地 state，
  // 这样切换页面导致 AgentPanel 卸载重挂载时不会丢失正在进行的执行过程。
  const {
    runningStepId,
    runningAll,
    stepOutputs,
    liveToolCalls,
    liveThought,
    liveThoughtCollapsed,
    savedArtifactIds,
  } = usePlanExecState(planId);
  const updateExec = usePlanExecutionStore((s) => s.update);

  async function handleAuthRequired(event: { request_id?: unknown; name?: unknown; detail?: unknown }) {
    const port = await resolveSidecarPort();
    setAuthPort(port);
    setAuthRequest({
      requestId: String(event.request_id ?? ""),
      name: String(event.name ?? ""),
      detail: String(event.detail ?? ""),
    });
  }

  useEffect(() => {
    loadAgentPlan(planId)
      .then(setPlan)
      .catch((e) => setError(String(e)))
      .finally(() => setLoading(false));
  }, [planId]);

  // Agent 在对话中自主调用 create_plan/update_plan/mark_step_complete 等工具后，
  // 通过此事件通知已挂载的 PlanCard 重新拉取最新状态。
  useEffect(() => {
    function handlePlanUpdated(e: Event) {
      const detail = (e as CustomEvent<{ planId?: string }>).detail;
      if (detail?.planId !== planId) return;
      loadAgentPlan(planId)
        .then(setPlan)
        .catch(() => {
          // 刷新失败不影响当前已展示的内容
        });
    }
    window.addEventListener("inknote:plan-updated", handlePlanUpdated);
    return () => window.removeEventListener("inknote:plan-updated", handlePlanUpdated);
  }, [planId]);

  async function saveArtifactToNote(artifact: PlanArtifact) {
    const markdown = artifact?.content?.markdown;
    if (typeof markdown !== "string" || !markdown.trim()) return;
    try {
      await api.saveNote({
        id: "",
        target_folder: "Agent 产物",
        front_matter: {
          title: String(artifact.title),
          source_type: "manual",
          auto_generated: true,
          tags: ["agent", "draft"],
        },
        body: markdown,
      });
      updateExec(planId, (prev) => ({
        ...prev,
        savedArtifactIds: prev.savedArtifactIds.includes(String(artifact.id))
          ? prev.savedArtifactIds
          : [...prev.savedArtifactIds, String(artifact.id)],
      }));
    } catch {
      // 保存失败不阻断执行
    }
  }

  async function executeStep(planRun: PlanRun, stepId: string): Promise<boolean> {
    const controller = new AbortController();
    const runId = crypto.randomUUID();
    activeRunRef.current = { runId, controller, stepId };
    updateExec(planId, (prev) => ({
      ...prev,
      runningStepId: stepId,
      liveThought: "",
      liveThoughtCollapsed: false,
      stepOutputs: { ...prev.stepOutputs, [stepId]: "" },
    }));
    try {
      await runAgentPlanStep(planRun.id, stepId, "", async (event) => {
        if (event.type === "token") {
          const content = String(event.content ?? "");
          updateExec(planId, (prev) => ({
            ...prev,
            stepOutputs: { ...prev.stepOutputs, [stepId]: (prev.stepOutputs[stepId] ?? "") + content },
          }));
        } else if (event.type === "thought") {
          const content = String(event.content ?? "");
          updateExec(planId, (prev) => ({ ...prev, liveThought: prev.liveThought + content }));
        } else if (event.type === "auth_required") {
          await handleAuthRequired(event as Record<string, unknown>);
        } else if (event.type === "done") {
          const updated = await loadAgentPlan(planRun.id);
          setPlan(updated);
        }
      }, runId, controller.signal);
      return true;
    } catch (e) {
      if (!controller.signal.aborted) setError(String(e));
      return false;
    } finally {
      updateExec(planId, (prev) => ({ ...prev, runningStepId: null, liveThoughtCollapsed: true }));
      if (activeRunRef.current?.runId === runId) activeRunRef.current = null;
    }
  }

  function handleRun(stepId: string) {
    if (!plan || runningStepId || runningAll) return;
    void executeStep(plan, stepId);
  }

  async function handleCancelPlan() {
    if (!plan || runningStepId || runningAll) return;
    try {
      const updated = await cancelAgentPlan(plan.id);
      setPlan(updated);
    } catch (e) {
      setError(String(e));
    }
  }

  async function runAllSteps() {
    if (!plan || runningStepId || runningAll) return;
    const controller = new AbortController();
    const runId = crypto.randomUUID();
    let reviewHasIssue = false;
    activeRunRef.current = { runId, controller };
    updateExec(planId, (prev) => ({
      ...prev,
      runningAll: true,
      liveToolCalls: [],
      liveThought: "",
      liveThoughtCollapsed: false,
    }));
    try {
      await runAgentPlanFull(planId, async (event) => {
        if (event.type === "token" || event.type === "thought") {
          const content = String(event.content ?? "");
          updateExec(planId, (prev) => ({ ...prev, liveThought: prev.liveThought + content }));
        } else if (event.type === "tool_start") {
          const name = String(event.name ?? "");
          const input = (event.input as Record<string, unknown>) ?? {};
          updateExec(planId, (prev) => ({
            ...prev,
            liveToolCalls: [...prev.liveToolCalls, { name, input, status: "running" }],
          }));
        } else if (event.type === "tool_end") {
          const name = String(event.name ?? "");
          const output = String(event.output ?? "");
          updateExec(planId, (prev) => {
            const idx = [...prev.liveToolCalls].reverse().findIndex((tc) => tc.name === name && tc.status === "running");
            if (idx === -1) return prev;
            const realIdx = prev.liveToolCalls.length - 1 - idx;
            const next = [...prev.liveToolCalls];
            next[realIdx] = { ...next[realIdx], output, status: "done" };
            return { ...prev, liveToolCalls: next };
          });
        } else if (event.type === "step_done") {
          // 步骤完成 → 刷新 plan 状态（新产物一并带出）
          const updated = await loadAgentPlan(planId);
          setPlan(updated);
        } else if (event.type === "auth_required") {
          await handleAuthRequired(event as Record<string, unknown>);
        } else if (event.type === "reflection") {
          const content = String(event.content ?? "");
          if (content) {
            reviewHasIssue = reviewHasIssue || content.includes("任务复盘发现缺口");
            updateExec(planId, (prev) => ({
              ...prev,
              liveThought: `${prev.liveThought}${prev.liveThought ? "\n\n" : ""}${content}`,
              liveThoughtCollapsed: false,
            }));
          }
        } else if (event.type === "error") {
          setError(String(event.message ?? "执行出错"));
        }
      }, runId, controller.signal);
    } catch (e) {
      if (!controller.signal.aborted) setError(String(e));
    } finally {
      updateExec(planId, (prev) => ({
        ...prev,
        runningAll: false,
        liveThoughtCollapsed: reviewHasIssue ? false : true,
      }));
      try {
        const updated = await loadAgentPlan(planId);
        setPlan(updated);
        await appendPlanSummaryToConversation(updated);
      } catch {
        // ignore
      }
      if (activeRunRef.current?.runId === runId) activeRunRef.current = null;
    }
  }

  async function handleStopExecution() {
    const activeRun = activeRunRef.current;
    if (!plan || !activeRun) return;
    try {
      if (activeRun.stepId) {
        const updated = await updateAgentPlanStepStatus(plan.id, activeRun.stepId, "cancelled");
        setPlan(updated);
      } else {
        const updated = await cancelAgentPlan(plan.id);
        setPlan(updated);
      }
      await cancelAgentRun(activeRun.runId);
    } catch (e) {
      setError(String(e));
    } finally {
      activeRun.controller.abort();
    }
  }

  if (loading) {
    return (
      <div className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-3 flex items-center gap-2">
        <Loader2 size={13} className="animate-spin text-on-surface-variant/40" />
        <span className="text-xs text-on-surface-variant/50">生成计划中...</span>
      </div>
    );
  }

  if (error || !plan) {
    return (
      <div className="rounded-xl border border-error/20 bg-error/5 px-3 py-2 text-xs text-error">
        {error ?? "计划加载失败"}
      </div>
    );
  }

  const completedCount = plan.steps.filter((s) => s.status === "completed").length;
  const total = plan.steps.length;
  const pendingCount = plan.steps.filter((s) => s.status === "pending" || s.status === "blocked").length;
  const isCancelled = plan.status === "cancelled";
  const isBusy = !!runningStepId || runningAll;

  return (
    <div className={`rounded-xl border overflow-hidden w-full ${isCancelled ? "border-outline-variant/20 bg-surface-container-lowest" : "border-primary/20 bg-primary/5"}`}>
      {/* 计划头部 */}
      <div className="flex items-start gap-2 px-3 py-2.5">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className={`text-2xs font-bold uppercase tracking-widest ${isCancelled ? "text-on-surface-variant/40" : "text-primary/70"}`}>计划</span>
            <span className="text-2xs text-on-surface-variant/45">{completedCount}/{total} 完成</span>
            {isCancelled && (
              <span className="text-2xs px-1.5 py-0.5 rounded-full bg-on-surface-variant/10 text-on-surface-variant/60">已取消</span>
            )}
          </div>
          <div className={`mt-0.5 text-sm font-medium leading-snug ${isCancelled ? "text-on-surface-variant/60 line-through" : "text-on-surface"}`}>{plan.title}</div>
        </div>
        <div className="flex items-center gap-1.5 flex-shrink-0 mt-0.5">
          {isBusy && (
            <button
              type="button"
              onClick={() => void handleStopExecution()}
              className="group flex h-7 items-center gap-1.5 rounded-full border border-error/20 bg-surface-container-lowest px-2.5 text-2xs font-medium text-error/80 shadow-[0_1px_2px_rgba(26,28,27,0.04)] transition-all hover:border-error/35 hover:bg-error/10 hover:text-error focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-error/30"
            >
              <Square size={9} fill="currentColor" strokeWidth={0} className="transition-transform group-hover:scale-110" />
              <span>停止执行</span>
            </button>
          )}
          {!isCancelled && pendingCount > 0 && (
            <button
              type="button"
              onClick={() => void runAllSteps()}
              disabled={isBusy}
              className="flex items-center gap-1 px-2 py-1 rounded-md bg-primary text-on-primary text-2xs font-medium hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {runningAll
                ? <Loader2 size={10} className="animate-spin" />
                : <Play size={10} />}
              <span>{runningAll ? "执行中..." : "执行全部"}</span>
            </button>
          )}
          {!isCancelled && (
            <button
              type="button"
              onClick={() => void handleCancelPlan()}
              disabled={isBusy}
              className="px-2 py-1 rounded-md text-2xs font-medium text-on-surface-variant/50 hover:bg-error/10 hover:text-error disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              取消计划
            </button>
          )}
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            className="p-1 rounded-md hover:bg-primary/10 text-on-surface-variant/40 transition-colors"
          >
            {collapsed ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
          </button>
        </div>
      </div>

      {/* 规划思路 */}
      {!collapsed && plan.rationale && (
        <div className="mx-3 mb-2.5 px-2.5 py-2 rounded-lg bg-surface-container-lowest border border-outline-variant/15 text-2xs text-on-surface-variant/60 leading-relaxed">
          {plan.rationale}
        </div>
      )}

      {/* 步骤列表 */}
      {!collapsed && (
        <div className="px-3 pb-2 divide-y divide-outline-variant/10">
          {plan.steps.map((step) => (
            <StepRow
              key={step.id}
              step={step}
              output={stepOutputs[step.id] ?? ""}
              running={runningStepId === step.id}
              onRun={handleRun}
              disableRun={runningAll || !!runningStepId || isCancelled}
            />
          ))}
        </div>
      )}

      {/* 实时执行过程：工具调用与思考文本 */}
      {!collapsed && (liveToolCalls.length > 0 || liveThought) && (
        <div className="border-t border-outline-variant/15 px-3 py-2 space-y-1.5">
          <div className="flex items-center gap-1.5 text-2xs font-medium text-on-surface-variant/50 uppercase tracking-wider">
            {runningAll && <Loader2 size={10} className="animate-spin" />}
            <span>执行过程</span>
          </div>
          {liveThought && (
            <div className="rounded-lg bg-surface-container overflow-hidden">
              <button
                type="button"
                onClick={() =>
                  updateExec(planId, (prev) => ({ ...prev, liveThoughtCollapsed: !prev.liveThoughtCollapsed }))
                }
                className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 text-2xs text-on-surface-variant/60 hover:bg-surface-container-high transition-colors"
              >
                <span>{runningAll || runningStepId ? "正在思考" : "思考过程"}</span>
                {liveThoughtCollapsed ? <ChevronDown size={12} /> : <ChevronUp size={12} />}
              </button>
              {!liveThoughtCollapsed && (
                <div className="px-2.5 pb-2 text-2xs text-on-surface-variant/70 whitespace-pre-wrap leading-relaxed max-h-32 overflow-y-auto">
                  {liveThought}
                </div>
              )}
            </div>
          )}
          {liveToolCalls.length > 0 && (
            <div className="space-y-1 max-h-56 overflow-y-auto">
              {liveToolCalls.map((tc, i) => (
                <ToolCallBlock key={i} tc={tc} />
              ))}
            </div>
          )}
        </div>
      )}

      {/* 产物列表 */}
      {!collapsed && plan.artifacts.length > 0 && (
        <div className="border-t border-outline-variant/15 px-3 py-2 space-y-1.5">
          <div className="text-2xs font-medium text-on-surface-variant/50 uppercase tracking-wider">产物</div>
          {plan.artifacts.map((artifact) => (
            <div
              key={artifact.id}
              className="rounded-lg border border-outline-variant/15 bg-surface-container-lowest px-2.5 py-2"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-on-surface truncate">{artifact.title}</span>
                <div className="flex items-center gap-1.5 flex-shrink-0">
                  {savedArtifactIds.includes(artifact.id) ? (
                    <span className="flex items-center gap-0.5 text-2xs text-primary">
                      <CheckCircle2 size={10} />已保存到笔记
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void saveArtifactToNote(artifact)}
                      className="h-6 px-2 rounded-md bg-primary/10 text-primary text-2xs font-medium hover:bg-primary/20 transition-colors"
                    >
                      保存到笔记
                    </button>
                  )}
                </div>
              </div>
              {typeof artifact.content.markdown === "string" && (
                <div className="mt-1.5 max-h-28 overflow-y-auto text-2xs text-on-surface-variant/60 whitespace-pre-wrap leading-relaxed">
                  {artifact.content.markdown}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {error && (
        <div className="border-t border-error/20 px-3 py-2 text-2xs text-error">{error}</div>
      )}

      {authRequest && authPort && (
        <AuthDialog
          auth={authRequest}
          port={authPort}
          onDone={() => setAuthRequest(null)}
        />
      )}
    </div>
  );
}
