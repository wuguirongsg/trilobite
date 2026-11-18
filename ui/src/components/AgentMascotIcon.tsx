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
  // 主体吉祥物是单色线框图标（原 SVG 以 #3fa905 描边），内联后由 currentColor
  // 驱动颜色，因此能像 lucide 图标一样用 text-* 控制，不必再靠 filter 去饱和。
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={className}
      style={{ flexShrink: 0, display: "block" }}
    >
      <path d="M9 3v3M6 6h15" />
      <rect x="4" y="6" width="14" height="10" rx="2" />
      <g fill="currentColor" stroke="none">
        <rect x="7.3" y="8.4" width="2.4" height="5.2" rx="1.2" />
        <rect x="12.3" y="8.4" width="2.4" height="5.2" rx="1.2" />
      </g>
      <path d="M4 14v5a2 2 0 0 0 2 2m12-7v5a2 2 0 0 1-2 2M11 18v3" />
      <path d="M7 16h8a3 3 0 0 1-3 3h-2a3 3 0 0 1-3-3Z" fill="currentColor" stroke="none" />
    </svg>
  );
}
