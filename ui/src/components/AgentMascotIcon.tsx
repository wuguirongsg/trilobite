import agentIcon from "../assets/trilobite-agent-soft.svg";
import companionIcon from "../assets/trilobite-companion.svg";

/** Rounded main mascot and original pixel companion. Labels live on their controls. */
export function AgentMascotIcon({
  size = 24,
  variant = "agent",
  className,
}: {
  size?: number;
  variant?: "agent" | "companion";
  className?: string;
}) {
  return (
    <img
      src={variant === "companion" ? companionIcon : agentIcon}
      width={size}
      height={size}
      alt=""
      aria-hidden="true"
      draggable={false}
      className={className}
      style={{ width: size, height: size, objectFit: "contain", flexShrink: 0 }}
    />
  );
}
