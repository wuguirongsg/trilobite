import { useT } from "../../i18n";

export function AnimatedEllipsis() {
  const t = useT();
  return (
    <span className="agent-working-dots" role="status" aria-label={t("agent.working")}>
      <span />
      <span />
      <span />
    </span>
  );
}
