import { CheckCircle2, Circle } from "lucide-react";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import { loadAgentPlan, type PlanRun } from "../../lib/agentPlans";

export function PlanChecklist({ plan }: { plan: PlanRun }) {
  const t = useT();
  const completedCount = plan.steps.filter((s) => s.status === "completed").length;
  const waiting = plan.status === "ready" || plan.status === "draft";
  const isCancelled = plan.status === "cancelled";
  return (
    <div className={`rounded-xl border overflow-hidden w-full ${isCancelled ? "border-outline-variant/20 bg-surface-container-lowest" : "border-primary/20 bg-primary/5"}`}>
      <div className="px-3 py-2.5">
        <div className="flex items-center gap-1.5">
          <span className="text-2xs font-bold uppercase tracking-widest text-primary/70">{t("agent.plan_card.title")}</span>
          <span className="text-2xs text-on-surface-variant/45">{t("agent.plan_card.done", { done: completedCount, total: plan.steps.length })}</span>
          {isCancelled && <span className="text-2xs px-1.5 py-0.5 rounded-full bg-on-surface-variant/10">{t("agent.plan_card.cancelled")}</span>}
        </div>
        <div className="mt-0.5 text-sm font-medium">{plan.title}</div>
      </div>
      {plan.rationale && (
        <div className="mx-3 mb-2.5 px-2.5 py-2 rounded-lg bg-surface-container-lowest border border-outline-variant/15 text-2xs text-on-surface-variant/60">
          {plan.rationale}
        </div>
      )}
      <div className="px-3 pb-2 divide-y divide-outline-variant/10">
        {plan.steps.map((step) => (
          <div key={step.id} className="flex gap-2.5 py-2">
            {step.status === "completed" ? <CheckCircle2 size={13} className="text-primary flex-shrink-0 mt-0.5" /> : <Circle size={13} className="text-on-surface-variant/30 flex-shrink-0 mt-0.5" />}
            <div className="min-w-0">
              <span className={`text-xs ${step.status === "completed" ? "text-on-surface-variant/50 line-through" : "text-on-surface"}`}>
                {step.index}. {step.title}
              </span>
              {step.description && step.status !== "completed" && (
                <p className="mt-0.5 text-2xs text-on-surface-variant/45">{step.description}</p>
              )}
            </div>
          </div>
        ))}
      </div>
      {waiting && !isCancelled && (
        <div className="border-t border-outline-variant/15 px-3 py-2 text-2xs text-on-surface-variant/55">
          {t("agent.plan_card.reply_hint")}
        </div>
      )}
    </div>
  );
}

export function PlanCard({ planId }: { planId: string }) {
  const t = useT();
  const [plan, setPlan] = useState<PlanRun | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadAgentPlan(planId)
      .then(setPlan)
      .catch((e) => setError(String(e)))
      .finally(() => setLoading(false));
  }, [planId]);

  // Agent 在对话中自主调用 create_plan/update_plan/start_plan/mark_step_complete 等工具后，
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
    window.addEventListener("tlb:plan-updated", handlePlanUpdated);
    return () => window.removeEventListener("tlb:plan-updated", handlePlanUpdated);
  }, [planId]);

  if (loading) {
    return (
      <div className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-3 flex items-center gap-2">
        <span className="text-xs text-on-surface-variant/50">{t("agent.plan_card.generating")}</span>
      </div>
    );
  }

  if (error || !plan) {
    return (
      <div className="rounded-xl border border-error/20 bg-error/5 px-3 py-2 text-xs text-error">
        {error ?? t("agent.plan_card.load_failed")}
      </div>
    );
  }

  return <PlanChecklist plan={plan} />;
}
