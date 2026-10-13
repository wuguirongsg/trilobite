/** Shell appearance customisation (not note typography). */

import { detectPlatformKind } from "../utils/platform";

export interface CustomAppearanceColors {
  background: string;
  surface: string;
  primary: string;
  onPrimary: string;
  onSurface: string;
  onSurfaceVariant: string;
  outline: string;
  error: string;
}

export interface CustomAppearance {
  colors: CustomAppearanceColors;
  ui: {
    fontFamily: string;
    fontSize: number;
  };
}

const DEFAULT_UI_FONT_DESKTOP =
  "'StyreneB', 'Inter', 'Noto Sans SC', 'PingFang SC', 'Hiragino Sans', system-ui, sans-serif";

/** Windows 默认 UI 字体栈：中文交给系统原生「微软雅黑 UI」，拉丁用随包 Inter 子集。
 *  必须与 App.css 的 `:root[data-platform="windows"]` 保持一致——自定义主题下
 *  这里会以行内样式写到 html 上，优先级高于那条 CSS 覆盖。 */
const DEFAULT_UI_FONT_WINDOWS =
  "'Trilobite Shell Latin', 'Microsoft YaHei UI', 'Microsoft YaHei', '微软雅黑', 'Segoe UI Variable Text', 'Segoe UI', system-ui, sans-serif";

const DEFAULT_UI_FONT =
  typeof navigator !== "undefined" && detectPlatformKind() === "windows"
    ? DEFAULT_UI_FONT_WINDOWS
    : DEFAULT_UI_FONT_DESKTOP;

/** Core colors matching App.css :root / .dark / Vivid for “import from preset”. */
export const PRESET_CORE_COLORS = {
  light: {
    background: "#f8fafc",
    surface: "#ffffff",
    primary: "#059669",
    onPrimary: "#ffffff",
    onSurface: "#0f172a",
    onSurfaceVariant: "#334155",
    outline: "#cbd5e1",
    error: "#ba1a1a",
  } satisfies CustomAppearanceColors,
  dark: {
    background: "#070a0e",
    surface: "#0b1017",
    primary: "#00ff9d",
    onPrimary: "#070a0e",
    onSurface: "#e2e8f0",
    onSurfaceVariant: "#8b949e",
    outline: "rgba(0, 255, 157, 0.18)",
    error: "#ff5555",
  } satisfies CustomAppearanceColors,
  cyberpunk: {
    background: "#faf9f5",
    surface: "#efe9de",
    primary: "#cc785c",
    onPrimary: "#ffffff",
    onSurface: "#141413",
    onSurfaceVariant: "#5d5b55",
    outline: "#918b81",
    error: "#c64545",
  } satisfies CustomAppearanceColors,
} as const;

export const defaultCustomAppearance = (): CustomAppearance => ({
  colors: { ...PRESET_CORE_COLORS.light },
  ui: {
    fontFamily: DEFAULT_UI_FONT,
    fontSize: 14,
  },
});

const INLINE_TOKEN_KEYS = [
  "--ink-primary",
  "--ink-on-primary",
  "--ink-primary-container",
  "--ink-on-primary-container",
  "--ink-primary-fixed-dim",
  "--ink-secondary",
  "--ink-on-secondary",
  "--ink-secondary-container",
  "--ink-tertiary",
  "--ink-on-tertiary",
  "--ink-background",
  "--ink-on-background",
  "--ink-surface",
  "--ink-surface-dim",
  "--ink-surface-container-lowest",
  "--ink-surface-container-low",
  "--ink-surface-container",
  "--ink-surface-container-high",
  "--ink-surface-container-highest",
  "--ink-on-surface",
  "--ink-on-surface-variant",
  "--ink-outline",
  "--ink-outline-variant",
  "--ink-error",
  "--inknode-canvas",
  "--inknode-surface-soft",
  "--inknode-surface-card",
  "--inknode-hairline",
  "--inknode-ink",
  "--inknode-body",
  "--inknode-muted",
  "--inknode-coral",
  "--inknode-coral-active",
  "--inknode-dark",
  "--inknode-dark-soft",
  "--inknode-note-meta",
  "--inknode-note-tag",
] as const;

/** Relative luminance 0–1; threshold ~0.45 → treat as light. */
export function isDarkBackground(hex: string): boolean {
  const rgb = parseHex(hex);
  if (!rgb) return true;
  const [r, g, b] = rgb.map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  const L = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return L < 0.45;
}

function parseHex(hex: string): [number, number, number] | null {
  const m = hex.trim().match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
  if (!m) return null;
  let h = m[1];
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
}

function mix(a: string, b: string, t: number): string {
  const A = parseHex(a);
  const B = parseHex(b);
  if (!A || !B) return a;
  const c = A.map((v, i) => Math.round(v * (1 - t) + B[i] * t));
  return `#${c.map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}

/** Map core 8 colors → full --ink-* / --inknode-* set. */
export function deriveTokenMap(colors: CustomAppearanceColors): Record<string, string> {
  const { background, surface, primary, onPrimary, onSurface, onSurfaceVariant, outline, error } =
    colors;
  const dark = isDarkBackground(background);
  const surfaceLow = mix(background, surface, 0.55);
  const surfaceMid = surface;
  const surfaceHigh = mix(surface, onSurface, dark ? 0.12 : 0.08);
  const surfaceHighest = mix(surface, onSurface, dark ? 0.18 : 0.14);
  const surfaceLowest = dark ? mix(background, "#000000", 0.35) : "#ffffff";
  const surfaceDim = dark ? mix(background, "#000000", 0.2) : mix(background, outline, 0.35);
  const primaryContainer = mix(primary, surface, dark ? 0.55 : 0.35);
  const onPrimaryContainer = dark ? mix(primary, onSurface, 0.35) : mix(primary, onSurface, 0.15);
  const secondary = dark ? "#a78bfa" : "#5b4fcf";
  const tertiary = dark ? "#ff4ecd" : "#c026a0";
  const outlineVariant = mix(outline, surface, 0.45);

  return {
    "--ink-primary": primary,
    "--ink-on-primary": onPrimary,
    "--ink-primary-container": primaryContainer,
    "--ink-on-primary-container": onPrimaryContainer,
    "--ink-primary-fixed-dim": mix(primary, onSurface, 0.35),
    "--ink-secondary": secondary,
    "--ink-on-secondary": onPrimary,
    "--ink-secondary-container": mix(secondary, surface, 0.5),
    "--ink-tertiary": tertiary,
    "--ink-on-tertiary": onPrimary,
    "--ink-background": background,
    "--ink-on-background": onSurface,
    "--ink-surface": surface,
    "--ink-surface-dim": surfaceDim,
    "--ink-surface-container-lowest": surfaceLowest,
    "--ink-surface-container-low": surfaceLow,
    "--ink-surface-container": surfaceMid,
    "--ink-surface-container-high": surfaceHigh,
    "--ink-surface-container-highest": surfaceHighest,
    "--ink-on-surface": onSurface,
    "--ink-on-surface-variant": onSurfaceVariant,
    "--ink-outline": outline,
    "--ink-outline-variant": outlineVariant,
    "--ink-error": error,
    "--inknode-canvas": background,
    "--inknode-surface-soft": surfaceLow,
    "--inknode-surface-card": surfaceMid,
    "--inknode-hairline": outlineVariant,
    "--inknode-ink": onSurface,
    "--inknode-body": mix(onSurface, onSurfaceVariant, 0.35),
    "--inknode-muted": onSurfaceVariant,
    "--inknode-coral": primary,
    "--inknode-coral-active": mix(primary, onSurface, 0.25),
    "--inknode-dark": background,
    "--inknode-dark-soft": surfaceLow,
    "--inknode-note-meta": onSurfaceVariant,
    "--inknode-note-tag": primary,
  };
}

export function applyCustomAppearance(appearance: CustomAppearance): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  const tokens = deriveTokenMap(appearance.colors);
  for (const [key, value] of Object.entries(tokens)) {
    root.style.setProperty(key, value);
  }
  root.style.fontFamily = appearance.ui.fontFamily;
  root.style.fontSize = `${appearance.ui.fontSize}px`;
}

export function clearCustomAppearanceInline(): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  for (const key of INLINE_TOKEN_KEYS) {
    root.style.removeProperty(key);
  }
  root.style.removeProperty("font-family");
  root.style.removeProperty("font-size");
}

export function loadCustomAppearance(): CustomAppearance {
  if (typeof localStorage === "undefined") return defaultCustomAppearance();
  try {
    const raw = localStorage.getItem("tlb:custom-appearance:v1");
    if (!raw) return defaultCustomAppearance();
    const parsed = JSON.parse(raw) as Partial<CustomAppearance>;
    const d = defaultCustomAppearance();
    return {
      colors: { ...d.colors, ...(parsed.colors ?? {}) },
      ui: { ...d.ui, ...(parsed.ui ?? {}) },
    };
  } catch {
    return defaultCustomAppearance();
  }
}

export function saveCustomAppearance(appearance: CustomAppearance): void {
  if (typeof localStorage === "undefined") return;
  localStorage.setItem("tlb:custom-appearance:v1", JSON.stringify(appearance));
}
