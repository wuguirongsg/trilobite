import type { MessageContextUsage } from "./types";
import { BatteryMedium } from "lucide-react";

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
  const text = windowTokens && used != null
    ? `${exact ? "" : "≈"}${formatTokens(used)} / ${formatTokens(windowTokens)}`
    : "上下文未知";
  const detail = usage
    ? `本次调用：${exact ? "精确" : "估算"} ${formatTokens(used)} 输入${current?.output_tokens != null ? ` + ${formatTokens(current.output_tokens)} 输出` : ""}\n本轮累计：${formatTokens(usage.runTotal.total_tokens)} tokens\n上下文窗口：${formatTokens(windowTokens)} tokens${percent != null ? `（${percent}%）` : "（请在模型设置中填写）"}`
    : "等待首个模型调用后统计上下文；可在模型设置中填写上下文窗口上限。";

  return (
    <div className="group relative flex items-center gap-1.5" tabIndex={0} aria-label={`上下文使用率：${text}`}>
      <BatteryMedium
        size={14}
        strokeWidth={1.8}
        aria-hidden="true"
        className="text-on-surface-variant/45"
        style={color ? { color } : undefined}
      />
      <div
        className="h-1.5 w-28 overflow-hidden rounded-full bg-outline-variant/20"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={windowTokens ?? undefined}
        aria-valuenow={used ?? undefined}
        aria-valuetext={text}
      >
        {percent != null && (
          <div
            className="h-full rounded-full transition-[width,background-color] duration-300"
            style={{ width: `${percent}%`, backgroundColor: color }}
          />
        )}
      </div>
      <span className="min-w-[74px] text-right font-mono text-on-surface-variant/55">{text}</span>
      <div className="pointer-events-none absolute bottom-full right-0 z-30 mb-2 w-64 rounded-md border border-outline-variant/25 bg-surface-container-high px-2.5 py-2 text-left font-sans text-2xs leading-relaxed text-on-surface-variant opacity-0 shadow-lg transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
        {detail.split("\n").map((line) => <div key={line}>{line}</div>)}
      </div>
    </div>
  );
}
