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
  /** R3-2 Stat：数值等宽数字 + hint 降一档字重（此前第三级实际不可辨） */
  stat: true,
  /** R3-2 Progress：轨道与底环改用 M3 的 track 角色 surface-container-highest */
  progress: true,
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
    // 用 Tailwind 原生的 `tabular-nums`。它此前**静默失效**（实测计算值回落 normal），
    // 根因不是这个类写错，而是 App.css 里没有 `@tailwind base;`——`--tw-*` 默认值随 base 层
    // 输出，缺了那层，整族"拼 var()"的工具类都会整条声明无效。已在 App.css 补回该指令，
    // 见 docs/testing/2026-10-06-a2ui-r3-1-datatable.md「集中修」一节。
    numeric: "tabular-nums",
    // 表头文字短且是列标签，折成两行会削弱"这是表头"的观感。
    headerNowrap: "whitespace-nowrap",
  };
}

/** R3-2 Stat 形制类名包。`enabled=false` 返回改造前的自有样式。 */
export interface StatFormClasses {
  /** 数值的附加类名 */
  value: string;
  /** `data-a2ui-stat-hint` 的取值；`undefined` = 不输出该属性（回退态） */
  hint: string | undefined;
}

export function statFormClasses(enabled: boolean): StatFormClasses {
  if (!enabled) {
    // 改造前：数值没有等宽数字；hint 与 label **同色同字重**，字号只差 0.5px
    //（实测 label 10.5px / hint 10px）——所谓"三级层级"的第三级实际分不出来。
    return { value: "", hint: undefined };
  }
  return {
    // 数值是界面的视觉锚点，按仓库既有约定走等宽数字
    //（`.a2ui-entity-attr-value`、`.a2ui-news-meta` 都这么做）。
    value: "tabular-nums",
    // hint 那一级靠 `data-a2ui-stat-hint` 标记、由 recipes.css 落字重。
    // 不能在 className 里再叠 `font-normal`：它与 `TEXT.label.s` 的 `font-medium` 同层，
    // 谁生效取决于 Tailwind 的生成顺序（实测 font-medium 在后、会赢）。
    hint: "",
  };
}

/** R3-2 Progress 形制类名包。`enabled=false` 返回改造前的自有样式。 */
export interface ProgressFormClasses {
  track: string;
  ring: string;
}

export function progressFormClasses(enabled: boolean): ProgressFormClasses {
  if (!enabled) {
    return { track: "bg-surface-container", ring: "stroke-surface-container" };
  }
  // M3 里 LinearProgress 的轨道角色就是 surfaceContainerHighest，此前用的是低一档的
  // surface-container。离线算过 10 主题 × 明暗的「轨道 / 卡片底」对比：
  //   surface-container         1.10~1.14（浅）/ 1.13（暗）
  //   surface-container-highest 1.23（浅）/ 1.49~1.51（暗）
  // 注意：两者都低于项目自己的"装饰描边 1.4:1"线（浅色下 1.23），
  // 更低于 WCAG 对图形对象的 3:1 —— M3 与 Radix 的轨道本身都是低对比形制，
  // 要过 3:1 得把轨道做成明显更重的灰条，属于设计取舍，见 R3-2 证据文档。
  return { track: "bg-surface-container-highest", ring: "stroke-surface-container-highest" };
}
