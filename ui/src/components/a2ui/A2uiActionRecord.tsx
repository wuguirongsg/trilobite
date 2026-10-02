import { Fragment, type ReactNode } from "react";
import type { A2uiActionPayload } from "./submit";

/** L2 提交记录卡片：把一次「界面提交」渲染成人能一眼看懂的样子。
 *
 * 载荷本身是结构化的（surfaceId / componentId / revision / action / idempotencyKey），
 * 这里只负责展示——否则"我到底点了什么"只留下一行内部动作名。
 * 消息正文仍保留纯文本回退（复制/导出走 message.content，不受这里影响）。
 */
export function A2uiActionRecord({ payload }: { payload: A2uiActionPayload }): ReactNode {
  const fields = Object.entries(payload.action.context ?? {});
  return (
    <div
      className="a2ui-action-record flex flex-col gap-2 rounded-xl border border-outline-variant/50 border-l-2 border-l-primary bg-surface-container-lowest p-3.5 text-left"
      data-a2ui-action={payload.action.name}
    >
      <div className="flex min-w-0 items-center gap-2">
        <span className="shrink-0 text-xs font-medium tracking-wide text-primary">界面提交</span>
        <code className="truncate rounded bg-surface-container px-1.5 py-0.5 text-xs text-on-surface">
          {payload.action.name}
        </code>
        <span className="ml-auto shrink-0 text-2xs text-on-surface-variant/70">
          rev {payload.revision}
        </span>
      </div>

      {fields.length > 0 ? (
        <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          {fields.map(([key, value]) => (
            <Fragment key={key}>
              <dt className="text-xs text-on-surface-variant">{key}</dt>
              <dd className="m-0 break-words text-xs text-on-surface">{formatFieldValue(value)}</dd>
            </Fragment>
          ))}
        </dl>
      ) : (
        <p className="m-0 text-xs text-on-surface-variant/70">（这次提交没有附加字段）</p>
      )}

      <div className="truncate text-2xs text-on-surface-variant/60">
        {payload.surfaceId} · 组件 {payload.componentId}
      </div>
    </div>
  );
}

/** 字段值可能是任意 JSON：字符串原样，其余压成有界文本。
 *
 * 界面上是给人看的，不把整张嵌套表糊在卡片里；超长就截断，避免一条记录撑满半屏。
 */
export function formatFieldValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    const text = JSON.stringify(value);
    if (text === undefined) return "—";
    return text.length > 120 ? `${text.slice(0, 117)}…` : text;
  } catch {
    return "（无法显示的值）";
  }
}
