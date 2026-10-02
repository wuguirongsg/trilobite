/** A2UI 选择组（ChoiceGroup）：把「需要用户选一个 / 选几个」做成可点选的界面，
 *  而不是让模型在正文里列 (a)(b)(c)、再让用户手打回复。
 *
 * 与 Button 共用同一条 L2 提交通路（ctx.submit / canSubmit / submitHint / isSubmitted），
 * **不新增协议字段**：用户选中的内容在提交时被注入 action.context.selected。
 *   mode="single"（默认）：点某一项即提交，selected = 该项文本；
 *   mode="multi"：勾选若干项后点确认提交，selected = 选中文本数组。
 *
 * 边界（与 Button 完全一致）：幂等键是 surfaceId:componentId:revision:actionName，
 * 所以同一修订、同一组件、同一动作只执行一次；用户想改选，需要模型重绘出新 revision。
 */

import { useState } from "react";
import type { ReactNode } from "react";
import type { A2uiNodeProps } from "../catalog";
import { safeLabel } from "../surfaceModel";
import { SHAPE, TEXT, toneName, toneText } from "../tokens";

function asText(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** 选中项的高亮色跟随 tone（与 Chip 一样只暴露语义、不暴露色号）。 */
const TONE_ACTIVE: Record<string, string> = {
  neutral: "border-primary bg-primary/10",
  primary: "border-primary bg-primary/10",
  secondary: "border-secondary bg-secondary/10",
  tertiary: "border-tertiary bg-tertiary/10",
  error: "border-error bg-error/10",
};

export function A2uiChoiceGroup({ id, props, ctx }: A2uiNodeProps): ReactNode {
  const label = safeLabel(props.label, 200);
  const options = (Array.isArray(props.options) ? props.options : []).filter(
    (item): item is string => typeof item === "string",
  );
  const multi = asText(props.mode) === "multi";
  const action =
    props.action && typeof props.action === "object"
      ? (props.action as Record<string, unknown>)
      : null;
  const actionName = action ? asText(action.name) : "";
  const rawContext = action ? action.context : undefined;
  const baseContext =
    rawContext && typeof rawContext === "object" && !Array.isArray(rawContext)
      ? (rawContext as Record<string, unknown>)
      : {};
  const confirmLabel = safeLabel(props.confirmLabel, 40) || "确认";
  const tone = toneName(props.tone);
  const activeClass = TONE_ACTIVE[tone] ?? TONE_ACTIVE.neutral!;

  const [selected, setSelected] = useState<string[]>([]);
  const [pending, setPending] = useState(false);

  if (options.length === 0) return null;

  // 只有「绑定了动作 + 宿主已接提交通道 + 这张卡片还是最新修订」才可点；
  // 其余情况保持可见但禁用并写明原因（与 Button 一致，比「点了没反应」好解释）。
  const usable = Boolean(actionName) && Boolean(ctx.submit) && ctx.canSubmit !== false;
  const alreadySubmitted = Boolean(actionName) && (ctx.isSubmitted?.(id, actionName) ?? false);
  const disabled = !usable || pending || alreadySubmitted;
  const disabledHint = !actionName
    ? "该选择组未绑定动作"
    : alreadySubmitted
      ? `已提交「${actionName}」，不会重复执行`
      : pending
        ? "正在提交…"
        : ctx.submitHint ?? "";

  function fire(choices: string[]) {
    if (disabled || !ctx.submit || !actionName || choices.length === 0) return;
    setPending(true);
    // 单选提交单个字符串、多选提交数组：与契约注释、提交期 check_context 的允许形状一致。
    const context = { ...baseContext, selected: multi ? choices : choices[0] };
    void Promise.resolve(
      ctx.submit({
        surfaceId: ctx.surfaceId ?? "",
        componentId: id,
        revision: ctx.revision ?? 0,
        actionName,
        context,
      }),
    ).finally(() => setPending(false));
  }

  function toggle(option: string) {
    if (disabled) return;
    if (multi) {
      setSelected((prev) =>
        prev.includes(option) ? prev.filter((item) => item !== option) : [...prev, option],
      );
      return;
    }
    // 单选：就地提交，不再要求额外一次「确认」（少一步、也更接近点选直觉）。
    setSelected([option]);
    fire([option]);
  }

  return (
    <div
      className="a2ui-choice-group flex flex-col gap-2"
      data-a2ui-tone={tone}
      data-a2ui-mode={multi ? "multi" : "single"}
    >
      {label ? (
        <p className={`m-0 ${TEXT.title.s} ${toneText(tone)}`}>{label}</p>
      ) : null}
      <div role={multi ? "group" : "radiogroup"} className="flex flex-col gap-1.5">
        {options.map((option, index) => {
          const active = selected.includes(option);
          return (
            <button
              key={`${index}-${option}`}
              type="button"
              role={multi ? "checkbox" : "radio"}
              aria-checked={active}
              disabled={disabled}
              title={disabled ? disabledHint : undefined}
              onClick={() => toggle(option)}
              className={`a2ui-choice-option flex w-full items-center gap-2.5 ${SHAPE.m} border px-3 py-2 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${
                active
                  ? `${activeClass} text-on-surface`
                  : "border-outline-variant bg-surface-container-lowest text-on-surface hover:bg-surface-container"
              }`}
            >
              <span
                aria-hidden
                className={`flex h-4 w-4 shrink-0 items-center justify-center border ${multi ? SHAPE.s : SHAPE.full} ${
                  active ? "border-primary bg-primary text-on-primary" : "border-outline"
                }`}
              >
                {active ? <span className="text-[10px] leading-none">✓</span> : null}
              </span>
              <span className={`${TEXT.body.m} min-w-0 break-words`}>{option}</span>
            </button>
          );
        })}
      </div>
      {multi ? (
        <button
          type="button"
          disabled={disabled || selected.length === 0}
          title={disabled ? disabledHint : undefined}
          onClick={() => fire(selected)}
          className={`a2ui-choice-confirm inline-flex w-fit items-center gap-1.5 ${SHAPE.full} bg-primary px-4 py-2 text-on-primary transition-colors disabled:cursor-not-allowed disabled:border disabled:border-outline-variant disabled:bg-surface-container disabled:text-on-surface-variant ${TEXT.label.l}`}
        >
          {alreadySubmitted ? "✓ 已提交" : confirmLabel}
        </button>
      ) : null}
      {!multi && alreadySubmitted ? (
        <span className={`${TEXT.label.s} text-on-surface-variant`}>✓ 已提交</span>
      ) : null}
    </div>
  );
}
