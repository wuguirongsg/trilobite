import { Brain } from "lucide-react";
import { useT, type I18nKey } from "../../i18n";
import type { ReasoningEffort } from "../../lib/tauri";
import type { LlmCapabilities } from "../../lib/sidecar";

const EFFORT_KEYS: Record<ReasoningEffort, I18nKey> = {
  provider_default: "agent.reasoning.provider_default", none: "agent.reasoning.none", auto: "agent.reasoning.auto", minimal: "agent.reasoning.minimal",
  low: "agent.reasoning.low", medium: "agent.reasoning.medium", high: "agent.reasoning.high", xhigh: "agent.reasoning.xhigh", max: "agent.reasoning.max",
};

export function ReasoningSelector({ capabilities, value, onChange, disabled }: {
  capabilities: LlmCapabilities | null;
  value: ReasoningEffort;
  onChange: (value: ReasoningEffort) => void;
  disabled: boolean;
}) {
  const t = useT();
  if (!capabilities?.supported) return null;
  return (
    <label className="flex items-center gap-1 rounded-md px-1.5 py-1 text-2xs font-medium text-primary bg-primary/10"
      title={t("agent.reasoning.title", { model: capabilities.model })}>
      <Brain size={13} />
      <select value={capabilities.efforts.includes(value) ? value : "provider_default"}
        onChange={(event) => onChange(event.target.value as ReasoningEffort)}
        disabled={disabled}
        className="composer-reasoning max-w-[82px] bg-transparent outline-none disabled:opacity-50"
        aria-label={t("agent.reasoning.aria")}>
        {capabilities.efforts.map((effort) => (
          <option key={effort} value={effort}>{t(EFFORT_KEYS[effort])}</option>
        ))}
      </select>
    </label>
  );
}
