import agentIcon from "../assets/trilobite-agent.svg";
import companionIcon from "../assets/trilobite-companion.svg";

/** Transparent pixel mascots traced from the original designs. Labels live on their controls. */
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
