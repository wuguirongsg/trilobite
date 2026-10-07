/** 宿主提供的 A2UI 装饰图形；模型生成的 JSON 不包含样式或图形指令。 */
import { useId } from "react";

export function A2uiStageArt() {
  const id = useId().replace(/:/g, "");
  const glow = `${id}-glow`;
  const blue = `${id}-blue`;
  const violet = `${id}-violet`;
  const prism = `${id}-prism`;

  return (
    <div className="a2ui-stage-art" aria-hidden="true">
      <svg viewBox="0 0 800 360" preserveAspectRatio="none" focusable="false">
        <defs>
          <radialGradient id={glow} cx="78%" cy="10%" r="75%">
            <stop stopColor="var(--a2ui-art-white)" stopOpacity=".96" />
            <stop offset="42%" stopColor="var(--a2ui-art-blue)" stopOpacity=".42" />
            <stop offset="100%" stopColor="var(--a2ui-art-violet)" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={blue} x1="0" y1="1" x2="1" y2="0">
            <stop stopColor="var(--a2ui-art-white)" stopOpacity=".25" />
            <stop offset="48%" stopColor="var(--a2ui-art-blue)" stopOpacity=".78" />
            <stop offset="100%" stopColor="var(--a2ui-art-violet)" stopOpacity=".46" />
          </linearGradient>
          <linearGradient id={violet} x1="0" y1="0" x2="1" y2="1">
            <stop stopColor="var(--a2ui-art-white)" stopOpacity=".8" />
            <stop offset="52%" stopColor="var(--a2ui-art-violet)" stopOpacity=".68" />
            <stop offset="100%" stopColor="var(--a2ui-art-blue)" stopOpacity=".28" />
          </linearGradient>
          <linearGradient id={prism} x1="0" y1="0" x2="1" y2="1">
            <stop stopColor="var(--a2ui-art-white)" stopOpacity=".9" />
            <stop offset="100%" stopColor="var(--a2ui-art-blue)" stopOpacity=".38" />
          </linearGradient>
        </defs>

        <rect width="800" height="360" fill={`url(#${glow})`} />
        <path d="M450 -44 820 12 706 228 476 194Z" fill={`url(#${blue})`} />
        <path d="M476 194 706 228 820 12 820 286 632 354Z" fill={`url(#${violet})`} />
        <path d="M450 -44 476 194 298 120Z" fill={`url(#${prism})`} />
        <path d="M476 194 632 354 336 318 298 120Z" fill={`url(#${blue})`} opacity=".52" />
        <path d="M706 228 820 286 632 354Z" fill="var(--a2ui-art-white)" opacity=".58" />
        <path d="M586 26 756 72 706 228 476 194Z" fill="none" stroke="var(--a2ui-art-edge)" strokeWidth="1" opacity=".55" />
        <path d="M298 120 476 194 632 354" fill="none" stroke="var(--a2ui-art-edge)" strokeWidth="1" opacity=".5" />
      </svg>
    </div>
  );
}
