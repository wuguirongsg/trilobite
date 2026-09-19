import { BrainCircuit } from "lucide-react";
import type { AnalysisCheckpoint, AnalysisClaimKind } from "./types";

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

export function AnalysisChecklist({ snapshot }: { snapshot: AnalysisCheckpoint }) {
  const method = methodLabel(snapshot.method);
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
      {snapshot.claims.length > 0 && (
        <div className="px-3 pb-2">
          <div className="text-2xs text-on-surface-variant/45">主张</div>
          <ul className="mt-1 space-y-1">
            {snapshot.claims.map((claim, index) => (
              <li key={`${claim.kind}-${index}`} className="text-xs text-on-surface">
                <span className="mr-1.5 text-2xs text-on-surface-variant/50">{KIND_LABELS[claim.kind]}</span>
                {claim.text}
              </li>
            ))}
          </ul>
        </div>
      )}
      {snapshot.evidence.length > 0 && (
        <div className="border-t border-outline-variant/10 px-3 py-2">
          <div className="text-2xs text-on-surface-variant/45">证据</div>
          <ul className="mt-1 space-y-1">
            {snapshot.evidence.map((item, index) => (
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
      {snapshot.objections.length > 0 && (
        <div className="border-t border-outline-variant/10 px-3 py-2">
          <div className="text-2xs text-on-surface-variant/45">反例 / 竞争性解释</div>
          <ul className="mt-1 space-y-1">
            {snapshot.objections.map((item) => (
              <li key={item} className="text-xs text-on-surface">{item}</li>
            ))}
          </ul>
        </div>
      )}
      {snapshot.unresolvedQuestions.length > 0 && (
        <div className="border-t border-outline-variant/10 px-3 py-2">
          <div className="text-2xs text-on-surface-variant/45">未决问题</div>
          <ul className="mt-1 space-y-1">
            {snapshot.unresolvedQuestions.map((item) => (
              <li key={item} className="text-xs text-on-surface">{item}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
