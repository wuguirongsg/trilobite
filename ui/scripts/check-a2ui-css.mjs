#!/usr/bin/env node
/** A2UI 交互反馈的 CSS 不变量检查（REQ-74 / feat-a2ui-expressive-tokens）。
 *
 * 为什么放在脚本而不是单测里：前端 tsconfig 只 include `src`、且没有 node 类型，
 * 而 vitest 默认把 CSS 模块替换为空串——单测拿不到 CSS 原文。这个脚本用 node 直接读文件，
 * 既能钉住不变量，也不用为此改前端类型配置。
 *
 * 用法：node ui/scripts/check-a2ui-css.mjs    （非零退出码即失败）
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const uiRoot = path.resolve(here, "..");
const a2uiDir = path.join(uiRoot, "src/components/a2ui");

const failures = [];
const check = (name, ok, detail = "") => {
  if (!ok) failures.push(`${name}${detail ? ` — ${detail}` : ""}`);
};

const css = readFileSync(path.join(a2uiDir, "themes/recipes.css"), "utf8");
const tokens = readFileSync(path.join(a2uiDir, "tokens.ts"), "utf8");

// ── 1. 焦点环：令牌与 CSS 必须同值，且类名只此一处定义 ─────────────────────────
const ringMatch = /export const FOCUS_RING\s*=\s*\n?\s*"([^"]+)"/.exec(tokens);
check("tokens.ts 导出了 FOCUS_RING", Boolean(ringMatch));
const ring = ringMatch?.[1] ?? "";
for (const part of [
  "focus-visible:outline",
  "focus-visible:outline-2",
  "focus-visible:outline-offset-2",
  "focus-visible:outline-primary",
]) {
  check(`FOCUS_RING 含 ${part}`, ring.includes(part));
}

const cssRings = [...css.matchAll(/:focus-visible[^{]*\{([^}]*)\}/g)].map((match) => match[1]);
check("recipes.css 里有 focus-visible 规则", cssRings.length >= 2, `找到 ${cssRings.length} 条`);
for (const body of cssRings) {
  check("CSS 焦点环为 2px 主色", /outline:\s*2px solid var\(--ink-primary\)/.test(body), body.trim());
  check("CSS 焦点环偏移 2px", /outline-offset:\s*2px/.test(body), body.trim());
}

// 单一出处：除 tokens.ts 的令牌定义外，其它文件不得再手写 focus-visible 类名。
const handwritten = [];
const walk = (dir) => {
  for (const entry of readdirSync(dir)) {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) {
      walk(full);
      continue;
    }
    if (!/\.(ts|tsx)$/.test(entry) || entry.endsWith(".test.ts") || entry.endsWith(".test.tsx")) continue;
    if (path.basename(full) === "tokens.ts") continue;
    const source = readFileSync(full, "utf8");
    const hits = [...source.matchAll(/focus-visible:outline-/g)].length;
    if (hits > 0) handwritten.push(`${path.relative(uiRoot, full)} × ${hits}`);
  }
};
walk(a2uiDir);
check("焦点环类名只由 FOCUS_RING 提供", handwritten.length === 0, handwritten.join(", "));

// ── 2. 涟漪：装饰层不得拦指针 ─────────────────────────────────────────────────
check("涟漪层 pointer-events: none", /\.a2ui-ripple-layer\s*\{[^}]*pointer-events:\s*none/.test(css));
check("涟漪本体 pointer-events: none", /\.a2ui-ripple\s*\{[^}]*pointer-events:\s*none/.test(css));

// ── 3. 涟漪动画：时长可配 + 有关键帧 + 减少动效时不播 ──────────────────────────
check("涟漪时长用变量控制", css.includes("--a2ui-ripple-duration"));
check("存在涟漪关键帧", /@keyframes a2ui-ripple-out/.test(css));
check(
  "减少动效时不播涟漪",
  /@media \(prefers-reduced-motion: reduce\) \{\s*\.a2ui-surface \.a2ui-ripple \{ display: none; \}/.test(css),
);

// ── 输出 ─────────────────────────────────────────────────────────────────────
// ── 4. 四套视觉配方：非默认的三套必须在 CSS 里真有规则（否则配方是死值）──────────
for (const style of ["editorial", "technical", "playful"]) {
  check(
    `recipes.css 有 [data-a2ui-style="${style}"] 规则`,
    css.includes(`[data-a2ui-style="${style}"]`),
  );
}

if (failures.length > 0) {
  console.error("check-a2ui-css 失败：");
  for (const failure of failures) console.error(`  ✗ ${failure}`);
  process.exit(1);
}
console.log(`check-a2ui-css 通过：焦点环单一出处 + CSS 与令牌同值（${cssRings.length} 条规则）；涟漪不拦指针、减少动效不播。`);
