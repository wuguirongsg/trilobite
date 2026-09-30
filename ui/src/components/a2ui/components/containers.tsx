/** A2UI 容器组件（行 / 列 / 列表 / 卡片 / 标签页）。 */

import { useState } from "react";
import type { ReactNode } from "react";
import type { A2uiNodeProps } from "../catalog";
import { safeLabel } from "../surfaceModel";

const GAPS: Record<string, string> = {
  none: "gap-0",
  xs: "gap-1",
  s: "gap-2",
  m: "gap-3",
  l: "gap-5",
  xl: "gap-7",
};

const ALIGNS: Record<string, string> = {
  start: "items-start",
  center: "items-center",
  end: "items-end",
  stretch: "items-stretch",
};

function gapClass(value: unknown): string {
  return GAPS[typeof value === "string" ? value : ""] ?? GAPS.m!;
}

function alignClass(value: unknown): string {
  return ALIGNS[typeof value === "string" ? value : ""] ?? ALIGNS.stretch!;
}

export function A2uiRow({ props, childNodes }: A2uiNodeProps): ReactNode {
  return (
    <div
      className={`flex flex-row ${gapClass(props.gap)} ${alignClass(props.align)} ${
        props.wrap ? "flex-wrap" : "flex-nowrap"
      }`}
    >
      {childNodes}
    </div>
  );
}

export function A2uiColumn({ props, childNodes }: A2uiNodeProps): ReactNode {
  return (
    <div className={`flex flex-col ${gapClass(props.gap)} ${alignClass(props.align)}`}>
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
    <ul className="flex flex-col divide-y divide-outline-variant/60">
      {childNodes.map((node, index) => (
        // 子节点是纯展示结构，索引即身份（A2UI 侧用组件 id 定位，这里只做渲染分隔）
        <li key={index} className={`${density} first:pt-0 last:pb-0`}>
          {node}
        </li>
      ))}
    </ul>
  );
}

const CARD_VARIANTS: Record<string, string> = {
  elevated: "bg-surface shadow-sm border border-outline-variant/40",
  filled: "bg-surface-container-high border border-transparent",
  outlined: "bg-surface border border-outline-variant",
};

export function A2uiCard({ props, childNodes }: A2uiNodeProps): ReactNode {
  const variant = CARD_VARIANTS[typeof props.variant === "string" ? props.variant : ""] ?? CARD_VARIANTS.filled!;
  const title = typeof props.title === "string" ? props.title : "";
  return (
    <section className={`flex flex-col gap-2 rounded-lg p-3 ${variant}`}>
      {title ? (
        <h4 className="text-xs font-semibold text-on-surface">{title}</h4>
      ) : null}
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
    <div className="flex flex-col gap-2">
      <div role="tablist" className="flex flex-wrap gap-1 border-b border-outline-variant/60 pb-1">
        {titles.map((title, index) => (
          <button
            key={`${title}-${index}`}
            type="button"
            role="tab"
            aria-selected={index === active}
            onClick={() => setSelected(index)}
            className={`rounded-full px-3 py-1 text-[11px] font-medium transition-colors ${
              index === active
                ? "bg-primary-container text-on-primary-container"
                : "text-on-surface-variant hover:bg-surface-container-high"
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
