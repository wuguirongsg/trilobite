import type { NoteColor, PaperStyle } from "../../types";

// 笔记颜色选项、装饰性背景纸张选项与对应的 CSS 背景。从 Editor.tsx 抽离，行为保持一致。

export const NOTE_COLORS: { value: NoteColor; hex: string }[] = [
  { value: "red",    hex: "#C4614A" },
  { value: "orange", hex: "#D0844A" },
  { value: "yellow", hex: "#C2A840" },
  { value: "green",  hex: "#7A8C3A" },
  { value: "cyan",   hex: "#3D8A7A" },
  { value: "blue",   hex: "#5B7DA8" },
  { value: "purple", hex: "#7B6A9A" },
  { value: "gray",   hex: "#9A8070" },
];

export const PAPER_OPTIONS: { value: PaperStyle; label: string; icon: React.ReactNode }[] = [
  {
    value: "lined",
    label: "条纹",
    icon: (
      <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
        <line x1="1" y1="4" x2="13" y2="4"/><line x1="1" y1="8" x2="13" y2="8"/><line x1="1" y1="12" x2="13" y2="12"/>
      </svg>
    ),
  },
  {
    value: "grid",
    label: "格子",
    icon: (
      <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.2">
        <line x1="1" y1="5" x2="13" y2="5"/><line x1="1" y1="9" x2="13" y2="9"/>
        <line x1="5" y1="1" x2="5" y2="13"/><line x1="9" y1="1" x2="9" y2="13"/>
      </svg>
    ),
  },
  {
    value: "dot",
    label: "点阵",
    icon: (
      <svg width="14" height="14" viewBox="0 0 14 14" fill="currentColor">
        <circle cx="3" cy="3" r="1.2"/><circle cx="7" cy="3" r="1.2"/><circle cx="11" cy="3" r="1.2"/>
        <circle cx="3" cy="7" r="1.2"/><circle cx="7" cy="7" r="1.2"/><circle cx="11" cy="7" r="1.2"/>
        <circle cx="3" cy="11" r="1.2"/><circle cx="7" cy="11" r="1.2"/><circle cx="11" cy="11" r="1.2"/>
      </svg>
    ),
  },
  {
    value: "cornell",
    label: "康奈尔",
    icon: (
      <svg width="14" height="14" viewBox="0 0 14 14" fill="none" strokeLinecap="round">
        <line x1="4" y1="1" x2="4" y2="13" stroke="#C4614A" strokeWidth="1.5"/>
        <line x1="6" y1="4" x2="13" y2="4" stroke="currentColor" strokeWidth="1.2"/>
        <line x1="6" y1="8" x2="13" y2="8" stroke="currentColor" strokeWidth="1.2"/>
        <line x1="1" y1="11" x2="13" y2="11" stroke="#C4614A" strokeWidth="1" strokeOpacity="0.6"/>
      </svg>
    ),
  },
];

export function getPaperBg(paper: PaperStyle | undefined, dark: boolean, scale = 1): React.CSSProperties {
  const unit = (px: number) => {
    const value = Math.max(0.5, px * scale);
    return `${Number.isInteger(value) ? value : value.toFixed(2)}px`;
  };
  const line = dark ? "rgba(200,190,175,0.1)" : "rgba(120,100,80,0.11)";
  const rule = dark ? "rgba(196,97,74,0.35)" : "rgba(196,97,74,0.25)";
  switch (paper) {
    case "lined":
      return { backgroundImage: `repeating-linear-gradient(transparent 0px, transparent ${unit(27)}, ${line} ${unit(27)}, ${line} ${unit(28)})` };
    case "grid":
      return {
        backgroundImage: [
          `repeating-linear-gradient(transparent 0px, transparent ${unit(23)}, ${line} ${unit(23)}, ${line} ${unit(24)})`,
          `repeating-linear-gradient(90deg, transparent 0px, transparent ${unit(23)}, ${line} ${unit(23)}, ${line} ${unit(24)})`,
        ].join(", "),
      };
    case "dot":
      return {
        backgroundImage: `radial-gradient(circle, ${dark ? "rgba(200,190,175,0.2)" : "rgba(120,100,80,0.18)"} ${unit(1)}, transparent ${unit(1)})`,
        backgroundSize: `${unit(24)} ${unit(24)}`,
      };
    case "cornell":
      return {
        backgroundImage: [
          `linear-gradient(90deg, transparent 29.5%, ${rule} 29.5%, ${rule} calc(29.5% + 1.5px), transparent calc(29.5% + 1.5px))`,
          `repeating-linear-gradient(transparent 0px, transparent ${unit(27)}, ${line} ${unit(27)}, ${line} ${unit(28)})`,
        ].join(", "),
      };
    default:
      return {};
  }
}
