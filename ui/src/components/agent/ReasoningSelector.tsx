import { Brain } from "lucide-react";
import type { ReasoningEffort } from "../../lib/tauri";
import type { LlmCapabilities } from "../../lib/sidecar";

const EFFORT_LABELS: Record<ReasoningEffort, string> = {
  provider_default: "默认", none: "关闭", auto: "自动", minimal: "最小",
  low: "低", medium: "中", high: "高", xhigh: "超高", max: "最大",
};

export function ReasoningSelector({ capabilities, value, onChange, disabled }: {
  capabilities: LlmCapabilities | null;
  value: ReasoningEffort;
  onChange: (value: ReasoningEffort) => void;
  disabled: boolean;
}) {
  if (!capabilities?.supported) return null;
  return (
    <label className="flex items-center gap-1 rounded-md px-1.5 py-1 text-2xs font-medium text-primary bg-primary/10"
      title={`深度思考 · ${capabilities.model}`}>
      <Brain size={13} />
      <select value={capabilities.efforts.includes(value) ? value : "provider_default"}
        onChange={(event) => onChange(event.target.value as ReasoningEffort)}
        disabled={disabled}
        className="composer-reasoning max-w-[82px] bg-transparent outline-none disabled:opacity-50"
        aria-label="深度思考强度">
        {capabilities.efforts.map((effort) => (
          <option key={effort} value={effort}>{EFFORT_LABELS[effort]}</option>
        ))}
      </select>
    </label>
  );
}
