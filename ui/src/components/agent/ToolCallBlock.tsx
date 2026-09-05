import { Bot, ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import { AnimatedEllipsis } from "./AnimatedEllipsis";
import { TOOL_ACTION_KEYS, TOOL_ICONS } from "./toolMeta";
import type { ToolCall } from "./types";

// ── 可折叠工具调用块 ──────────────────────────────────────────

export function ToolCallBlock({ tc }: { tc: ToolCall }) {
  const t = useT();
  const [expanded, setExpanded] = useState(tc.status === "running");

  useEffect(() => {
    if (tc.status === "running") setExpanded(true);
    if (tc.status === "done") {
      const t = setTimeout(() => setExpanded(false), 800);
      return () => clearTimeout(t);
    }
  }, [tc.status]);

  const Icon = TOOL_ICONS[tc.name] ?? Bot;
  const isDone = tc.status === "done";
  const actionKey = TOOL_ACTION_KEYS[tc.name];
  const action = actionKey ? t(actionKey) : tc.name;
  const description = t(isDone ? "agent.tools.completed_description" : "agent.tools.running_description", {
    action,
  });

  return (
    <div className="rounded-lg border border-outline-variant/30 bg-surface-container/80 text-xs overflow-hidden font-mono shadow-sm hover:border-secondary/40 transition">
      <button
        onClick={() => setExpanded((v) => !v)}
        title={tc.name}
        className="w-full flex items-center gap-2 p-2 hover:bg-surface-container transition-colors text-left"
      >
        <Icon size={13} className="text-secondary flex-shrink-0" />
        <span className="text-[11px] text-on-surface-variant/60 shrink-0 font-semibold">{tc.name}</span>
        <span className="flex-1 text-[11px] text-on-surface truncate font-sans">{description}</span>
        {isDone ? (
          <span className="flex items-center space-x-1 text-primary text-[10px] bg-primary/10 px-1.5 py-0.5 rounded border border-primary/30 font-medium">
            <span>已完成</span>
          </span>
        ) : (
          <AnimatedEllipsis />
        )}
        <ChevronDown
          size={11}
          className={`text-on-surface-variant/40 transition-transform duration-200 ${expanded ? "rotate-180" : ""}`}
        />
      </button>

      {expanded && (
        <div className="border-t border-outline-variant/20 px-3 pb-2.5 pt-2 space-y-2 bg-surface-container-lowest/50">
          {Object.keys(tc.input ?? {}).length > 0 && (
            <div>
              <div className="text-[9px] font-medium tracking-widest text-on-surface-variant/40 mb-1">
                {t("agent.tools.input")}
              </div>
              <pre className="bg-surface-container rounded p-2 text-[10px] leading-relaxed text-on-surface/80 overflow-x-auto whitespace-pre-wrap break-all max-h-32 font-mono">
                {JSON.stringify(tc.input ?? {}, null, 2)}
              </pre>
            </div>
          )}
          {tc.output !== undefined && (
            <div>
              <div className="text-[9px] font-medium tracking-widest text-on-surface-variant/40 mb-1">
                {t("agent.tools.output")}
              </div>
              <div className="text-[11px] leading-relaxed text-on-surface/80 whitespace-pre-wrap break-words max-h-48 overflow-y-auto font-mono">
                {tc.output}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
