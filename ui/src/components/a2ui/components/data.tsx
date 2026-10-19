/** A2UI 数据展示组件（Progress / DataTable）：给模型「进度」与「多字段对照」两种手段。
 *
 * 存在的理由（2026-10-01 补表现力包）：进度类内容此前只能硬编成文字（"完成 42%"），
 * 多字段数据只能拿项目符号堆，读起来费劲。这一层把两者变成有名字的原语。
 *
 * 三条纪律（沿用表现力包）：契约声明的属性必须逐一兑现；彩色只用语义 tone
 * （进度色走外层 `text-*` + `bg-current` / `stroke-current` 继承，不写死色号）；
 * preflight 关闭时组件自己发出的元素要显式重置浏览器默认样式
 * （table 的 border-collapse、th 默认居中、caption 居中都算）。
 *
 * R3-1（2026-10-06，REQ-70）：DataTable 形制对齐——行分隔线改实色、表头线比行线更实、
 * 数值列等宽数字、窄屏不压扁列宽改为容器内横向滚动、行 hover。类名由 `formFlags.ts`
 * 的切片开关给出；关掉开关即逐项回到上面改造前的自有样式。
 */

import type { ReactNode } from "react";
import type { A2uiNodeProps } from "../catalog";
import { A2UI_FORM_FLAGS, dataTableFormClasses, progressFormClasses } from "../formFlags";
import { safeLabel } from "../surfaceModel";
import { SHAPE, TEXT, motion, toneText } from "../tokens";
import { sourceNote, useRemoteRows } from "../useRemoteBinding";

// 与契约 catalog.py 的 maxItems / maxRows / maxColumns 对齐：前端再截一刀，
// 保证即使有人绕过校验器直接塞数据，渲染也不会失控。
const MAX_COLUMNS = 6;
const MAX_ROWS = 30;

function asTextList(value: unknown, cap: number): string[] {
  if (!Array.isArray(value)) return [];
  return value.slice(0, cap).map((item) => (typeof item === "string" ? item : ""));
}

/** 纯数字（允许正负号、千分位、小数点、百分号）的单元格。 */
function isNumericCell(text: string): boolean {
  return /^[-+]?\d[\d,.]*%?$/.test(text.trim());
}

/** M3 数据表规范：整列都是数字时右对齐。空列不算数字列。 */
function numericColumns(rows: string[][], columnCount: number): boolean[] {
  return Array.from({ length: columnCount }, (_, index) => {
    let filled = false;
    for (const row of rows) {
      const cell = (row[index] ?? "").trim();
      if (!cell) continue;
      if (!isNumericCell(cell)) return false;
      filled = true;
    }
    return filled;
  });
}

export function A2uiDataTable({ props }: A2uiNodeProps): ReactNode {
  const columns = asTextList(props.columns, MAX_COLUMNS).map((column) => safeLabel(column, 24));
  // REQ-114：rows 可以是字面量二维表，也可以是远端只读绑定；两者都最终落到 string[][]。
  const { rows: boundRows, state: resourceState } = useRemoteRows(props.rows);
  const rows = (boundRows ?? []).slice(0, MAX_ROWS).map((row) => row.map((cell) => safeLabel(cell, 80)));
  const caption =
    safeLabel(props.caption, 120) || sourceNote(resourceState);
  if (!columns.length || !rows.length) {
    // 绑定失败时不该整块消失——那会让用户以为卡片坏了。给一行可读原因。
    if (resourceState.status === "error") {
      return (
        <div className={`${SHAPE.m} border border-dashed border-outline-variant px-3 py-2 ${TEXT.body.s} text-on-surface-variant`}>
          表格数据取回失败：{resourceState.message}
        </div>
      );
    }
    return null;
  }
  const numeric = numericColumns(rows, columns.length);
  const form = dataTableFormClasses(A2UI_FORM_FLAGS.dataTable);
  const align = (index: number) => (numeric[index] ? "text-right" : "text-left");
  const numericStyle = (index: number) => (numeric[index] ? form.numeric : "");

  return (
    <div className="w-full overflow-x-auto">
      {/* preflight 关闭：table 需显式 border-collapse；th/caption 需显式左对齐（浏览器默认居中） */}
      <table className={form.table}>
        {caption ? (
          <caption className={`caption-top pb-1.5 text-left ${TEXT.label.m} text-on-surface-variant`}>{caption}</caption>
        ) : null}
        <thead>
          <tr>
            {columns.map((column, index) => (
              <th
                key={`head-${index}`}
                scope="col"
                className={`border-b ${form.headRule} pb-1.5 pr-3 ${form.headerNowrap} ${TEXT.label.m} font-medium text-on-surface-variant last:pr-0 ${align(index)} ${numericStyle(index)}`}
              >
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={`row-${rowIndex}`} className={form.rowHover || undefined}>
              {columns.map((_, columnIndex) => (
                <td
                  key={`cell-${rowIndex}-${columnIndex}`}
                  className={`border-b ${form.rowRule} ${form.cellPadding} pr-3 ${TEXT.body.s} text-on-surface last:pr-0 ${align(columnIndex)} ${numericStyle(columnIndex)}`}
                >
                  {row[columnIndex] ?? ""}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function A2uiProgress({ props }: A2uiNodeProps): ReactNode {
  const raw = props.value;
  const value = typeof raw === "number" && Number.isFinite(raw) ? Math.min(100, Math.max(0, Math.round(raw))) : null;
  const indeterminate = value === null;
  const label = safeLabel(props.label, 60);
  // 颜色只走色角色：默认 primary，进度条/圆环用 bg-current / stroke-current 继承
  const tone = toneText(props.tone ?? "primary");
  const form = progressFormClasses(A2UI_FORM_FLAGS.progress);

  if (props.variant === "circular") {
    const radius = 18;
    const circumference = 2 * Math.PI * radius;
    const ratio = indeterminate ? 0.25 : value / 100;
    return (
      <div
        className={`flex items-center gap-2 ${tone}`}
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={indeterminate ? undefined : value}
        aria-label={label || undefined}
      >
        <span className="a2ui-progress-ring" aria-hidden="true">
          <svg viewBox="0 0 44 44" className={`h-10 w-10 shrink-0 ${indeterminate ? "animate-pulse" : ""}`}>
            <circle cx="22" cy="22" r={radius} fill="none" strokeWidth={4} className={form.ring} />
            <circle
              cx="22"
              cy="22"
              r={radius}
              fill="none"
              strokeWidth={4}
              strokeLinecap="round"
              className="stroke-current"
              strokeDasharray={circumference}
              strokeDashoffset={circumference * (1 - ratio)}
              transform="rotate(-90 22 22)"
            />
          </svg>
          {indeterminate ? null : <span className="a2ui-progress-ring-value">{value}%</span>}
        </span>
        <div className="flex min-w-0 flex-col">
          {label ? <span className={`${TEXT.label.m} text-on-surface-variant`}>{label}</span> : null}
        </div>
      </div>
    );
  }

  return (
    <div className={`flex w-full flex-col gap-1 ${tone}`}>
      {label || !indeterminate ? (
        <div className="flex items-baseline justify-between gap-2">
          <span className={`${TEXT.label.m} text-on-surface-variant`}>{label}</span>
          {indeterminate ? null : <span className={`${TEXT.label.m} tabular-nums`}>{value}%</span>}
        </div>
      ) : null}
      <div
        className={`a2ui-progress-track h-1.5 w-full overflow-hidden ${SHAPE.full} ${form.track}`}
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={indeterminate ? undefined : value}
        aria-label={label || undefined}
      >
        <div
          className={`h-full bg-current ${indeterminate ? "w-2/5 animate-pulse" : motion("width", "expressive")}`}
          style={indeterminate ? undefined : { width: `${value}%` }}
        />
      </div>
    </div>
  );
}
