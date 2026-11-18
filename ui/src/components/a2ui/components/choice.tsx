/** A2UI 选择组（ChoiceGroup）：把「需要用户选一个 / 选几个」做成可点选的界面，
 *  而不是让模型在正文里列 (a)(b)(c)、再让用户手打回复。
 *
 * 与 Button 共用同一条 L2 提交通路（ctx.submit / canSubmit / submitHint / isSubmitted），
 * **不新增协议字段**：用户选中的内容在提交时被注入 action.context.selected。
 *   submit="confirm"（默认）：点某一项只选中，点确认按钮才提交，selected = 该项文本；
 *   submit="instant"：点某一项即提交（旧行为，仅 mode="single" 可用）；
 *   mode="multi"：勾选若干项后点确认提交，selected = 选中文本数组。
 *
 * 2026-10-17（REQ-104）：单选原来就是"点某项即提交"，一屏三个问题会变成三次提交、
 * 三轮 run，且误点与改主意都来不及；默认改为显式确认，"一点即走"要显式写 submit="instant"。
 *
 * 放进 Form 时（REQ-105）：这一组不再是独立提交点——只把 name 与当前选中项登记给表单，
 * 由表单一次提交带出全部答案；此时不渲染自己的确认按钮，自己的 action 也不参与提交。
 *
 * 边界（与 Button 完全一致）：幂等键是 surfaceId:componentId:revision:actionName，
 * 所以同一修订、同一组件、同一动作只执行一次；用户想改选，需要模型重绘出新 revision。
 */

import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import * as Checkbox from "@radix-ui/react-checkbox";
import * as ToggleGroup from "@radix-ui/react-toggle-group";
import type { A2uiNodeProps } from "../catalog";
import { A2UI_FORM_FLAGS, choiceLayoutFormClasses } from "../formFlags";
import { RippleLayer, usePressRipple } from "../press";
import { safeLabel } from "../surfaceModel";
import { FOCUS_RING, SHAPE, TEXT, motion, toneName, toneText } from "../tokens";
import { useA2uiFormField } from "./form";

function asText(value: unknown): string {
  return typeof value === "string" ? value : "";
}

export function A2uiChoiceGroup({ id, props, ctx }: A2uiNodeProps): ReactNode {
  const label = safeLabel(props.label, 200);
  const options = (Array.isArray(props.options) ? props.options : []).filter(
    (item): item is string => typeof item === "string",
  );
  const descriptions = Array.isArray(props.descriptions) ? props.descriptions : [];
  const metrics = Array.isArray(props.metrics) ? props.metrics : [];
  const matrix = props.variant === "matrix";
  const multi = asText(props.mode) === "multi";
  // 只有单选谈得上"点某项即提交"：多选本来就要勾若干个再确认（校验器也拒绝 instant + multi）。
  const instant = !multi && asText(props.submit) === "instant";
  const fieldName = asText(props.name);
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

  const initialSelection = typeof props.selected === "string" && options.includes(props.selected) ? props.selected : "";
  const [selected, setSelected] = useState<string[]>(() => initialSelection ? [initialSelection] : []);
  useEffect(() => setSelected(initialSelection ? [initialSelection] : []), [initialSelection, ctx.revision]);
  const [pending, setPending] = useState(false);
  // 确认按钮的涟漪。选项行是 Radix 受控控件，走 recipes.css 的 CSS 版中心涟漪。
  const confirmPress = usePressRipple();

  const fieldValue = useCallback(
    (): string | string[] => (multi ? selected : selected[0] ?? ""),
    [multi, selected],
  );
  // 放进 Form 时把答案登记给表单；不在表单里（或没写 name）时返回 null，本组按独立控件工作。
  const inForm = useA2uiFormField(fieldName, { answered: selected.length > 0, value: fieldValue });

  if (options.length === 0) return null;

  // 只有「绑定了动作 + 宿主已接提交通道 + 这张卡片还是最新修订」才可点；
  // 表单里的字段则跟随表单（表单被禁用/已提交时字段一并不可点）。
  // 其余情况保持可见但禁用并写明原因（与 Button 一致，比「点了没反应」好解释）。
  const usable = inForm === null
    ? Boolean(actionName) && Boolean(ctx.submit) && ctx.canSubmit !== false
    : !inForm.disabled;
  const alreadySubmitted = inForm === null
    ? Boolean(actionName) && (ctx.isSubmitted?.(id, actionName) ?? false)
    : inForm.submitted;
  const disabled = !usable || pending || alreadySubmitted;
  const disabledHint = inForm !== null
    ? inForm.submitted
      ? "表单已提交，不会重复执行"
      : ctx.submitHint ?? ""
    : !actionName
      ? "该选择组未绑定动作"
      : alreadySubmitted
        ? `已提交「${actionName}」，不会重复执行`
        : pending
          ? "正在提交…"
          : ctx.submitHint ?? "";
  // 独立使用时才渲染自己的确认按钮：默认（confirm）与多选都要确认，instant 单选不需要。
  const showConfirm = inForm === null && !instant;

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

  function chooseSingle(option: string) {
    if (disabled || !option) return;
    // ToggleGroup 的方向键只移动焦点；Space / Enter 才激活选项。
    setSelected([option]);
    // 默认只选中：提交要用户再点一次确认（REQ-104）；只有显式 submit="instant" 才点一下就提交。
    if (inForm === null && instant) fire([option]);
  }

  function chooseMulti(option: string, checked: boolean | "indeterminate") {
    if (disabled) return;
    setSelected((prev) =>
      checked === true ? [...prev.filter((item) => item !== option), option] : prev.filter((item) => item !== option),
    );
  }

  const labelId = `a2ui-choice-${id}-label`;
  const optionClass = `a2ui-choice-option a2ui-pressable flex min-h-8 w-full items-center gap-2 px-2.5 py-1.5 text-left ${motion("colors")} ${FOCUS_RING} disabled:cursor-not-allowed disabled:opacity-60`;

  const optionContent = (option: string, active: boolean, index: number) => (
    <>
      <span
        aria-hidden
        className={`a2ui-choice-mark flex h-3.5 w-3.5 shrink-0 items-center justify-center border ${multi ? SHAPE.s : SHAPE.full} ${
          active ? "border-primary bg-primary text-on-primary" : "border-outline"
        }`}
      >
        {active ? <span className="text-[10px] leading-none">✓</span> : null}
      </span>
      {matrix ? (
        <span className="a2ui-choice-content">
          <span className="a2ui-choice-heading">
            <span className="a2ui-choice-title">{option}</span>
            {!multi ? <kbd className="a2ui-choice-key">[{index + 1}]</kbd> : null}
          </span>
          {typeof descriptions[index] === "string" && descriptions[index] ? (
            <span className="a2ui-choice-description">{safeLabel(descriptions[index], 100)}</span>
          ) : null}
          {Array.isArray(metrics[index]) ? (
            <span className="a2ui-choice-metrics">
              {metrics[index].slice(0, 2).map((item: unknown, metricIndex: number) => (
                <span key={metricIndex}>{safeLabel(item, 40)}</span>
              ))}
            </span>
          ) : null}
        </span>
      ) : <span className={`${TEXT.body.m} min-w-0 break-words`}>{option}</span>}
    </>
  );

  return (
    <div
      className="a2ui-choice-group flex flex-col gap-2"
      data-a2ui-tone={tone}
      data-a2ui-mode={multi ? "multi" : "single"}
      data-a2ui-variant={matrix ? "matrix" : "plain"}
      data-a2ui-submit={multi ? undefined : instant ? "instant" : "confirm"}
      data-a2ui-choice-fill={choiceLayoutFormClasses(A2UI_FORM_FLAGS.interactive).fill}
    >
      {label ? (
        <p id={labelId} className={`m-0 ${TEXT.title.s} ${toneText(tone)}`}>{label}</p>
      ) : null}
      {multi ? (
        <div role="group" aria-labelledby={label ? labelId : undefined} aria-label={label ? undefined : "多选"} className="flex flex-col gap-1">
          {options.map((option, index) => {
            const active = selected.includes(option);
            return (
              <Checkbox.Root
                key={`${index}-${option}`}
                checked={active}
                disabled={disabled}
                title={disabled ? disabledHint : undefined}
                onCheckedChange={(checked) => chooseMulti(option, checked)}
                className={optionClass}
              >
                {optionContent(option, active, index)}
              </Checkbox.Root>
            );
          })}
        </div>
      ) : (
        <ToggleGroup.Root
          type="single"
          value={selected[0] ?? ""}
          onValueChange={chooseSingle}
          disabled={disabled}
          aria-labelledby={label ? labelId : undefined}
          aria-label={label ? undefined : "单选"}
          className="flex flex-col gap-1"
          onKeyDown={matrix ? (event) => {
            if (event.altKey || event.ctrlKey || event.metaKey || event.repeat) return;
            const index = Number(event.key) - 1;
            if (index >= 0 && index < options.length && event.key === String(index + 1)) {
              event.preventDefault();
              chooseSingle(options[index]);
            }
          } : undefined}
        >
          {options.map((option, index) => {
            const active = selected.includes(option);
            return (
              <ToggleGroup.Item
                key={`${index}-${option}`}
                value={option}
                title={disabled ? disabledHint : undefined}
                className={optionClass}
              >
                {optionContent(option, active, index)}
              </ToggleGroup.Item>
            );
          })}
        </ToggleGroup.Root>
      )}
      {showConfirm ? (
        <button
          type="button"
          disabled={disabled || selected.length === 0}
          title={disabled ? disabledHint : undefined}
          onClick={() => fire(selected)}
          onPointerDown={confirmPress.onPointerDown}
          className={`a2ui-choice-confirm a2ui-pressable inline-flex w-fit items-center gap-1.5 ${SHAPE.full} bg-primary px-4 py-2 text-on-primary ${motion("colors")} ${FOCUS_RING} disabled:cursor-not-allowed disabled:border disabled:border-outline-variant disabled:bg-surface-container disabled:text-on-surface-variant ${TEXT.label.l}`}
        >
          <RippleLayer ripples={confirmPress.ripples} />
          {alreadySubmitted ? "✓ 已提交" : confirmLabel}
        </button>
      ) : inForm === null && alreadySubmitted ? (
        <span className={`${TEXT.label.s} text-on-surface-variant`}>✓ 已提交</span>
      ) : null}
    </div>
  );
}
