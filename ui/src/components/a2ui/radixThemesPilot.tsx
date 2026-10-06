/** R1 试点：把 Radix Themes 的 `<Theme>` 只挂在 A2UI surface 外面。
 *
 * 这个模块**只允许被动态 import**（见 `A2uiSurface.tsx` 的 `VITE_A2UI_RADIX_THEMES` 开关）：
 * 方案 §6 要求「Themes 从 devDependency 移至 runtime dependency 只发生在 R1 通过后」，
 * 所以开关关闭时这段代码连它的 CSS 一起不进产物；打开时才作为独立 chunk 加载。
 *
 * 试点范围（方案 §3，刻意收窄）：
 * - 只接两个代表包：neutral / technical；其余包（editorial / playful / celebratory …）
 *   继续走 A2UI 自有配方，不做半套映射。
 * - `appearance` 跟随应用已解析的明暗（`themeStore.resolved`），不自行探测。
 * - `radius` / `scaling` 保持中性与 100%：方案明确 95% 只是「已测候选」，
 *   不是缩小全部文本的手段。
 * - 颜色映射写在 `radixThemesPilot.css`，按 Themes 的色阶语义（9=实色、4=淡底、
 *   11/12=文字、6/8=边界）逐角色给出，而不是把 `--ink-primary` 一赋了事。
 */

import type { ComponentProps, ReactNode } from "react";
import { Theme } from "@radix-ui/themes";
import { useThemeStore } from "../../stores/themeStore";
import "@radix-ui/themes/styles.css";
import "./radixThemesPilot.css";

type RadixThemeProps = ComponentProps<typeof Theme>;

/** 语义包 → Themes 的 accent / gray。灰阶按包本身的色偏选：
 *  neutral 的灰带绿（#f0f5ef），technical 的灰带蓝（#f2f3f9），选 sage / slate 才同调。 */
const PILOT_PACKS: Record<string, Pick<RadixThemeProps, "accentColor" | "grayColor">> = {
  neutral: { accentColor: "grass", grayColor: "sage" },
  technical: { accentColor: "blue", grayColor: "slate" },
};

export function A2uiRadixThemeScope({
  themeId,
  children,
}: {
  themeId: string;
  children: ReactNode;
}): ReactNode {
  const resolved = useThemeStore((state) => state.resolved);
  const pack = PILOT_PACKS[themeId];
  // 不在试点名单里的包原样返回：宁可完全不接，也不做半套映射后再宣称一致。
  if (!pack) return <>{children}</>;
  return (
    <Theme
      appearance={resolved}
      accentColor={pack.accentColor}
      grayColor={pack.grayColor}
      radius="medium"
      scaling="100%"
      // 注意：`@radix-ui/themes@3.3.0` 的公开 `Theme` 内部**强制 isRoot: true**，
      // 不暴露 `isRoot` 属性（类型上也确认过）。于是包裹层会被加上 `min-height: 100vh`，
      // 且 `data-is-root-theme="true"` 会让 `:root:where(:has(...))` 那两条规则命中 <html>。
      // 这两条只能用 CSS 抵消，见 radixThemesPilot.css 顶部。
      className="a2ui-radix-scope"
    >
      {children}
    </Theme>
  );
}
