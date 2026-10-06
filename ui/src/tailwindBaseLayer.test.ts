import { describe, expect, it } from "vitest";
// 本仓库没装 `@types/node`，`tsc` 不允许裸引 node 模块；但 vitest 跑在 node 里，运行时可用。
// 不用 `?raw` 导入 CSS：vitest 对 `.css?raw` 会返回空串（实测），拿不到源码。
// @ts-expect-error node:fs 无类型声明（未安装 @types/node）
import { readFileSync } from "node:fs";
// @ts-expect-error node:url 无类型声明（未安装 @types/node）
import { fileURLToPath } from "node:url";

/**
 * 守着一个**静默**失效点。
 *
 * Tailwind 的 `--tw-*` 默认值（`--tw-ordinal`、`--tw-translate-x`、`--tw-ring-color` …）
 * 需要 base 层才会输出。本仓库关掉了 `preflight`，reset 由 `App.css` 手工处理 ——
 * 但 `@tailwind base;` 这条指令不能跟着一起删：删了不报错、不警告，只会让
 * "工具类自己只设一个变量、其余靠拼"的那几族（`font-variant-numeric` / `transform` /
 * `filter` / `ring` / `shadow` 组合）在计算值阶段整条声明失效、静默回落初始值。
 *
 * R3-1 量 DOM 时发现 `tabular-nums` 的计算值是 `normal`，顺根追到这里。
 * 这条只是防回归；"变量真的生效"的证据是证据文档里的真实浏览器实测。
 */
const appCss = readFileSync(fileURLToPath(new URL("./App.css", import.meta.url)), "utf8");

describe("Tailwind base 层", () => {
  it("App.css 保留 @tailwind base 指令（--tw-* 默认值的唯一来源）", () => {
    expect(appCss).toMatch(/@tailwind\s+base\s*;/);
  });
});
