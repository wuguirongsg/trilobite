/** A2UI 容器组件（行 / 列 / 列表 / 卡片 / 标签页）。
 *
 * 视觉一律引用 tokens.ts 的令牌，不在这里写裸 class：同一语义必须长得一样。
 */

import { useState } from "react";
import type { ReactNode } from "react";
import type { A2uiNodeProps } from "../catalog";
import { safeLabel } from "../surfaceModel";
import {
  ACCENT,
  ALIGN,
  CARD_VARIANT,
  DEFAULT_ALIGN,
  DEFAULT_CARD_VARIANT,
  DEFAULT_SPACE,
  SHAPE,
  SPACE,
  STATE_LAYER,
  TEXT,
} from "../tokens";

function spaceClass(value: unknown): string {
  return SPACE[typeof value === "string" ? value : ""] ?? SPACE[DEFAULT_SPACE]!;
}

function alignClass(value: unknown): string {
  return ALIGN[typeof value === "string" ? value : ""] ?? ALIGN[DEFAULT_ALIGN]!;
}

export function A2uiRow({ props, childNodes }: A2uiNodeProps): ReactNode {
  return (
    <div
      className={`a2ui-row flex flex-row ${spaceClass(props.gap)} ${alignClass(props.align)} ${
        props.wrap ? "flex-wrap" : "flex-nowrap"
      }`}
    >
      {childNodes}
    </div>
  );
}

export function A2uiColumn({ props, childNodes }: A2uiNodeProps): ReactNode {
  return (
    <div className={`flex flex-col ${spaceClass(props.gap)} ${alignClass(props.align)}`}>
      {childNodes}
    </div>
  );
}

const DENSITY: Record<string, string> = {
  compact: "py-1",
  standard: "py-2",
  comfortable: "py-3",
};

export function A2uiList({ props, childNodes }: A2uiNodeProps): ReactNode {
  const density = DENSITY[typeof props.density === "string" ? props.density : ""] ?? DENSITY.standard!;
  return (
    // preflight 关闭：ul 的浏览器默认圆点与 40px 缩进必须显式重置，段落的默认外边距也要压掉，
    // 否则条目会渲染成「markdown 项目符号」，density 也完全不起作用
    <ul className="m-0 flex list-none flex-col divide-y divide-outline-variant/50 p-0">
      {childNodes.map((node, index) => (
        // 子节点是纯展示结构，索引即身份（A2UI 侧用组件 id 定位，这里只做渲染分隔）
        <li key={index} className={`${density} first:pt-0 last:pb-0 [&_p]:my-0`}>
          {node}
        </li>
      ))}
    </ul>
  );
}

export function A2uiCard({ props, childNodes }: A2uiNodeProps): ReactNode {
  const variant =
    CARD_VARIANT[typeof props.variant === "string" ? props.variant : ""] ?? CARD_VARIANT[DEFAULT_CARD_VARIANT]!;
  const title = typeof props.title === "string" ? props.title : "";
  return (
    <section className={`a2ui-card flex flex-col gap-2 ${SHAPE.m} p-3.5 ${variant}`} data-a2ui-card-variant={typeof props.variant === "string" ? props.variant : DEFAULT_CARD_VARIANT}>
      {/* preflight 关闭：h4 的浏览器默认外边距会把分组间距撑得很大，必须显式 m-0 */}
      {title ? <h4 className={`a2ui-card-title m-0 ${TEXT.title.m} text-on-surface`}>{title}</h4> : null}
      {childNodes}
    </section>
  );
}

/** L1 本地交互：切换标签只改本地状态，不联网、不进上下文、不消耗模型。 */
export function A2uiTabs({ props, childNodes }: A2uiNodeProps): ReactNode {
  const titles = Array.isArray(props.titles)
    ? props.titles.map((item) => safeLabel(item, 40)).slice(0, 8)
    : [];
  const initial = typeof props.selected === "number" && props.selected >= 0 ? props.selected : 0;
  const [selected, setSelected] = useState(() => Math.min(initial, Math.max(titles.length - 1, 0)));
  if (titles.length === 0) return <>{childNodes}</>;
  const active = Math.min(selected, titles.length - 1);
  return (
    <div className="flex flex-col gap-3">
      <div role="tablist" className="flex flex-wrap gap-1 border-b border-outline-variant">
        {titles.map((title, index) => (
          <button
            key={`${title}-${index}`}
            type="button"
            role="tab"
            aria-selected={index === active}
            onClick={() => setSelected(index)}
            className={`-mb-px border-b-2 px-3 py-1.5 transition-colors ${TEXT.label.l} ${
              index === active
                ? `${ACCENT.indicator} ${ACCENT.text}`
                : `border-transparent text-on-surface-variant ${STATE_LAYER}`
            }`}
          >
            {title}
          </button>
        ))}
      </div>
      <div role="tabpanel">{childNodes[active] ?? null}</div>
    </div>
  );
}
