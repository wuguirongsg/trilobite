/** A2UI 基础组件（文本 / 图标 / 图片 / 分隔线 / 按钮 / 输入框）。
 *
 * 视觉全部走既有 M3 令牌（Tailwind 别名 primary / surface / outline-variant …），
 * 不引入新的样式体系，也不接受来自模型的任意样式字符串。
 */

import { useCallback, useState } from "react";
import type { ReactNode } from "react";
import { MarkdownContent } from "../../agent/MarkdownContent";
import { A2UI_FORM_FLAGS, buttonFormClasses, textFieldFormClasses } from "../formFlags";
import { resolveA2uiIcon } from "../icons";
import { RippleLayer, usePressRipple } from "../press";
import { resolveBinding, safeLabel } from "../surfaceModel";
import { FOCUS_RING, SHAPE, TEXT, motion, textRoleClass } from "../tokens";
import { useRemoteValue } from "../useRemoteBinding";
import { A2UI_FORM_VALUE_MAX_CHARS } from "../submit";
import type { A2uiNodeProps } from "../catalog";
import { useA2uiFormField } from "./form";

/** A2UI 图标实现已抽到 `../icons` 的适配注册表（R2 / REQ-68）。
 *  组件只经 `resolveA2uiIcon` 取图标；模型侧仍只见 sidecar `catalog.py` 的 44 个语义名白名单。 */

const ICON_SIZES: Record<string, string> = {
  s: "h-3.5 w-3.5",
  m: "h-4 w-4",
  l: "h-5 w-5",
};

function asText(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** 只允许 https/http/协议相对/相对路径；其他 scheme 一律拒绝（fail closed）。 */
export function isAllowedImageSrc(src: string): boolean {
  const trimmed = src.trim();
  if (!trimmed) return false;
  if (/^(https?:)?\/\//i.test(trimmed)) return true;
  if (/^[a-z][a-z0-9+.-]*:/i.test(trimmed)) return false;
  return true;
}

export function A2uiText({ props, ctx }: A2uiNodeProps): ReactNode {
  const local = resolveBinding(props.text, ctx.dataModel) || asText(props.text);
  // REQ-114：text 也可以是远端只读绑定；不是绑定时完全走原有路径。
  const { text: resolved } = useRemoteValue(props.text, local);
  const text = resolved;
  if (!text) return null;
  return (
    <div className={`a2ui-text ${textRoleClass(props.variant)} text-on-surface`} data-a2ui-text-role={typeof props.variant === "string" ? props.variant : "body"}>
      <MarkdownContent content={text} inheritTypography />
    </div>
  );
}

/** 图标复用入口：同一份白名单与尺寸档，颜色交给调用方（Chip 等需要跟随 tone）。 */
export function A2uiGlyph({
  name,
  size = "s",
  className = "text-on-surface-variant",
}: {
  name: unknown;
  size?: string;
  className?: string;
}): ReactNode {
  const Glyph = resolveA2uiIcon(name);
  if (!Glyph) return null;
  const sizeClass = ICON_SIZES[asText(size)] ?? ICON_SIZES.m;
  return <Glyph className={`${sizeClass} shrink-0 ${className}`} aria-hidden />;
}

export function A2uiIcon({ props }: A2uiNodeProps): ReactNode {
  const name = asText(props.name);
  if (!resolveA2uiIcon(name)) {
    return (
      <span
        className={`inline-flex h-4 w-4 items-center justify-center ${SHAPE.full} border border-outline-variant text-[10px] text-on-surface-variant`}
        title={`未知图标：${safeLabel(name) || "未命名"}`}
        aria-hidden
      >
        ?
      </span>
    );
  }
  return <A2uiGlyph name={name} size={asText(props.size)} />;
}

/** 图片占宽档：缩略图靠它收敛——不给档位时一张图会吃掉半屏（电商样本的教训）。 */
const IMAGE_SIZES: Record<string, string> = {
  s: "max-w-[96px]",
  m: "max-w-[160px]",
  l: "max-w-[280px]",
  full: "",
};

/** 形状档：给了 ratio 就用固定比例 + 裁切填满，这样多条目并排时高度可预测。 */
const IMAGE_RATIOS: Record<string, string> = {
  "1:1": "aspect-square",
  "4:3": "aspect-[4/3]",
  "16:9": "aspect-video",
  "3:4": "aspect-[3/4]",
};

export function A2uiImage({ props }: A2uiNodeProps): ReactNode {
  const src = asText(props.src);
  const alt = asText(props.alt);
  if (!isAllowedImageSrc(src)) {
    // 不回显原始地址：只报出被拒的 scheme，避免把敌意字符串写进界面
    const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(src.trim())?.[1]?.toLowerCase() ?? "";
    return (
      <div
        className={`${SHAPE.m} border border-dashed border-outline-variant px-3 py-2 ${TEXT.body.s} text-on-surface-variant`}
      >
        不支持的图片来源，已跳过{scheme ? `（scheme: ${scheme}）` : ""}
      </div>
    );
  }
  const sizeClass = IMAGE_SIZES[asText(props.size)] ?? "";
  const ratioClass = IMAGE_RATIOS[asText(props.ratio)];
  if (ratioClass) {
    return (
      <div className={`a2ui-image w-full ${sizeClass}`}>
        <img
          src={src}
          alt={alt}
          className={`${ratioClass} w-full ${SHAPE.m} border border-outline-variant object-cover`}
          loading="lazy"
        />
      </div>
    );
  }
  return (
    <img
      src={src}
      alt={alt}
      className={`a2ui-image max-h-72 w-full ${sizeClass} ${SHAPE.m} border border-outline-variant object-contain`}
      loading="lazy"
    />
  );
}

export function A2uiDivider(): ReactNode {
  return <div role="separator" className="h-px w-full bg-outline-variant" />;
}

export function A2uiButton({ id, props, ctx }: A2uiNodeProps): ReactNode {
  const form = buttonFormClasses(A2UI_FORM_FLAGS.button);
  const press = usePressRipple();
  const label = asText(props.label) || "按钮";
  const variantName = asText(props.variant) || "primary";
  const variant = form.variant[variantName] ?? form.variant.primary!;
  const icon = asText(props.icon);
  const Glyph = icon ? resolveA2uiIcon(icon) : undefined;
  const rawAction =
    props.action && typeof props.action === "object" ? (props.action as Record<string, unknown>) : null;
  // L1 本地交互（REQ-106）：kind=local 的按钮只在前端改 dataModel，不提交、不起 run、不花 token。
  const isLocal = rawAction?.kind === "local";
  const localOp = isLocal ? asText(rawAction?.op) : "";
  const localPath = isLocal ? asText(rawAction?.path) : "";
  const actionName = !isLocal && rawAction ? asText(rawAction.name) : "";
  const rawContext = !isLocal && rawAction ? rawAction.context : undefined;
  const context =
    rawContext && typeof rawContext === "object" ? (rawContext as Record<string, unknown>) : {};
  const [pending, setPending] = useState(false);
  // 提交型：绑定了动作 + 宿主已接提交通道 + 这张卡片还是最新修订，三者齐备才可点。
  // 本地型：只要宿主给了本地通道、动作带 op 与 path 就可点——与提交通道、修订、联网都无关。
  // 两种都保持可见但禁用并写明原因，比"点了没反应"更容易解释。
  const usable = isLocal
    ? Boolean(ctx.localAction) && Boolean(localOp) && Boolean(localPath)
    : Boolean(actionName) && Boolean(ctx.submit) && ctx.canSubmit !== false;
  // 已提交过（幂等键命中）与"正在提交"是两件事：前者一直保持，后者只到本轮结束。
  // 本地动作不提交，因此不参与幂等判定。
  const alreadySubmitted = !isLocal && Boolean(actionName) && (ctx.isSubmitted?.(id, actionName) ?? false);
  const disabled = !usable || pending || alreadySubmitted;
  const title = isLocal
    ? usable
      ? `本地操作 ${localOp} ${localPath}（不提交、不花 token）`
      : "当前环境不支持本地交互"
    : !actionName
      ? "该按钮未绑定动作"
      : alreadySubmitted
        ? `已提交「${actionName}」，不会重复执行`
        : pending
          ? "正在提交…"
          : disabled && ctx.submitHint
            ? ctx.submitHint
            : `提交「${actionName}」`;
  return (
    <button
      type="button"
      disabled={disabled}
      title={title}
      onPointerDown={press.onPointerDown}
      // 待提交是一个**独立状态**，不是 disabled 的同义词：进度指示 + 文字 + aria-busy
      // 三者同时给出，用户与读屏都能区分「正在提交」与「不可用」。
      aria-busy={form.pendingCue && pending ? true : undefined}
      data-a2ui-button-form={form.form}
      data-a2ui-button-variant={form.form ? variantName : undefined}
      data-a2ui-button-state={form.form ? (pending ? "pending" : alreadySubmitted ? "submitted" : "idle") : undefined}
      onClick={() => {
        if (disabled) return;
        // 本地动作：只改本卡 dataModel，不组载荷、不发请求（因此也没有 pending 与幂等键）。
        if (isLocal) {
          ctx.localAction?.({ op: localOp, path: localPath, value: rawAction?.value });
          return;
        }
        if (!ctx.submit || !actionName) return;
        setPending(true);
        // 提交会起一轮 run：pending 维持到该轮结束，避免同一个按钮被连点两次。
        void Promise.resolve(
          ctx.submit({
            surfaceId: ctx.surfaceId ?? "",
            componentId: id,
            revision: ctx.revision ?? 0,
            actionName,
            context,
          }),
        ).finally(() => setPending(false));
      }}
      className={`a2ui-button a2ui-pressable inline-flex items-center gap-1.5 ${SHAPE.full} px-4 py-2 ${motion("colors")} ${FOCUS_RING} disabled:cursor-not-allowed disabled:bg-surface-container disabled:text-on-surface-variant disabled:border-outline-variant ${TEXT.label.l} ${variant}`}
    >
      <RippleLayer ripples={press.ripples} />
      {form.pendingCue && pending ? (
        <span className="a2ui-button-spinner" aria-hidden />
      ) : Glyph ? (
        <Glyph className="h-3.5 w-3.5" aria-hidden />
      ) : null}
      {label}
      {form.pendingCue && pending ? (
        <span className="text-xs opacity-80">提交中…</span>
      ) : alreadySubmitted ? (
        <span className="text-xs opacity-80">✓ 已提交</span>
      ) : null}
    </button>
  );
}

export function A2uiTextField({ id, props, ctx }: A2uiNodeProps): ReactNode {
  const form = textFieldFormClasses(A2UI_FORM_FLAGS.textField);
  const label = asText(props.label);
  const placeholder = asText(props.placeholder);
  const inputType = asText(props.inputType) || "text";
  const type = inputType === "number" || inputType === "date" ? inputType : "text";
  const required = Boolean(props.required);
  const fieldName = asText(props.name);
  const [value, setValue] = useState(() => resolveBinding(props.value, ctx.dataModel));
  const inputId = `a2ui-field-${id}`;
  const fieldValue = useCallback(() => value, [value]);
  // 放进 Form 时把当前输入登记为这一问的答案；不在表单里、或没写 name 时按普通输入框工作。
  const inForm = useA2uiFormField(fieldName, {
    answered: value.trim().length > 0,
    value: fieldValue,
  });
  return (
    <label className="flex flex-col gap-1" htmlFor={inputId}>
      {label ? (
        <span className={`${TEXT.label.m} text-on-surface-variant`}>
          {label}
          {required ? <span className="text-error"> *</span> : null}
        </span>
      ) : null}
      <input
        id={inputId}
        type={type}
        value={value}
        placeholder={placeholder}
        // 契约里声明了 required，就必须落到 DOM：只画一个星号对读屏与自动填充都是缺失信息。
        required={form.requiredAttr && required ? true : undefined}
        // 表单里的输入要能被提交：上限钉在提交期 MAX_CONTEXT_VALUE_LEN——否则用户能打出
        // "一定被拒"的长度，而错误只发生在提交之后，用户看不出为什么。
        maxLength={inForm ? A2UI_FORM_VALUE_MAX_CHARS : undefined}
        disabled={inForm ? inForm.disabled : undefined}
        data-a2ui-field-form={form.form}
        data-a2ui-field-name={inForm ? fieldName : undefined}
        onChange={(event) => setValue(event.target.value)}
        className={`a2ui-field w-full ${SHAPE.m} border border-outline bg-surface-container-lowest px-3 py-2 text-sm text-on-surface outline-none ${motion("colors")} placeholder:text-on-surface-variant ${form.focus}`}
      />
    </label>
  );
}
