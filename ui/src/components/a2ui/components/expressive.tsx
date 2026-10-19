/** A2UI 表现力组件（Chip / Stat / Section）：给模型「分类 / 指标 / 分组」三种表达手段。
 *
 * 存在的理由（2026-10-01 实机核对）：只有 Text + Divider 时，模型只能拿文字和分隔线拼，
 * 生成的界面无论如何都像文档。这一层把「标签、关键数字、分组标题」变成有名字的原语，
 * 让排版有视觉锚点。彩色只出现在这一层，且只用语义 tone，不暴露色号。
 *
 * 三条纪律（上一轮实机教训）：契约声明的属性必须逐一兑现；组件自己发出的元素在
 * preflight 关闭下要显式重置浏览器默认样式（ul 的圆点/缩进、h3/p 的外边距）。
 */

import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { A2uiNodeProps } from "../catalog";
import { A2UI_FORM_FLAGS, emphasizeFormClasses, statFormClasses } from "../formFlags";
import { safeLabel } from "../surfaceModel";
import { POP, SHAPE, TEXT, toneName, toneText } from "../tokens";
import { A2uiGlyph, isAllowedImageSrc } from "./primitives";
import { sourceNote, useRemoteValue } from "../useRemoteBinding";

/** 头像尺寸档：小元素，不承载正文。 */
const AVATAR_SIZES: Record<string, string> = {
  s: "h-6 w-6 text-[10px]",
  m: "h-8 w-8 text-xs",
  l: "h-12 w-12 text-sm",
};

/** 无图时的首字兜底：中文取首字、英文取首字母。 */
export function avatarInitial(name: string): string {
  return Array.from(name.trim())[0] ?? "?";
}

/** 头像：回答「这是谁」。有图走图、没图退回姓名首字，两种情形都不该出现空框。 */
export function A2uiAvatar({ props }: A2uiNodeProps): ReactNode {
  const name = safeLabel(props.name, 40);
  if (!name) return null;
  const src = typeof props.src === "string" ? props.src : "";
  const alt = safeLabel(props.alt, 160) || name;
  const size = props.size === "s" || props.size === "l" ? props.size : "m";
  // 与 Image 共用同一条公开 http(s) 闸门：非法 scheme 不渲染 img，退回姓名首字。
  const showImage = Boolean(src) && isAllowedImageSrc(src);
  return (
    <span
      className={`a2ui-avatar inline-flex shrink-0 select-none items-center justify-center overflow-hidden ${SHAPE.full} bg-primary-container font-semibold text-on-primary-container ${AVATAR_SIZES[size]}`}
      role="img"
      aria-label={alt}
      data-a2ui-avatar-size={size}
      data-a2ui-avatar-fallback={showImage ? undefined : "initial"}
    >
      {showImage ? (
        <img src={src} alt="" className="h-full w-full object-cover" loading="lazy" />
      ) : (
        <span aria-hidden>{avatarInitial(name)}</span>
      )}
    </span>
  );
}

export function A2uiChip({ props }: A2uiNodeProps): ReactNode {
  const label = safeLabel(props.label, 40);
  if (!label) return null;
  const tone = toneName(props.tone);
  // 颜色**只由 recipes.css 的 `[data-a2ui-tone]` 规则给出**。改造前这里还并列挂着一份
  // `toneSurface(tone)`（`bg-primary/10` 那套），但它的优先级低于
  // `.a2ui-surface .a2ui-chip[data-a2ui-tone=…]`，从来没有生效过；两份定义给出的形制还不同
  //（10% 淡底 vs 实色容器底），留着就是等着被误激活的隐患。R3-2 核对后清掉死的那份。
  return (
    <span
      className={`a2ui-chip inline-flex shrink-0 items-center gap-1 ${SHAPE.full} px-2 py-0.5 ${TEXT.label.m}`}
      data-a2ui-tone={tone}
    >
      {/* 颜色跟随 tone：className 传空，让图标继承胶囊的文字色 */}
      <A2uiGlyph name={props.icon} size="s" className="" />
      {label}
    </span>
  );
}

export function A2uiStat({ props }: A2uiNodeProps): ReactNode {
  const literal = safeLabel(props.value, 40);
  // REQ-114：value 可以是远端只读绑定；不是绑定时走原有字面量路径，行为不变。
  const { text: value, state: resourceState } = useRemoteValue(props.value, literal);
  const label = safeLabel(props.label, 40);
  const hint = safeLabel(props.hint, 80) || sourceNote(resourceState);
  // REQ-113：数值变化时播放一次强调。首挂载不播——打开卡片就闪一下会让人
  // 以为是数据在刷新，而其实只是刚渲染。
  //
  // 用 key 变化触发重播，而不是加/删 class：同一个 animation 在同一个节点上
  // 只播一次，改 class 不会重新开始，只有换节点（key 变化）才会。
  const [pulse, setPulse] = useState(0);
  const prevValue = useRef(value);
  useEffect(() => {
    if (prevValue.current === value) return;
    prevValue.current = value;
    setPulse((count) => count + 1);
  }, [value]);
  if (!value && !label) return null;
  const tone = toneName(props.tone);
  const form = statFormClasses(A2UI_FORM_FLAGS.stat);
  const emphasize = emphasizeFormClasses(A2UI_FORM_FLAGS.emphasize);
  return (
    <div className="a2ui-stat flex min-w-0 flex-col" data-a2ui-tone={tone}>
      <span
        key={pulse}
        className={`${emphasize.statValue} ${toneText(tone)} ${form.value} ${pulse > 0 ? POP : ""}`}
      >
        {value}
      </span>
      {/* 图标的颜色跟随 tone（与数值同色）：要的是"这个数字是什么"，不是另起一套配色 */}
      <span className={`${TEXT.label.m} inline-flex items-center gap-1 text-on-surface-variant`}>
        <A2uiGlyph name={props.icon} size="s" className="" />
        {label}
      </span>
      {hint ? (
        <span data-a2ui-stat-hint={form.hint} className={`${TEXT.label.s} text-on-surface-variant`}>
          {hint}
        </span>
      ) : null}
    </div>
  );
}

export function A2uiSection({ props, childNodes }: A2uiNodeProps): ReactNode {
  const title = safeLabel(props.title, 120);
  const subtitle = safeLabel(props.subtitle, 200);
  const editorial = props.variant === "editorial";
  const accent = props.accent === "secondary" || props.accent === "warning" || props.accent === "danger" ? props.accent : "primary";
  const emphasize = emphasizeFormClasses(A2UI_FORM_FLAGS.emphasize);
  return (
    <section className={`a2ui-section flex flex-col gap-2 ${editorial ? "a2ui-editorial-section border-t-2 border-outline pt-3" : ""}`} data-a2ui-accent={accent}>
      {title || subtitle ? (
        <header className={`flex ${editorial ? "items-baseline justify-between gap-3" : "flex-col gap-0.5"}`}>
          {/* preflight 关闭：h3/p 的浏览器默认外边距必须显式清掉，否则分组间距会失控 */}
          {title ? (
            <h3 className={`a2ui-section-title m-0 inline-flex items-center gap-1.5 ${emphasize.sectionTitle} text-on-surface`}>
              <A2uiGlyph name={props.icon} size="m" className="" />
              {title}
            </h3>
          ) : null}
          {subtitle ? <p className={`a2ui-section-subtitle m-0 ${TEXT.label.m} text-on-surface-variant`}>{subtitle}</p> : null}
        </header>
      ) : null}
      <div className="flex flex-col gap-2">{childNodes}</div>
    </section>
  );
}
