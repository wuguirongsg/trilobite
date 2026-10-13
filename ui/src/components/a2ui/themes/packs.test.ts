import { describe, expect, it } from "vitest";

import {
  CHECKS,
  ROLES,
  THEME_PACKS,
  type PaletteBlock,
  packSelector,
  paletteChecks,
  renderThemeCss,
  themeFailures,
  wcagContrast,
} from "./packs";
import { styleProfileForTheme } from "./recipes";

/** 与 sidecar 契约 `sidecar/tlb_agent/a2ui/catalog.py` 的 THEME_PACKS 一一对应。 */
const CONTRACT_KEYS = [
  "neutral",
  "editorial",
  "celebratory",
  "serious",
  "nature",
  "technical",
  "urgent",
  "playful",
  "calm",
  "premium",
];

/** 所有对比度项都通过的合成色板（前景纯黑、背景纯白，21:1）。 */
function passingVars(): Record<string, string> {
  const vars: Record<string, string> = Object.fromEntries(ROLES.map(([cssVar]) => [cssVar, "#ffffff"]));
  for (const rule of CHECKS) {
    vars[rule.fg] = "#000000";
    vars[rule.bg] = "#ffffff";
  }
  // Accent colors are both text on shallow surfaces and filled backgrounds.
  vars["--ink-primary"] = "#000000";
  vars["--ink-on-primary"] = "#ffffff";
  vars["--ink-secondary"] = "#000000";
  vars["--ink-on-secondary"] = "#ffffff";
  vars["--ink-tertiary"] = "#000000";
  vars["--ink-on-tertiary"] = "#ffffff";
  return vars;
}

function syntheticBlock(pack: string, mode: "light" | "dark", vars: Record<string, string>): PaletteBlock {
  return {
    pack,
    label: pack,
    note: "",
    mode,
    selector: packSelector(pack, mode),
    seed: "#000000",
    variant: "tonalSpot",
    vars,
    checks: paletteChecks(vars),
  };
}

// 注：读 App.css、扫描源码树、真实色板派生之类的结构性门禁放在
// scripts/gen-a2ui-themes.ts（跑在构建链最前面，失败即中断），此处只测纯逻辑。

describe("主题包：与契约一致", () => {
  it("主题 key 与 sidecar 契约白名单完全一致", () => {
    expect(THEME_PACKS.map((pack) => pack.key).sort()).toEqual([...CONTRACT_KEYS].sort());
  });

  it("10 个主题的 key / 种子色互不重复（复制粘贴漏改会被拦下）", () => {
    expect(new Set(THEME_PACKS.map((pack) => pack.key)).size).toBe(THEME_PACKS.length);
    expect(new Set(THEME_PACKS.map((pack) => pack.seed)).size).toBe(THEME_PACKS.length);
  });

  it("每套语义色板都映射到完整视觉配方，未知主题安全回退", () => {
    expect(THEME_PACKS.map((pack) => styleProfileForTheme(pack.key))).toEqual([
      "neutral", "editorial", "playful", "editorial", "neutral",
      "technical", "technical", "playful", "neutral", "editorial",
    ]);
    expect(styleProfileForTheme("app")).toBe("neutral");
    expect(styleProfileForTheme("invalid")).toBe("neutral");
  });

  it("色角色变量名与关联规则都唯一，不重复声明", () => {
    const varNames = ROLES.map(([cssVar]) => cssVar);
    expect(new Set(varNames).size).toBe(varNames.length);
    expect(new Set(CHECKS.map((rule) => rule.label)).size).toBe(CHECKS.length);
  });
});

describe("主题包：选择器只作用于 surface 包裹节点", () => {
  it("亮色直接命中包裹节点，暗色由祖先 .dark 限定", () => {
    expect(packSelector("editorial", "light")).toBe('[data-a2ui-theme="editorial"]');
    expect(packSelector("editorial", "dark")).toBe('.dark [data-a2ui-theme="editorial"]');
  });

  it("选择器不使用全局作用域（不得出现 :root / * / body）", () => {
    for (const pack of THEME_PACKS) {
      for (const mode of ["light", "dark"] as const) {
        const selector = packSelector(pack.key, mode);
        expect(selector).not.toMatch(/:root|\bbody\b|\*/);
      }
    }
  });
});

describe("主题包：CSS 呈现", () => {
  it("明暗两块都在、变量齐全、带「勿手改」抬头", () => {
    const vars = passingVars();
    const css = renderThemeCss([syntheticBlock("editorial", "light", vars), syntheticBlock("editorial", "dark", vars)]);
    expect(css).toContain("请勿手改");
    expect(css).toContain('[data-a2ui-theme="editorial"] {');
    expect(css).toContain('.dark [data-a2ui-theme="editorial"] {');
    for (const [cssVar] of ROLES) {
      expect(css).toContain(`${cssVar}: `);
    }
    expect(css.endsWith("}\n")).toBe(true);
  });
});

describe("主题包：对比度是硬门槛", () => {
  it("WCAG 实现本身正确（黑白 21:1、同色 1:1）", () => {
    expect(wcagContrast("#000000", "#ffffff")).toBeCloseTo(21, 1);
    expect(wcagContrast("#123456", "#123456")).toBeCloseTo(1, 5);
  });

  it("达标的色板没有失败项", () => {
    expect(themeFailures([syntheticBlock("editorial", "light", passingVars())])).toEqual([]);
  });

  it("坏色板会被抓出来——这就是「对比度不达标即构建失败」的机制本身", () => {
    const broken = { ...passingVars(), "--ink-on-surface": "#8a8a8a" };
    const failures = themeFailures([syntheticBlock("editorial", "light", broken)]);
    expect(failures.some((failure) => failure.includes("正文 / 表面") && failure.includes("< 4.5:1"))).toBe(true);
    expect(failures.some((failure) => failure.includes("正文 / 浅层容器"))).toBe(true);
  });
});


describe("主题包：四套视觉配方 × 十个主题", () => {
  it("四套配方都被用到——没有映射不到任何主题的死配方", () => {
    const used = new Set(THEME_PACKS.map((pack) => styleProfileForTheme(pack.key)));
    expect([...used].sort()).toEqual(["editorial", "neutral", "playful", "technical"]);
  });

  it("规模对得上：十个主题（× 明暗 = 二十套色板）× 二十条对比度规则", () => {
    expect(THEME_PACKS.length).toBe(10);
    expect(CHECKS.length).toBe(20);
  });
});
