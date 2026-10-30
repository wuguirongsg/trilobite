import type { MessageContextUsage } from "./types";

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

export function ContextUsageMeter({ usage, fallbackWindowTokens }: {
  usage?: MessageContextUsage;
  fallbackWindowTokens?: number;
}) {
  const current = usage?.current;
  const windowTokens = usage?.windowTokens ?? fallbackWindowTokens ?? null;
  const used = current?.input_tokens ?? null;
  const percent = current?.percent ?? (windowTokens && used != null
    ? Math.min(100, Math.round(used / windowTokens * 1000) / 10)
    : null);
  const exact = current?.source === "exact";
  const color = percent != null ? meterColor(percent) : undefined;
  // 窗口未知时也要给出已用量：聚合网关的模型名常常不在窗口表里，
  // 但「这一轮吃了多少 token」本身是可估算的真实数据，不该被一起吞掉。
  const usedLabel = used == null ? null : `${exact ? "" : "≈"}${formatTokens(used)}`;
  const text = usedLabel == null
    ? "—"
    : windowTokens != null
      ? `${usedLabel} / ${formatTokens(windowTokens)}`
      : usedLabel;
  const detail = usage
    ? [
        `本次调用：${exact ? "精确" : "估算"} ${formatTokens(used)} 输入${current?.output_tokens != null ? ` + ${formatTokens(current.output_tokens)} 输出` : ""}`,
        `本轮累计：${formatTokens(usage.runTotal.total_tokens)} tokens`,
        windowTokens != null
          ? `上下文窗口：${formatTokens(windowTokens)} tokens${percent != null ? `（${percent}%）` : ""}`
          : "上下文窗口：未知（该模型未收录窗口表；可在设置 → 模型 中填写上下文窗口）",
      ]
    : ["等待首个模型调用后统计上下文；可在模型设置中填写上下文窗口上限。"];
  const dashOffset = percent != null
    ? RING_CIRCUMFERENCE * (1 - Math.min(100, Math.max(0, percent)) / 100)
    : RING_CIRCUMFERENCE;

  return (
    <div className="group relative flex items-center gap-1.5" tabIndex={0} aria-label={`上下文使用：${text}`}>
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
      </div>
    </div>
  );
}
