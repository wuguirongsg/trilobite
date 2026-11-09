import agentIcon from "../assets/trilobite-agent-soft.svg";
import companionSvg from "../assets/trilobite-companion.svg?raw";
import "./agentMascotIcon.css";

/** Rounded main mascot and original pixel companion. Labels live on their controls. */
export function AgentMascotIcon({
  size = 24,
  variant = "agent",
  className,
  active = false,
}: {
  size?: number;
  variant?: "agent" | "companion";
  className?: string;
  active?: boolean;
}) {
  if (variant === "companion") {
    return (
      <span
        aria-hidden="true"
        className={`companion-mascot${className ? ` ${className}` : ""}`}
        data-active={active}
        style={{ width: size, height: size, flexShrink: 0 }}
        // This is the bundled SVG asset, never user or model content.
        dangerouslySetInnerHTML={{ __html: companionSvg }}
      />
    );
  }
  return (
    <img
      src={agentIcon}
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
