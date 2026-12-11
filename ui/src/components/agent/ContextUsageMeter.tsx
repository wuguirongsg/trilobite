import { useT, type I18nKey } from "../../i18n";
import type { ContextWindowSource, MessageContextUsage, PromptBreakdown } from "./types";

/** 环形进度圈：直径与描边按状态栏行高收敛。 */
const RING_SIZE = 16;
const RING_STROKE = 2.4;
const RING_RADIUS = (RING_SIZE - RING_STROKE) / 2;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

function formatTokens(tokens: number | null | undefined): string {
  if (tokens == null) return "—";
  if (tokens >= 1_000_000) return `${(tokens / 1_000_000).toFixed(1)}M`;
  if (tokens >= 1_000) return `${(tokens / 1_000).toFixed(1)}k`;
  return String(tokens);
}

function meterColor(percent: number): string {
  if (percent < 55) return "#4caf72";
  if (percent < 80) return "#d99a28";
  return "#d85a54";
}

/** 窗口来源说明：默认值必须能被认出来，不能和实测混在一起。 */
const WINDOW_SOURCE_KEYS: Record<string, I18nKey> = {
  manual: "agent.ctx.src_manual",
  local: "agent.ctx.src_local",
  probe: "agent.ctx.src_probe",
  catalog: "agent.ctx.src_catalog",
  builtin: "agent.ctx.src_builtin",
  default: "agent.ctx.src_default",
};

/** 窗口来源可信度：高者优先，默认兜底值绝不覆盖实测/手动值。 */
const WINDOW_SOURCE_RANK: Record<string, number> = {
  manual: 5,
  local: 4,
  probe: 3,
  catalog: 2,
  builtin: 1,
  default: 0,
};

/** 拆解各块的展示顺序与文案键；实际渲染按体积降序，不按这里的声明顺序。 */
const BREAKDOWN_LABELS: Record<keyof PromptBreakdown, I18nKey> = {
  tools: "agent.ctx.bd_tools",
  history: "agent.ctx.bd_history",
  system: "agent.ctx.bd_system",
  ledger: "agent.ctx.bd_ledger",
  current: "agent.ctx.bd_current",
};

export function ContextUsageMeter({ usage, fallbackWindowTokens, fallbackWindowSource }: {
  usage?: MessageContextUsage;
  fallbackWindowTokens?: number;
  /** 历史快照没有 windowSource 时用它标注窗口可信度。 */
  fallbackWindowSource?: ContextWindowSource | null;
}) {
  const t = useT();
  const current = usage?.current;
  // 两个候选各有盲区：capabilities 反映「现在这个模型」，快照反映「那一轮实测」。
  // 按来源可信度取高者——否则默认兜底 128K 会盖掉手动的 32000 或本地实测值。
  const picked = [
    { tokens: fallbackWindowTokens ?? null, source: fallbackWindowSource ?? null },
    { tokens: usage?.windowTokens ?? null, source: usage?.windowSource ?? null },
  ]
    .filter((candidate) => candidate.tokens != null)
    .sort(
      (a, b) =>
        (WINDOW_SOURCE_RANK[b.source ?? ""] ?? -1) - (WINDOW_SOURCE_RANK[a.source ?? ""] ?? -1),
    )[0];
  const windowTokens = picked?.tokens ?? null;
  const windowSource = picked?.source ?? null;
  const used = current?.input_tokens ?? null;
  // 百分比一律由（已用量，当前窗口）现算：快照里的 percent 是按旧窗口算的，
  // 换了模型还沿用会把超额显示成宽松，环形圈也会画错比例。
  const percent = windowTokens && used != null
    ? Math.round((used / windowTokens) * 1000) / 10
    : null;
  const exact = current?.source === "exact";
  const color = percent != null ? meterColor(percent) : undefined;
  // 窗口未知时也要给出已用量：聚合网关的模型名常常不在窗口表里，
  // 但「这一轮吃了多少 token」本身是可估算的真实数据，不该被一起吞掉。
  const usedLabel = used == null ? null : `${exact ? "" : "≈"}${formatTokens(used)}`;
  const sourceKey = windowSource ? WINDOW_SOURCE_KEYS[windowSource] : undefined;
  const sourceLabel = sourceKey ? t(sourceKey) : null;
  // 默认值不是实测：文本加 * 让它在状态栏里一眼可辨，细节放 tooltip。
  const approximateWindow = windowSource === "default";
  const text = usedLabel == null
    ? "—"
    : windowTokens != null
      ? `${usedLabel} / ${formatTokens(windowTokens)}${approximateWindow ? "*" : ""}`
      : usedLabel;
  const detail = usage
    ? [
        t("agent.ctx.call", {
          mode: exact ? t("agent.ctx.exact") : t("agent.ctx.estimate"),
          used: formatTokens(used),
          output: current?.output_tokens != null
            ? t("agent.ctx.output_part", { tokens: formatTokens(current.output_tokens) })
            : "",
        }),
        t("agent.ctx.run_total", { total: formatTokens(usage.runTotal.total_tokens) }),
        windowTokens != null
          ? t("agent.ctx.window", {
              tokens: formatTokens(windowTokens),
              source: sourceLabel ? t("agent.ctx.window_source", { label: sourceLabel }) : "",
              percent: percent != null ? t("agent.ctx.window_percent", { percent }) : "",
            })
          : t("agent.ctx.unknown"),
      ]
    : [t("agent.ctx.waiting")];
  // 拆解是估算口径：exact 用量下它和 input_tokens 不互相校平，所以只作相对比较。
  // 按体积降序，最大项排在最前——「这轮为什么这么大」一眼可见。
  const breakdownParts = usage?.breakdown
    ? (Object.keys(BREAKDOWN_LABELS) as Array<keyof PromptBreakdown>)
        .map((key) => ({ label: t(BREAKDOWN_LABELS[key]), value: usage.breakdown?.[key] ?? 0 }))
        .filter((part) => part.value > 0)
        .sort((a, b) => b.value - a.value)
    : [];
  const breakdownText = breakdownParts.length > 0
    ? breakdownParts.map((part) => `${part.label} ${formatTokens(part.value)}`).join(" · ")
    : "";

  const dashOffset = percent != null
    ? RING_CIRCUMFERENCE * (1 - Math.min(100, Math.max(0, percent)) / 100)
    : RING_CIRCUMFERENCE;

  return (
    <div className="group relative flex items-center gap-1.5" tabIndex={0} aria-label={t("agent.ctx.aria", { text })}>
      <span className="shrink-0 text-on-surface-variant" aria-hidden="true">
        <svg width={RING_SIZE} height={RING_SIZE} viewBox={`0 0 ${RING_SIZE} ${RING_SIZE}`} className="block">
          <circle
            cx={RING_SIZE / 2}
            cy={RING_SIZE / 2}
            r={RING_RADIUS}
            fill="none"
            stroke="currentColor"
            strokeOpacity={0.25}
            strokeWidth={RING_STROKE}
          />
          <circle
            cx={RING_SIZE / 2}
            cy={RING_SIZE / 2}
            r={RING_RADIUS}
            fill="none"
            stroke={color ?? "currentColor"}
            strokeWidth={RING_STROKE}
            strokeLinecap="round"
            strokeDasharray={RING_CIRCUMFERENCE}
            strokeDashoffset={dashOffset}
            transform={`rotate(-90 ${RING_SIZE / 2} ${RING_SIZE / 2})`}
            className="transition-[stroke-dashoffset,stroke] duration-300"
          />
        </svg>
      </span>
      <span className="min-w-[74px] text-right font-mono text-on-surface-variant/55">{text}</span>
      <div className="pointer-events-none absolute bottom-full right-0 z-30 mb-2 w-64 rounded-md border border-outline-variant/25 bg-surface-container-high px-2.5 py-2 text-left font-sans text-2xs leading-relaxed text-on-surface-variant opacity-0 shadow-lg transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
        {detail.map((line) => <div key={line}>{line}</div>)}
        {breakdownText && (
          <div className="mt-1 border-t border-outline-variant/20 pt-1 text-on-surface-variant/70">
            <span className="opacity-70">{t("agent.ctx.bd_title")} </span>
            {breakdownText}
          </div>
        )}
      </div>
    </div>
  );
}
