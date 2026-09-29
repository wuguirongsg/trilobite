import { BrainCircuit, CheckCircle2, Circle, MinusCircle } from "lucide-react";
import type { AnalysisCheckpoint, AnalysisClaimKind, AnalysisOutline, AnalysisStepStatus } from "./types";

const METHOD_LABELS: Record<string, string> = {
  systems_thinking: "系统思考",
  first_principles: "第一性原理",
  critical_thinking: "批判性思维",
};

const KIND_LABELS: Record<AnalysisClaimKind, string> = {
  fact: "事实",
  inference: "推断",
  assumption: "假设",
  unknown: "未知",
};

function methodLabel(method: string | null | undefined): string | null {
  if (!method) return null;
  return METHOD_LABELS[method] ?? method;
}

function stepIcon(status: AnalysisStepStatus) {
  if (status === "completed") return <CheckCircle2 size={13} className="mt-0.5 shrink-0 text-primary" />;
  if (status === "skipped") return <MinusCircle size={13} className="mt-0.5 shrink-0 text-on-surface-variant/40" />;
  return <Circle size={13} className="mt-0.5 shrink-0 text-on-surface-variant/30" />;
}

export function AnalysisOutlineCard({ snapshot }: { snapshot: AnalysisOutline }) {
  const method = methodLabel(snapshot.method);
  // 防御历史/异常数据：字段可能缺失，兜底避免整块渲染崩溃。
  const steps = snapshot.steps ?? [];
  const completed = snapshot.completed ?? 0;
  const total = snapshot.total ?? steps.length;
  return (
    <div className="w-full overflow-hidden rounded-xl border border-primary/20 bg-primary/5">
      <div className="px-3 py-2.5">
        <div className="flex items-center gap-1.5">
          <BrainCircuit size={13} className="text-primary/80" aria-hidden />
          <span className="text-2xs font-bold uppercase tracking-widest text-primary/70">分析大纲</span>
          {method && <span className="text-2xs text-on-surface-variant/45">{method}</span>}
          <span className="text-2xs text-on-surface-variant/45">{completed}/{total} 完成</span>
        </div>
        <div className="mt-0.5 text-sm font-medium">{snapshot.title}</div>
      </div>
      <div className="px-3 pb-2 divide-y divide-outline-variant/10">
        {steps.map((step) => (
          <div key={step.id} className="flex gap-2.5 py-2">
            {stepIcon(step.status)}
            <div className="min-w-0">
              <span className={`text-xs ${step.status === "completed" || step.status === "skipped" ? "text-on-surface-variant/50" : "text-on-surface"}`}>
                {step.title}
                {step.status === "skipped" && <span className="ml-1 text-2xs">已跳过</span>}
              </span>
              {step.purpose && step.status === "pending" && (
                <p className="mt-0.5 text-2xs text-on-surface-variant/45">{step.purpose}</p>
              )}
              {step.summary && (
                <p className="mt-0.5 text-2xs text-on-surface-variant/60">{step.summary}</p>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function AnalysisChecklist({ snapshot }: { snapshot: AnalysisCheckpoint }) {
  const method = methodLabel(snapshot.method);
  // 防御历史/异常数据：数组字段可能缺失，统一在消费点兜底，避免整块渲染崩溃。
  const claims = snapshot.claims ?? [];
  const evidence = snapshot.evidence ?? [];
  const objections = snapshot.objections ?? [];
  const uncoveredSteps = snapshot.uncoveredSteps ?? [];
  const unresolvedQuestions = snapshot.unresolvedQuestions ?? [];
  return (
    <div className="w-full overflow-hidden rounded-xl border border-primary/20 bg-primary/5">
      <div className="px-3 py-2.5">
        <div className="flex items-center gap-1.5">
          <BrainCircuit size={13} className="text-primary/80" aria-hidden />
          <span className="text-2xs font-bold uppercase tracking-widest text-primary/70">分析</span>
          {method && <span className="text-2xs text-on-surface-variant/45">{method}</span>}
        </div>
        {snapshot.conclusion && (
          <div className="mt-0.5 text-sm font-medium">{snapshot.conclusion}</div>
        )}
      </div>
      {claims.length > 0 && (
        <div className="px-3 pb-2">
          <div className="text-2xs text-on-surface-variant/45">主张</div>
          <ul className="mt-1 space-y-1">
            {claims.map((claim, index) => (
              <li key={`${claim.kind}-${index}`} className="text-xs text-on-surface">
                <span className="mr-1.5 text-2xs text-on-surface-variant/50">{KIND_LABELS[claim.kind]}</span>
                {claim.text}
              </li>
            ))}
          </ul>
        </div>
      )}
      {evidence.length > 0 && (
        <div className="border-t border-outline-variant/10 px-3 py-2">
          <div className="text-2xs text-on-surface-variant/45">证据</div>
          <ul className="mt-1 space-y-1">
            {evidence.map((item, index) => (
              <li key={`${item.text}-${index}`} className="text-xs text-on-surface">
                {item.text}
                {item.source && (
                  <span className="ml-1 text-2xs text-on-surface-variant/45">({item.source})</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {objections.length > 0 && (
        <div className="border-t border-outline-variant/10 px-3 py-2">
          <div className="text-2xs text-on-surface-variant/45">反例 / 竞争性解释</div>
          <ul className="mt-1 space-y-1">
            {objections.map((item) => (
              <li key={item} className="text-xs text-on-surface">{item}</li>
            ))}
          </ul>
        </div>
      )}
      {uncoveredSteps.length > 0 && (
        <div className="border-t border-outline-variant/10 px-3 py-2">
          <div className="text-2xs text-on-surface-variant/45">未覆盖步骤</div>
          <ul className="mt-1 space-y-1">
            {uncoveredSteps.map((item) => (
              <li key={item} className="text-xs text-on-surface">{item}</li>
            ))}
          </ul>
        </div>
      )}
      {unresolvedQuestions.length > 0 && (
        <div className="border-t border-outline-variant/10 px-3 py-2">
          <div className="text-2xs text-on-surface-variant/45">未决问题</div>
          <ul className="mt-1 space-y-1">
            {unresolvedQuestions.map((item) => (
              <li key={item} className="text-xs text-on-surface">{item}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
