/**
 * A2UI 语义主题包：**定义、对比度规则与 CSS 呈现**（纯逻辑，不依赖色彩库）。
 *
 * 设计要点（设计文档 §4.3.3）：
 *
 * 1. **构建期派生**：色彩算法（HCT / CAM16）只在构建时跑一次，产物是静态 CSS 变量；
 *    运行时不引入色彩库。（派生在 derive.ts，本文件保持纯逻辑、可被单测直接引用。）
 * 2. **只覆盖角色，不碰色号**：输出的是应用已有的语义变量名（App.css:554+），
 *    组件只认角色（primary / surface / on-surface…），不需要知道自己被哪个主题渲染。
 * 3. **作用域天然隔离**：变量直接声明在 surface 包裹节点上——它覆盖的是"继承来的"值，
 *    所以只影响该块界面，不需要额外隔离机制，也不会污染全应用。
 * 4. **对比度是硬门槛**：任何一套色板没过阈值就不许进构建（见 CHECKS / themeFailures）。
 *    这是"丰富但不失控"的保障：模型可以挑主题，但挑不出一块读不了的界面。
 */

export type PackMode = "light" | "dark";

export type VariantName =
  | "tonalSpot"
  | "content"
  | "expressive"
  | "fidelity"
  | "fruitSalad"
  | "monochrome"
  | "neutral"
  | "rainbow"
  | "vibrant";

export interface ThemePack {
  /** 与 sidecar 契约 `THEME_PACKS`（catalog.py）一一对应，不一致会被测试与校验器拦下 */
  key: string;
  label: string;
  /** 种子色：主题的"性格"来自种子 + 变体 */
  seed: string;
  variant: VariantName;
  note: string;
}

/** 语义 → seed + scheme 变体（设计文档 §4.3.3 的十类）。 */
export const THEME_PACKS: ThemePack[] = [
  // neutral 不是"灰调"，而是"应用默认调性"：未指定主题时用它，界面不该比应用本身更灰。
  { key: "neutral", label: "中性", seed: "#059669", variant: "tonalSpot", note: "跟应用同调，不额外表态时用它" },
  { key: "editorial", label: "社论", seed: "#8c2f39", variant: "content", note: "低彩度深红，像纸质刊物" },
  { key: "celebratory", label: "庆祝", seed: "#e8582b", variant: "vibrant", note: "高彩度橙红，有情绪" },
  { key: "serious", label: "严肃", seed: "#1f3a5f", variant: "content", note: "深蓝且克制，保留种子彩度" },
  { key: "nature", label: "自然", seed: "#2e7d32", variant: "tonalSpot", note: "草木绿" },
  { key: "technical", label: "技术", seed: "#0369a1", variant: "fidelity", note: "高保真蓝，像仪表盘" },
  { key: "urgent", label: "紧急", seed: "#c62828", variant: "vibrant", note: "警示红，用于必须立刻看的" },
  { key: "playful", label: "俏皮", seed: "#7c3aed", variant: "fruitSalad", note: "紫罗兰，色域跳脱" },
  { key: "calm", label: "平静", seed: "#0f766e", variant: "tonalSpot", note: "青绿，低刺激" },
  { key: "premium", label: "精致", seed: "#4a3b78", variant: "content", note: "深紫，偏沉" },
];

/** 输出变量 ← M3 动态色角色。变量名必须与应用 App.css 的 `--ink-*` 完全一致（脚本有门禁）。 */
export const ROLES: [string, string][] = [
  ["--ink-primary", "primary"],
  ["--ink-on-primary", "onPrimary"],
  ["--ink-primary-container", "primaryContainer"],
  ["--ink-on-primary-container", "onPrimaryContainer"],
  ["--ink-primary-fixed-dim", "primaryFixedDim"],
  ["--ink-secondary", "secondary"],
  ["--ink-on-secondary", "onSecondary"],
  ["--ink-secondary-container", "secondaryContainer"],
  ["--ink-on-secondary-container", "onSecondaryContainer"],
  ["--ink-tertiary", "tertiary"],
  ["--ink-on-tertiary", "onTertiary"],
  ["--ink-background", "background"],
  ["--ink-on-background", "onBackground"],
  ["--ink-surface", "surface"],
  ["--ink-surface-dim", "surfaceDim"],
  ["--ink-surface-container-lowest", "surfaceContainerLowest"],
  ["--ink-surface-container-low", "surfaceContainerLow"],
  ["--ink-surface-container", "surfaceContainer"],
  ["--ink-surface-container-high", "surfaceContainerHigh"],
  ["--ink-surface-container-highest", "surfaceContainerHighest"],
  ["--ink-on-surface", "onSurface"],
  ["--ink-on-surface-variant", "onSurfaceVariant"],
  ["--ink-outline", "outline"],
  ["--ink-outline-variant", "outlineVariant"],
  ["--ink-error", "error"],
];

export interface ContrastRule {
  label: string;
  fg: string;
  bg: string;
  min: number;
}

/**
 * 对比度门槛：正文类 4.5:1（WCAG AA）、描边 3:1、装饰描边 1.4:1
 * （M3 里 outline-variant 只用于分隔线这类非信息性元素）。
 */
export const CHECKS: ContrastRule[] = [
  { label: "正文 / 表面", fg: "--ink-on-surface", bg: "--ink-surface", min: 4.5 },
  { label: "次要文字 / 表面", fg: "--ink-on-surface-variant", bg: "--ink-surface", min: 4.5 },
  { label: "次要文字 / 底层容器", fg: "--ink-on-surface-variant", bg: "--ink-surface-container-lowest", min: 4.5 },
  { label: "链接 / 表面", fg: "--ink-primary", bg: "--ink-surface", min: 4.5 },
  { label: "次色指标 / 表面", fg: "--ink-secondary", bg: "--ink-surface", min: 4.5 },
  { label: "第三色指标 / 表面", fg: "--ink-tertiary", bg: "--ink-surface", min: 4.5 },
  { label: "链接 / 底层容器", fg: "--ink-primary", bg: "--ink-surface-container-lowest", min: 4.5 },
  { label: "次要文字 / 容器", fg: "--ink-on-surface-variant", bg: "--ink-surface-container", min: 4.5 },
  { label: "正文 / 浅层容器", fg: "--ink-on-surface", bg: "--ink-surface-container-low", min: 4.5 },
  { label: "次要文字 / 浅层容器", fg: "--ink-on-surface-variant", bg: "--ink-surface-container-low", min: 4.5 },
  { label: "链接 / 浅层容器", fg: "--ink-primary", bg: "--ink-surface-container-low", min: 4.5 },
  { label: "正文 / 背景", fg: "--ink-on-background", bg: "--ink-background", min: 4.5 },
  { label: "主色上的文字", fg: "--ink-on-primary", bg: "--ink-primary", min: 4.5 },
  { label: "主色容器上的文字", fg: "--ink-on-primary-container", bg: "--ink-primary-container", min: 4.5 },
  { label: "次色上的文字", fg: "--ink-on-secondary", bg: "--ink-secondary", min: 4.5 },
  { label: "次色容器上的文字", fg: "--ink-on-secondary-container", bg: "--ink-secondary-container", min: 4.5 },
  { label: "第三色上的文字", fg: "--ink-on-tertiary", bg: "--ink-tertiary", min: 4.5 },
  { label: "错误色 / 表面", fg: "--ink-error", bg: "--ink-surface", min: 4.5 },
  { label: "描边 / 表面", fg: "--ink-outline", bg: "--ink-surface", min: 3 },
  { label: "装饰描边 / 表面", fg: "--ink-outline-variant", bg: "--ink-surface", min: 1.4 },
];

export interface ContrastResult {
  label: string;
  fg: string;
  bg: string;
  ratio: number;
  min: number;
  ok: boolean;
}

export interface PaletteBlock {
  pack: string;
  label: string;
  note: string;
  mode: PackMode;
  selector: string;
  seed: string;
  variant: VariantName;
  /** `--ink-*` → `#rrggbb` */
  vars: Record<string, string>;
  checks: ContrastResult[];
}

/** 从十六进制色算 WCAG 2.1 相对亮度。 */
export function relativeLuminance(hex: string): number {
  const value = Number.parseInt(hex.replace("#", ""), 16);
  const channels = [(value >> 16) & 255, (value >> 8) & 255, value & 255].map((channel) => {
    const srgb = channel / 255;
    return srgb <= 0.03928 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
  });
  const [r, g, b] = channels as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG 2.1 对比度（1~21）。校验的是**最终写进 CSS 的十六进制值**，不是中间色调。 */
export function wcagContrast(hexA: string, hexB: string): number {
  const a = relativeLuminance(hexA);
  const b = relativeLuminance(hexB);
  const [high, low] = a >= b ? [a, b] : [b, a];
  return (high + 0.05) / (low + 0.05);
}

export function paletteChecks(vars: Record<string, string>): ContrastResult[] {
  return CHECKS.map((rule) => {
    const fg = vars[rule.fg] as string;
    const bg = vars[rule.bg] as string;
    const ratio = wcagContrast(fg, bg);
    return { label: rule.label, fg, bg, ratio, min: rule.min, ok: ratio >= rule.min };
  });
}

/** 不达标项（空数组 = 全部通过）。构建脚本据此让构建失败。 */
export function themeFailures(blocks: PaletteBlock[]): string[] {
  const failures: string[] = [];
  for (const block of blocks) {
    for (const check of block.checks) {
      if (!check.ok) {
        failures.push(
          `${block.pack}/${block.mode}：${check.label} 对比度 ${check.ratio.toFixed(2)}:1 < ${check.min}:1（${check.fg} on ${check.bg}）`,
        );
      }
    }
  }
  return failures;
}

/** 明暗两套的选择器：亮色直接命中包裹节点；暗色由祖先 `.dark` 限定。 */
export function packSelector(packKey: string, mode: PackMode): string {
  return mode === "dark" ? `.dark [data-a2ui-theme="${packKey}"]` : `[data-a2ui-theme="${packKey}"]`;
}

export function renderThemeCss(blocks: PaletteBlock[]): string {
  const lines = [
    "/* 本文件由 `npm run gen:themes` 生成，请勿手改。",
    " * 来源：ui/src/components/a2ui/themes/packs.ts（10 个语义主题包 × 明暗两套）。",
    " * 派生方式：构建期用 @material/material-color-utilities 的 HCT，运行时零 JS 成本。",
    " * 作用域：变量直接声明在 surface 包裹节点上，只影响该块界面，不污染全应用；",
    " *         直接声明覆盖「继承来的」:root / .dark 值，所以不依赖导入顺序。",
    " */",
  ];
  for (const block of blocks) {
    lines.push("");
    lines.push(`/* ${block.pack}（${block.label}）· ${block.mode} · seed ${block.seed} · ${block.variant} · ${block.note} */`);
    lines.push(`${block.selector} {`);
    for (const [name, value] of Object.entries(block.vars)) lines.push(`  ${name}: ${value};`);
    lines.push("}");
  }
  return `${lines.join("\n")}\n`;
}
