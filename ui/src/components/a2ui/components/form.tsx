/** A2UI 表单容器（Form）：把「一屏多个问题」收成**一次**提交。
 *
 * 动机（2026-10-17 用户反馈，REQ-105）：一屏三个问题时，三个各自提交的选择组
 * = 用户点三次、模型收到三轮不完整答案。Form 把子树里的字段（ChoiceGroup /
 * TextField）收口成一次提交：
 *
 *   context = { ...Form.action.context, ...{ 字段 name: 该字段的答案 } }
 *
 * 字段用 React Context 注册进所在表单，所以它们可以放在 Column / Card 等排版容器里，
 * 不必是 Form 的直接子节点；未作答的字段不进 context（模型看得到缺了哪些键）。
 *
 * 边界（与 Button / ChoiceGroup 完全一致）：幂等键是
 * surfaceId:componentId:revision:actionName，其中 componentId 是**Form 自身**的 id，
 * 所以同一修订、同一表单、同一动作只执行一次；字段自己的 action 不会被提交。
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import type { A2uiNodeProps } from "../catalog";
import { RippleLayer, usePressRipple } from "../press";
import { safeLabel } from "../surfaceModel";
import { FOCUS_RING, SHAPE, TEXT, motion } from "../tokens";

/** 字段向表单登记的一件事实：现在有没有答案、答案怎么取。 */
export interface A2uiFormFieldEntry {
  /** false = 这一问还没答，提交时不带它。 */
  answered: boolean;
  /** 取值：选择组给字符串（单选）或字符串数组（多选），填空给字符串。 */
  value: () => string | string[];
}

export interface A2uiFormApi {
  /** 登记字段；返回值是注销函数（卸载或 name 变化时调用）。 */
  register: (name: string, entry: A2uiFormFieldEntry) => () => void;
  /** 表单不可提交（没接通道 / 已提交 / 卡片过期）时，字段也应随之不可点。 */
  disabled: boolean;
  submitted: boolean;
}

const A2uiFormContext = createContext<A2uiFormApi | null>(null);

/** 字段组件挂进所在 Form；不在 Form 里、或没写 name 时返回 null，字段按独立控件工作。 */
export function useA2uiFormField(name: string, entry: A2uiFormFieldEntry): A2uiFormApi | null {
  const api = useContext(A2uiFormContext);
  const { answered, value } = entry;
  // 只在答案真的变化时重新登记：value 必须由调用方用 useCallback 固定住身份。
  const item = useMemo(() => ({ answered, value }), [answered, value]);
  useEffect(() => {
    if (!api || !name) return;
    return api.register(name, item);
  }, [api, name, item]);
  return api;
}

function asText(value: unknown): string {
  return typeof value === "string" ? value : "";
}

export function A2uiForm({ id, props, childNodes, ctx }: A2uiNodeProps): ReactNode {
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
  const confirmLabel = safeLabel(props.confirmLabel, 40) || "提交";

  const [fields, setFields] = useState<Record<string, A2uiFormFieldEntry>>({});
  const [pending, setPending] = useState(false);
  const press = usePressRipple();

  const register = useCallback((name: string, entry: A2uiFormFieldEntry) => {
    setFields((prev) => ({ ...prev, [name]: entry }));
    return () => {
      setFields((prev) => {
        // 已被更新的登记取代时不要误删（字段重渲染会先注销旧的再登记新的）。
        if (prev[name] !== entry) return prev;
        const next = { ...prev };
        delete next[name];
        return next;
      });
    };
  }, []);

  const usable = Boolean(actionName) && Boolean(ctx.submit) && ctx.canSubmit !== false;
  const alreadySubmitted = Boolean(actionName) && (ctx.isSubmitted?.(id, actionName) ?? false);
  const disabled = !usable || pending || alreadySubmitted;
  const disabledHint = !actionName
    ? "该表单未绑定动作"
    : alreadySubmitted
      ? `已提交「${actionName}」，不会重复执行`
      : pending
        ? "正在提交…"
        : ctx.submitHint ?? "";

  const api = useMemo<A2uiFormApi>(
    () => ({ register, disabled, submitted: alreadySubmitted }),
    [register, disabled, alreadySubmitted],
  );

  const names = Object.keys(fields);
  const answered = names.filter((name) => fields[name].answered);

  function fire() {
    if (disabled || !ctx.submit || !actionName || answered.length === 0) return;
    setPending(true);
    const context: Record<string, unknown> = { ...baseContext };
    for (const name of answered) context[name] = fields[name].value();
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

  return (
    <A2uiFormContext.Provider value={api}>
      <div className="a2ui-form flex flex-col gap-3" data-a2ui-form={id}>
        {childNodes}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            // 一个答案都没有时不给提交：空表单提交等于什么都没说（与多选"空选择不给提交"一致）。
            disabled={disabled || answered.length === 0}
            title={disabled ? disabledHint : undefined}
            onClick={fire}
            onPointerDown={press.onPointerDown}
            className={`a2ui-form-confirm a2ui-pressable inline-flex w-fit items-center gap-1.5 ${SHAPE.full} bg-primary px-4 py-2 text-on-primary ${motion("colors")} ${FOCUS_RING} disabled:cursor-not-allowed disabled:border disabled:border-outline-variant disabled:bg-surface-container disabled:text-on-surface-variant ${TEXT.label.l}`}
          >
            <RippleLayer ripples={press.ripples} />
            {alreadySubmitted ? "✓ 已提交" : confirmLabel}
          </button>
          {names.length > 1 && answered.length < names.length ? (
            <span className={`a2ui-form-progress ${TEXT.label.s} text-on-surface-variant`}>
              已答 {answered.length}/{names.length}
            </span>
          ) : null}
        </div>
      </div>
    </A2uiFormContext.Provider>
  );
}
