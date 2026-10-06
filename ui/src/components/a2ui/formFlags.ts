/** R3 形制切片开关：**每片独立**，置 false 即回退到该切片改造前的自有样式。
 *
 * 为什么是构建期常量、而不是运行时开关：
 * R3 只改呈现层（外观），回退路径要能「立刻回到旧观感」；而**用户可见的外观选择**
 * 已经有既有机制（主题包 10 包 × 明暗）。把形制回退也做成用户可调项，只会多出一层
 * 语义重叠的开关。应用按「构建 → 晋升代际」发布，翻转这里的常量成本等于一次普通发版。
 *
 * 改动纪律：
 * - 开关**只影响类名**（外观），不参与任何 props 语义、提交载荷、revision 或幂等键；
 * - 每片独立登记，互不牵连（R3-2 / R3-3 / R3-4 依次加键）；
 * - 关掉后必须真的回到改造前的类名，而不是"改了但没生效"——回退路径由单测逐项钉住。
 */
export const A2UI_FORM_FLAGS = {
  /** R3-1 DataTable 形制对齐（行分隔 / 表头 / 数值列等宽数字 / 窄屏不压扁 / 行 hover） */
  dataTable: true,
} as const;

/** DataTable 形制类名包。`enabled=false` 返回改造前的自有样式。 */
export interface DataTableFormClasses {
  table: string;
  headRule: string;
  rowRule: string;
  rowHover: string;
  cellPadding: string;
  numeric: string;
  headerNowrap: string;
}

export function dataTableFormClasses(enabled: boolean): DataTableFormClasses {
  if (!enabled) {
    return {
      table: "a2ui-table w-full border-collapse",
      headRule: "border-outline-variant",
      rowRule: "border-outline-variant/50",
      rowHover: "",
      cellPadding: "py-1.5",
      numeric: "",
      headerNowrap: "",
    };
  }
  return {
    // 窄于 32rem 时不再压扁列宽，改为容器内横向滚动（宽屏仍是整宽）。
    table: "a2ui-table w-full min-w-[32rem] border-collapse",
    // 表头用更实的一级线（outline），行分隔用 outline-variant：层次由**线本身**表达，
    // 不靠给行加底色（设计文档 §7：不靠给所有块加底色制造"设计感"）。
    headRule: "border-outline",
    rowRule: "border-outline-variant",
    // 交互态用实色容器令牌，不给 var() 颜色叠透明度（tokens.ts 的既有纪律）。
    rowHover: "hover:bg-surface-container",
    cellPadding: "py-2",
    // 数值列等宽数字：同列数字按位对齐，竖着扫读时不用重新定位小数点。
    //
    // 刻意**不用** Tailwind 的 `tabular-nums` 工具类：本项目 `preflight: false`，
    // base 层没有定义 `--tw-ordinal` / `--tw-slashed-zero` / `--tw-numeric-figure` /
    // `--tw-numeric-fraction`，那族 `font-variant-numeric` 工具类拼出的 var() 串无效，
    // 会**静默失效**（实测计算值回落 `normal`，见 docs/testing/2026-10-06-a2ui-r3-1-datatable.md）。
    // 声明改放 recipes.css，与既有的 `.a2ui-news-meta`、`.a2ui-entity-attr-value` 同一做法。
    numeric: "a2ui-num",
    // 表头文字短且是列标签，折成两行会削弱"这是表头"的观感。
    headerNowrap: "whitespace-nowrap",
  };
}
