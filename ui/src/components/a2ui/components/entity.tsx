/** 实体条目与可点外链：给"有图 + 有属性 + 有出处"的条目一个受控形态。
 *
 * 2026-10-02 电商选品样本：模型手里只有 Card / Text / Image，于是把一条商品渲染成
 * "半屏大图 + 散文式卖点 + 裸露 URL"，一屏放不下两条。这里补三样零件：
 * 尺寸受控的缩略图、属性行（label / value）、可点的外链。
 *
 * 形态只抽象一次：商品 / 房源 / 职位 / 课程 / 菜谱共用 EntityItem，而不是每来一个品类
 * 就加一个语义组件（品类无限，形态有限）。新闻继续用 NewsItem，不动它。
 */

import { useState } from "react";
import type { ReactNode } from "react";
import type { A2uiNodeProps } from "../catalog";
import { safeWebUrl } from "../safeUrl";
import { safeLabel } from "../surfaceModel";
import { SHAPE, TEXT } from "../tokens";
import { A2uiGlyph } from "./primitives";

const MAX_ATTRIBUTE_ROWS = 6;

/** attributes 是有界二维表（label / value 两列）。形状不整的行直接丢弃，不猜语义。 */
function readAttributes(value: unknown): [string, string][] {
  if (!Array.isArray(value)) return [];
  const pairs: [string, string][] = [];
  for (const row of value.slice(0, MAX_ATTRIBUTE_ROWS)) {
    if (!Array.isArray(row)) continue;
    const label = safeLabel(row[0], 60);
    const text = safeLabel(row[1], 60);
    if (!label || !text) continue;
    pairs.push([label, text]);
  }
  return pairs;
}

export function A2uiLink({ props }: A2uiNodeProps): ReactNode {
  const label = safeLabel(props.label, 60);
  const href = safeWebUrl(props.href);
  const icon = typeof props.icon === "string" ? props.icon : "";
  if (!label) return null;
  if (!href) {
    // 地址不合法时不画成可点外链（避免"点了没反应"这种更难解释的状态），但保留可见文字：
    // 缺口要看得见，而不是静默消失。
    return (
      <span
        className={`a2ui-link ${TEXT.label.m} text-on-surface-variant`}
        title="链接地址不可用，已按文字显示"
      >
        {label}
      </span>
    );
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={`a2ui-link inline-flex items-center gap-1 ${TEXT.label.m} text-primary underline-offset-2 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary`}
    >
      {icon ? <A2uiGlyph name={icon} size="s" className="text-current" /> : null}
      {label}
    </a>
  );
}

export function A2uiEntityItem({ props, childNodes }: A2uiNodeProps): ReactNode {
  const title = safeLabel(props.title, 160);
  const subtitle = safeLabel(props.subtitle, 200);
  const source = safeLabel(props.source, 80);
  const imageUrl = safeWebUrl(props.image);
  const imageAlt = safeLabel(props.imageAlt, 160);
  const attributes = readAttributes(props.attributes);
  const lead = props.prominence === "lead";
  const [imageFailed, setImageFailed] = useState(false);
  const hasImage = Boolean(imageUrl && !imageFailed);
  if (!title) return null;

  return (
    <article
      className={`a2ui-entity ${lead ? "a2ui-entity-lead" : "a2ui-entity-row"} ${hasImage ? "a2ui-entity-has-image" : ""} min-w-0`}
    >
      {hasImage ? (
        <img
          src={imageUrl}
          alt={imageAlt}
          className={`a2ui-entity-image ${SHAPE.m} bg-surface-container-high object-cover`}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setImageFailed(true)}
        />
      ) : null}
      <div className="a2ui-entity-content flex min-w-0 flex-col gap-1.5">
        {lead ? (
          <h3 className={`a2ui-entity-title m-0 ${TEXT.title.l} text-on-surface`}>{title}</h3>
        ) : (
          <h4 className={`a2ui-entity-title m-0 ${TEXT.title.m} text-on-surface`}>{title}</h4>
        )}
        {subtitle ? (
          <p className={`a2ui-entity-subtitle m-0 ${TEXT.body.m} text-on-surface-variant`}>{subtitle}</p>
        ) : null}
        {attributes.length ? (
          <dl className="a2ui-entity-attrs m-0 flex flex-wrap gap-x-4 gap-y-1">
            {attributes.map(([label, text]) => (
              <div key={`${label}-${text}`} className="flex min-w-0 items-baseline gap-1.5">
                <dt className={`a2ui-entity-attr-label ${TEXT.label.m} text-on-surface-variant`}>{label}</dt>
                <dd className={`a2ui-entity-attr-value m-0 ${TEXT.label.m} text-on-surface`}>{text}</dd>
              </div>
            ))}
          </dl>
        ) : null}
        {source ? (
          <span className={`a2ui-entity-source ${TEXT.label.m} text-on-surface-variant`}>{source}</span>
        ) : null}
        {childNodes.length ? (
          <div className="a2ui-entity-footer flex flex-wrap items-center gap-2">{childNodes}</div>
        ) : null}
      </div>
    </article>
  );
}
