/**
 * 生成 A2UI 主题包色板 CSS —— 构建期的一步。
 *
 * - 产物：`src/components/a2ui/themes/packs.generated.css`（提交进仓库，便于复核 diff）
 * - 任一门禁不过 → 退出码 1，`npm run build` 随之失败（设计文档 §4.3.3 的硬要求）
 * - `--check` 只校验不写文件，用于快速验色
 *
 * 为什么先用 esbuild 打包再跑：`@material/material-color-utilities` 是纯 ESM 且内部用
 * 无扩展名相对导入（面向打包器设计），Node 原生 ESM 解析不了。打包只发生在构建机上。
 *
 * 为什么门禁放这里而不是单测：它们要读 App.css / 扫源码树 / 跑真实派生，属于**结构性**检查；
 * 放在构建链最前面、失败即中断，比"测试里失败"更硬，也免得 `src/` 下引入 node 类型。
 * 纯逻辑（对比度算法、选择器、CSS 呈现）由 themes/packs.test.ts 覆盖。
 */

import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { buildA2uiThemeCss } from "../src/components/a2ui/themes/derive";
import { ROLES, type PaletteBlock } from "../src/components/a2ui/themes/packs";

const srcRoot = join(process.cwd(), "src");
const target = join(srcRoot, "components", "a2ui", "themes", "packs.generated.css");

function fail(title: string, lines: string[]): never {
  console.error(`[a2ui] ${title}`);
  for (const line of lines) console.error(`  ✗ ${line}`);
  process.exit(1);
}

/** 门禁 1：色板必须覆盖 App.css 里定义的全部 `--ink-*` 角色，漏一个该角色就会沿用应用主题。 */
function assertAppCssRolesCovered(): number {
  const css = readFileSync(join(srcRoot, "App.css"), "utf8");
  const start = css.indexOf(":root {");
  const block = css.slice(start, css.indexOf("}", start));
  const declared = new Set(ROLES.map(([cssVar]) => cssVar));
  const roles = [...block.matchAll(/(--ink-[a-z-]+):/g)].map((match) => match[1] as string);
  const missing = roles.filter((name) => !declared.has(name));
  if (missing.length > 0) fail("App.css 里的色角色未被主题包覆盖：", missing);
  return roles.length;
}

/** 门禁 2：色彩算法只能被本脚本与 themes/ 引用——一旦被组件引用，它就会进运行时 bundle。 */
function assertLibraryStaysBuildTime(): void {
  const offenders: string[] = [];
  for (const relative of readdirSync(srcRoot, { recursive: true, encoding: "utf8" })) {
    if (!/\.(ts|tsx)$/.test(relative) || relative.includes("themes/")) continue;
    if (/themes\/packs["']|themes\/derive["']/.test(readFileSync(join(srcRoot, relative), "utf8"))) {
      offenders.push(relative);
    }
  }
  if (offenders.length > 0) fail("主题包模块被 themes/ 之外的文件引用（派生逻辑会进 bundle）：", offenders);
}

/**
 * 门禁 3：不同主题必须给出不同**强调色**——种子色写重复了就等于少做一个主题。
 *
 * 只查 `--ink-primary`，不查 `--ink-surface`：M3 的表面色由中性调派生，两个相近彩度的
 * 种子（如 editorial 与 urgent 都偏红）本就该得到几乎一样的中性表面；主题的辨识度
 * 来自强调色而不是表面色。（这一条最初写成"表面也必须不同"，被本门禁当场证伪。）
 */
function assertPacksAreDistinct(blocks: PaletteBlock[]): void {
  const light = blocks.filter((block) => block.mode === "light");
  const seen = new Map<string, string>();
  const duplicates: string[] = [];
  for (const block of light) {
    const value = block.vars["--ink-primary"] as string;
    const first = seen.get(value);
    if (first) duplicates.push(`${first} 与 ${block.pack} 的 --ink-primary 相同（${value}）`);
    else seen.set(value, block.pack);
  }
  if (duplicates.length > 0) fail("不同主题的强调色不应相同：", duplicates);
}

/** 门禁 4：`App.css` 必须保留 `@tailwind base;`。
 *
 *  `--tw-*` 默认值（`--tw-ordinal`、`--tw-translate-x`、`--tw-ring-color` …）随 base 层输出。
 *  本仓库 `preflight: false`，reset 一直由 App.css 手工处理——但那条指令不能跟着一起删：
 *  删了不报错、不警告，只会让"工具类自己只设一个变量、其余靠拼"的那几族
 *  （`font-variant-numeric` / `transform` / `filter` / `ring` / `shadow` 组合）在计算值阶段
 *  整条声明失效、静默回落初始值。R3-1 量 DOM 时发现 `tabular-nums` 的计算值是 `normal`，
 *  顺根追到这里（详见 docs/testing/2026-10-06-a2ui-r3-1-datatable.md「集中修」一节）。 */
function assertTailwindBaseLayerKept(): void {
  const css = readFileSync(join(srcRoot, "App.css"), "utf8");
  if (!/@tailwind\s+base\s*;/.test(css)) {
    fail("App.css 缺少 @tailwind base;（--tw-* 默认值随 base 层输出，删了会静默失效）：", [
      "补回该指令即可；preflight 仍按 tailwind.config.cjs 关闭，不会带进任何 reset",
    ]);
  }
}

assertLibraryStaysBuildTime();
assertTailwindBaseLayerKept();
const roleCount = assertAppCssRolesCovered();

const { css, blocks, failures } = buildA2uiThemeCss();

if (failures.length > 0) fail("主题包色板对比度不达标，构建终止：", failures);
assertPacksAreDistinct(blocks);

if (process.argv.includes("--check")) {
  console.log(`[a2ui] 色板校验通过：${blocks.length} 套 × ${blocks[0]?.checks.length ?? 0} 项对比度`);
  process.exit(0);
}

writeFileSync(target, css, "utf8");

const bodyRatios = blocks.flatMap((block) =>
  block.checks.filter((check) => check.min >= 4.5).map((check) => check.ratio),
);
console.log(
  `[a2ui] 已生成 ${blocks.length} 套色板（10 主题 × 明暗，覆盖 ${roleCount} 个色角色）→ src/components/a2ui/themes/packs.generated.css`,
);
console.log(`[a2ui] 对比度校验全部通过；正文类最紧的一处 ${Math.min(...bodyRatios).toFixed(2)}:1`);
