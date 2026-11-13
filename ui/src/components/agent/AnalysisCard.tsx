import {
  AlertTriangle,
  BrainCircuit,
  CheckCircle2,
  Circle,
  FileText,
  HelpCircle,
  Layers,
  MinusCircle,
} from "lucide-react";
import { useT, type I18nKey } from "../../i18n";
import type { AnalysisCheckpoint, AnalysisClaimKind, AnalysisOutline, AnalysisStepStatus } from "./types";

const METHOD_KEYS: Record<string, I18nKey> = {
  systems_thinking: "agent.deep.method_systems",
  first_principles: "agent.deep.method_first",
  critical_thinking: "agent.deep.method_critical",
};

const COMPLEXITY_KEYS: Record<string, I18nKey> = {
  simple: "agent.acard.level_simple",
  moderate: "agent.acard.level_moderate",
  deep: "agent.acard.level_deep",
};

const KIND_KEYS: Record<AnalysisClaimKind, I18nKey> = {
  fact: "agent.acard.ev_fact",
  inference: "agent.acard.ev_inference",
  assumption: "agent.acard.ev_assumption",
  unknown: "agent.acard.ev_unknown",
};

/** 主张按可信度分层：事实最实、未知最虚，靠色阶而不是编号区分。 */
const KIND_STYLES: Record<AnalysisClaimKind, string> = {
  fact: "bg-primary/12 text-primary",
  inference: "bg-primary/6 text-primary/70",
  assumption: "bg-on-surface-variant/10 text-on-surface-variant/65",
  unknown: "bg-on-surface-variant/8 text-on-surface-variant/45",
};

function stepIcon(status: AnalysisStepStatus) {
  if (status === "completed") return <CheckCircle2 size={13} className="mt-0.5 shrink-0 text-primary" />;
  if (status === "skipped") return <MinusCircle size={13} className="mt-0.5 shrink-0 text-on-surface-variant/40" />;
  return <Circle size={13} className="mt-0.5 shrink-0 text-on-surface-variant/30" />;
}

function Tag({ children }: { children: React.ReactNode }) {
  return (
    <span className="rounded-full border border-outline-variant/25 px-1.5 py-px text-[10px] leading-4 text-on-surface-variant/55">
      {children}
    </span>
  );
}

function PanelSection({
  title,
  count,
  icon,
  children,
  tone = "plain",
}: {
  title: string;
  count?: number;
  icon: React.ReactNode;
  children: React.ReactNode;
  tone?: "plain" | "warn" | "muted";
}) {
  const toneClass =
    tone === "warn"
      ? "border-l-2 border-l-error/40 bg-error/[0.03] pl-2.5"
      : tone === "muted"
        ? "border-l-2 border-l-outline-variant/30 pl-2.5"
        : "";
  return (
    <section className="border-t border-outline-variant/12 px-3.5 py-2.5">
      <div className={`mb-1.5 flex items-center gap-1.5 ${toneClass}`}>
        <span className={tone === "warn" ? "text-error/70" : "text-on-surface-variant/45"}>{icon}</span>
        <span className="text-[11px] font-semibold tracking-wide text-on-surface-variant/60">{title}</span>
        {typeof count === "number" && count > 0 && (
          <span className="rounded-full bg-on-surface-variant/10 px-1.5 text-[10px] leading-4 text-on-surface-variant/50">
            {count}
          </span>
        )}
      </div>
      <div className="space-y-1">{children}</div>
    </section>
  );
}

export function AnalysisOutlineCard({ snapshot }: { snapshot: AnalysisOutline }) {
  const t = useT();
  const methodKey = snapshot.method ? METHOD_KEYS[snapshot.method] : undefined;
  const method = methodKey ? t(methodKey) : (snapshot.method ?? null);
  // 防御历史/异常数据：字段可能缺失，兜底避免整块渲染崩溃。
  const steps = snapshot.steps ?? [];
  const complexityKey = snapshot.complexity ? COMPLEXITY_KEYS[snapshot.complexity] : undefined;
  const complexity = complexityKey ? t(complexityKey) : (snapshot.complexity ?? null);
  return (
    <div className="w-full overflow-hidden rounded-xl border border-primary/20 bg-primary/5">
      <div className="px-3 py-2.5">
        <div className="flex items-center gap-1.5">
          <BrainCircuit size={13} className="text-primary/80" aria-hidden />
          <span className="text-2xs font-bold uppercase tracking-widest text-primary/70">{t("agent.acard.directions")}</span>
          {method && <span className="text-2xs text-on-surface-variant/45">{method}</span>}
          {complexity && <span className="text-2xs text-on-surface-variant/45">{complexity}</span>}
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
                {step.status === "skipped" && <span className="ml-1 text-2xs">{t("agent.acard.skipped")}</span>}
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
  const t = useT();
  const methodKey = snapshot.method ? METHOD_KEYS[snapshot.method] : undefined;
  const method = methodKey ? t(methodKey) : (snapshot.method ?? null);
  // 防御历史/异常数据：数组字段可能缺失，统一在消费点兜底，避免整块渲染崩溃。
  const claims = snapshot.claims ?? [];
  const evidence = snapshot.evidence ?? [];
  const objections = snapshot.objections ?? [];
  const uncoveredSteps = snapshot.uncoveredSteps ?? [];
  const unresolvedQuestions = snapshot.unresolvedQuestions ?? [];
  const slots = snapshot.slots ?? [];
  const methodSlots = snapshot.methodSlots ?? [];
  const reported = new Map(slots.map((slot) => [slot.id, slot]));
  // 有方法契约时以契约为主干：未报告的维度显式为「未涉及」，不用进度数字代替判断。
  const slotRows = methodSlots.length > 0
    ? methodSlots.map((slot) => ({
        id: slot.id,
        label: slot.label,
        question: slot.question,
        report: reported.get(slot.id),
      }))
    : slots.map((slot) => ({
        id: slot.id,
        label: slot.label ?? slot.id,
        question: undefined as string | undefined,
        report: slot,
      }));
  const complexityKey = snapshot.complexity ? COMPLEXITY_KEYS[snapshot.complexity] : undefined;
  const complexity = complexityKey ? t(complexityKey) : (snapshot.complexity ?? null);
  const stats = [
    claims.length > 0 ? t("agent.acard.claims_count", { count: claims.length }) : "",
    evidence.length > 0 ? t("agent.acard.evidence_count", { count: evidence.length }) : "",
    objections.length > 0 ? t("agent.acard.objections_count", { count: objections.length }) : "",
    unresolvedQuestions.length > 0 ? t("agent.acard.unresolved_count", { count: unresolvedQuestions.length }) : "",
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="w-full overflow-hidden rounded-xl border border-outline-variant/25 bg-primary/[0.02] shadow-sm">
      <header className="flex items-center gap-2 border-b border-primary/15 bg-primary/[0.06] px-3.5 py-2.5">
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-primary/12">
          <BrainCircuit size={14} className="text-primary" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs font-semibold text-on-surface">{t("agent.acard.result")}</span>
            {method && <Tag>{method}</Tag>}
            {complexity && <Tag>{complexity}</Tag>}
          </div>
          {stats && <div className="mt-0.5 text-[10px] text-on-surface-variant/45">{stats}</div>}
        </div>
      </header>

      {snapshot.conclusion && (
        <div className="border-b border-outline-variant/10 px-3.5 py-3">
          <p className="text-sm font-medium leading-relaxed text-on-surface">{snapshot.conclusion}</p>
        </div>
      )}

      {snapshot.judgement && (
        <PanelSection title={t("agent.acard.why_not")} icon={<HelpCircle size={12} />} tone="muted">
          <p className="text-xs leading-relaxed text-on-surface-variant/75">{snapshot.judgement}</p>
        </PanelSection>
      )}

      {slotRows.length > 0 && (
        <PanelSection title={t("agent.acard.dimensions")} count={slotRows.filter((row) => row.report?.status === "done").length} icon={<Layers size={12} />}>
          {slotRows.map((row) => {
            const status = row.report?.status;
            const statusLabel = status === "done"
              ? t("agent.acard.status_done")
              : status === "skipped"
                ? t("agent.acard.status_skipped")
                : t("agent.acard.status_untouched");
            const icon = status === "done"
              ? <CheckCircle2 size={12} className="mt-0.5 shrink-0 text-primary" />
              : status === "skipped"
                ? <MinusCircle size={12} className="mt-0.5 shrink-0 text-on-surface-variant/40" />
                : <Circle size={12} className="mt-0.5 shrink-0 text-on-surface-variant/25" />;
            return (
              <div key={row.id} className="flex items-start gap-2 rounded-md px-1 py-1 hover:bg-primary/[0.04]">
                {icon}
                <div className="min-w-0 flex-1">
                  <span className={`text-xs ${status ? "text-on-surface" : "text-on-surface-variant/40"}`}>
                    {row.label}
                  </span>
                  {row.report?.note && (
                    <p className="mt-0.5 text-2xs leading-relaxed text-on-surface-variant/60">{row.report.note}</p>
                  )}
                  {!status && row.question && (
                    <p className="mt-0.5 text-2xs leading-relaxed text-on-surface-variant/30">{row.question}</p>
                  )}
                </div>
                <span className={`shrink-0 text-[10px] ${status === "done" ? "text-primary/60" : "text-on-surface-variant/35"}`}>
                  {statusLabel}
                </span>
              </div>
            );
          })}
        </PanelSection>
      )}

      {claims.length > 0 && (
        <PanelSection title={t("agent.acard.sec_claims")} count={claims.length} icon={<Layers size={12} />}>
          {claims.map((claim, index) => (
            <div key={`${claim.kind}-${index}`} className="flex items-start gap-2">
              <span className={`mt-px shrink-0 rounded px-1.5 py-px text-[10px] font-medium leading-4 ${KIND_STYLES[claim.kind] ?? KIND_STYLES.inference}`}>
                {t(KIND_KEYS[claim.kind] ?? KIND_KEYS.inference)}
              </span>
              <span className="min-w-0 text-xs leading-relaxed text-on-surface">{claim.text}</span>
            </div>
          ))}
        </PanelSection>
      )}

      {evidence.length > 0 && (
        <PanelSection title={t("agent.acard.sec_evidence")} count={evidence.length} icon={<FileText size={12} />}>
          {evidence.map((item, index) => (
            <div key={`${item.text}-${index}`} className="flex items-start gap-2">
              <span className="mt-0.5 w-4 shrink-0 text-center text-[10px] font-medium text-on-surface-variant/35">
                {index + 1}
              </span>
              <span className="min-w-0 text-xs leading-relaxed text-on-surface-variant/85">
                {item.text}
                {item.source && <span className="ml-1 text-2xs text-on-surface-variant/40">({item.source})</span>}
              </span>
            </div>
          ))}
        </PanelSection>
      )}

      {objections.length > 0 && (
        <PanelSection title={t("agent.acard.sec_objections")} count={objections.length} icon={<AlertTriangle size={12} />} tone="warn">
          {objections.map((item) => (
            <div key={item} className="flex items-start gap-2">
              <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-error/50" />
              <span className="min-w-0 text-xs leading-relaxed text-on-surface">{item}</span>
            </div>
          ))}
        </PanelSection>
      )}

      {uncoveredSteps.length > 0 && (
        <PanelSection title={t("agent.acard.sec_uncovered")} count={uncoveredSteps.length} icon={<Circle size={12} />} tone="muted">
          {uncoveredSteps.map((item) => (
            <div key={item} className="text-xs leading-relaxed text-on-surface-variant/70">{item}</div>
          ))}
        </PanelSection>
      )}

      {unresolvedQuestions.length > 0 && (
        <PanelSection title={t("agent.acard.sec_unresolved")} count={unresolvedQuestions.length} icon={<HelpCircle size={12} />}>
          {unresolvedQuestions.map((item) => (
            <div key={item} className="flex items-start gap-2">
              <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-on-surface-variant/35" />
              <span className="min-w-0 text-xs leading-relaxed text-on-surface-variant/80">{item}</span>
            </div>
          ))}
        </PanelSection>
      )}
    </div>
  );
}
