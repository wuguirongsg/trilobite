/**
 * 主题包色板**派生**：唯一依赖色彩库（`@material/material-color-utilities`）的地方。
 *
 * 只在构建期由 `scripts/gen-a2ui-themes.ts` 调用；绝不能被 `src/` 里的组件引用
 * （否则色彩算法会进运行时 bundle —— 脚本里有一道门禁钉住这件事）。
 * 纯逻辑（定义 / 对比度规则 / CSS 呈现）在 packs.ts，便于单测直接引用。
 */

import {
  Hct,
  MaterialDynamicColors,
  SchemeContent,
  SchemeExpressive,
  SchemeFidelity,
  SchemeFruitSalad,
  SchemeMonochrome,
  SchemeNeutral,
  SchemeRainbow,
  SchemeTonalSpot,
  SchemeVibrant,
  argbFromHex,
  hexFromArgb,
  type DynamicColor,
  type DynamicScheme,
} from "@material/material-color-utilities";

import {
  ROLES,
  THEME_PACKS,
  packSelector,
  paletteChecks,
  renderThemeCss,
  themeFailures,
  type PaletteBlock,
  type VariantName,
} from "./packs";

type SchemeCtor = new (
  sourceColorHct: Hct,
  isDark: boolean,
  contrastLevel: number,
) => DynamicScheme;

const VARIANTS: Record<VariantName, SchemeCtor> = {
  tonalSpot: SchemeTonalSpot,
  content: SchemeContent,
  expressive: SchemeExpressive,
  fidelity: SchemeFidelity,
  fruitSalad: SchemeFruitSalad,
  monochrome: SchemeMonochrome,
  neutral: SchemeNeutral,
  rainbow: SchemeRainbow,
  vibrant: SchemeVibrant,
};

const DYNAMIC_COLORS = MaterialDynamicColors as unknown as Record<string, DynamicColor>;

/** 10 个主题 × 明暗两套，共 20 套色板（对比度门槛由 themeFailures 判定）。 */
export function derivePalettes(): PaletteBlock[] {
  const blocks: PaletteBlock[] = [];
  for (const pack of THEME_PACKS) {
    for (const mode of ["light", "dark"] as const) {
      // contrastLevel = 0：M3 标准对比度档位（库内部会按 DynamicColor 的对照修正保证可读）
      const scheme = new VARIANTS[pack.variant](Hct.fromInt(argbFromHex(pack.seed)), mode === "dark", 0);
      const vars: Record<string, string> = {};
      for (const [cssVar, role] of ROLES) {
        const color = DYNAMIC_COLORS[role];
        if (!color) throw new Error(`色角色不存在：${role}（契约声明与色彩库版本不一致）`);
        vars[cssVar] = hexFromArgb(color.getArgb(scheme));
      }
      blocks.push({
        pack: pack.key,
        label: pack.label,
        note: pack.note,
        mode,
        selector: packSelector(pack.key, mode),
        seed: pack.seed,
        variant: pack.variant,
        vars,
        checks: paletteChecks(vars),
      });
    }
  }
  return blocks;
}

export function buildA2uiThemeCss(): { css: string; blocks: PaletteBlock[]; failures: string[] } {
  const blocks = derivePalettes();
  return { css: renderThemeCss(blocks), blocks, failures: themeFailures(blocks) };
}
