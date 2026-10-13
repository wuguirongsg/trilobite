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
import { EMPHASIZED, FOCUS_RING, STATE_LAYER, TEXT, motion } from "./tokens";

export const A2UI_FORM_FLAGS = {
  /** R3-1 DataTable 形制对齐（行分隔 / 表头 / 数值列等宽数字 / 窄屏不压扁 / 行 hover） */
  dataTable: true,
  /** R3-2 Stat：数值等宽数字 + hint 降一档字重（此前第三级实际不可辨） */
  stat: true,
  /** R3-2 Progress：轨道与底环改用 M3 的 track 角色 surface-container-highest */
  progress: true,
  /** R3-3 Button：状态层改用 color-mix 显式表达 + 待提交进度提示 + 描边 variant 真的可见 */
  button: true,
  /** R3-3 TextField：焦点环用主题主色（此前回落到 Tailwind 默认蓝）+ required 落进 DOM */
  textField: true,
  /**
   * 根因修复：A2UI 范围内的 `border-style`。
   *
   * Tailwind 的 `border` / `border-b` / `divide-*` 只输出 `border-width` 与 `border-color`，
   * `border-style` 一直由 preflight 提供；本项目 `preflight: false`，而 App.css 只为
   * 表单控件补了 `border-style: solid`。于是 div / section / table / th / td / button 上的
   * 描边**整条不渲染**（R3-3 实测：合成 `div.border.border-outline-variant` 的计算值是
   * `border-style: none`、渲染厚度 0px；surface 面板、outlined Card、Button 的 outline
   * variant、DataTable 的表头/行线全部受影响——R3-1 那两张「逐字节一致」的对照截图就是
   * 这条根因的第一手证据）。
   *
   * 这里只作用于 A2UI surface 内部，等价于把那一条 preflight 规则补回局部范围；
   * 置 false 即整片回到「描边不渲染」的旧观感。
   */
  borders: true,
  /** R3-4 交互件（Tabs / ChoiceGroup）：ChoiceGroup 排列改为可换行 flex（奇数项不留半行空白）；
   *  Tabs 的 hover 改用 color-mix（此前的 `hover:bg-on-surface/5` 同样不生成 CSS） */
  interactive: true,
  /**
   * 排版规范化：统一字号阶 / 行高比例 / 字距阶梯 / 字重档位 + 4px 间距阶，
   * 并把 technical 档的标题族从等宽改成正文字体（等宽只留给代码与数字列）。
   * 度量规则全部写在 recipes.css 的 `[data-a2ui-typography="on"]` 作用域内。
   */
  typography: true,
  /**
   * 装饰层：抽象图形背景（多边形渐变 + 阿基米德螺旋）+ 半透明磨砂玻璃面板。
   * 图形与玻璃都由宿主提供，**模型看不见也控制不了**（JSON 里不出现任何样式/图形指令）。
   * 规则写在 recipes.css 的 `.a2ui-stage[data-a2ui-decor="on"]` 作用域内。
   */
  decor: true,
  /**
   * 界面级强调排版（M3 Expressive 的 emphasized type）：分组标题与关键数字用更重、更紧的一档，
   * 让「视觉锚点」真的锚得住。只作用于这两处——正文跟它无关，全用等于没有强调。
   */
  emphasize: true,
} as const;

/** 装饰层开关。`scope=undefined` = 不包裹、不渲染图形（回到朴素面板）。 */
export function decorFormClasses(enabled: boolean): { scope: string | undefined } {
  return { scope: enabled ? "on" : undefined };
}

/** 排版切片开关。`scope=undefined` = 不输出属性（回到改造前的度量）。 */
export function typographyFormClasses(enabled: boolean): { scope: string | undefined } {
  return { scope: enabled ? "on" : undefined };
}

/** 强调排版档类名包。`enabled=false` 逐字回到改造前的字阶（不是空实现）。 */
export interface EmphasizeFormClasses {
  /** Section 标题（分组标题是界面级的第二锚点） */
  sectionTitle: string;
  /** Stat 数值（关键数字是界面级的第一锚点） */
  statValue: string;
}

export function emphasizeFormClasses(enabled: boolean): EmphasizeFormClasses {
  if (!enabled) {
    return { sectionTitle: TEXT.title.l, statValue: TEXT.headline.s };
  }
  return { sectionTitle: EMPHASIZED.s, statValue: EMPHASIZED.m };
}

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
    // 表头用更实的一级线（outline），行分隔用 outline-variant；
    // 隔行底色由表格通用 CSS 提供，满足用户对多列表格扫读性的要求。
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

/** R3-3 根因：A2UI 范围的 `border-style`。`scope=undefined` = 不输出属性（旧观感）。 */
export function borderFormClasses(enabled: boolean): { scope: string | undefined } {
  return { scope: enabled ? "on" : undefined };
}

/** R3-3 Button 形制类名包。`enabled=false` 返回改造前的类名与结构。 */
export interface ButtonFormClasses {
  /** `data-a2ui-button-form` 的取值；`undefined` = 不输出该属性（回退态） */
  form: string | undefined;
  /** 待提交时是否显示进度指示与「提交中…」——改造前 pending 与 disabled 长得一模一样 */
  pendingCue: boolean;
  variant: Record<string, string>;
}

/** 改造前：primary/tonal 的 hover 用 `/90`、`/80` 透明度工具类。
 *  这两族在 `var()` 颜色下**不生成任何 CSS**（实测产物里没有 `.bg-primary\/90`），
 *  等于主按钮没有 hover 反馈；保留在这里只为让回退路径与当前行为逐字一致。 */
const BUTTON_VARIANTS_LEGACY: Record<string, string> = {
  primary: "bg-primary text-on-primary border border-transparent hover:bg-primary/90",
  tonal:
    "bg-primary-container text-on-primary-container border border-transparent hover:bg-primary-container/80",
  outline: `bg-transparent text-primary border border-outline ${STATE_LAYER}`,
  borderless: `bg-transparent text-primary border border-transparent ${STATE_LAYER}`,
};

/** 形制对齐后：hover / active 的状态层由 recipes.css 用 color-mix 表达（需要 variant 标记）。 */
const BUTTON_VARIANTS_R3: Record<string, string> = {
  primary: "bg-primary text-on-primary border border-transparent",
  tonal: "bg-primary-container text-on-primary-container border border-transparent",
  outline: `bg-transparent text-primary border border-outline ${STATE_LAYER}`,
  borderless: `bg-transparent text-primary border border-transparent ${STATE_LAYER}`,
};

export function buttonFormClasses(enabled: boolean): ButtonFormClasses {
  if (!enabled) {
    return { form: undefined, pendingCue: false, variant: BUTTON_VARIANTS_LEGACY };
  }
  return { form: "r3", pendingCue: true, variant: BUTTON_VARIANTS_R3 };
}

/** R3-3 TextField 形制类名包。 */
export interface TextFieldFormClasses {
  /** `data-a2ui-field-form` 的取值；`undefined` = 不输出该属性（回退态） */
  form: string | undefined;
  /** 焦点态类名：改造前是两个 A2UI 自己写了但不生效的类（见下方实测口径） */
  focus: string;
  /** 是否把契约里的 `required` 落到 input（改造前只画一个星号） */
  requiredAttr: boolean;
}

export function textFieldFormClasses(enabled: boolean): TextFieldFormClasses {
  if (!enabled) {
    return {
      form: undefined,
      focus: "focus:border-primary focus:ring-1 focus:ring-primary/30",
      requiredAttr: false,
    };
  }
  // 焦点态改由 recipes.css 在 A2UI 自己的作用域里给（`[data-a2ui-field-form="r3"]:focus`）。
  //
  // 实测口径（不是推测）：`ring-primary/30` 在 `var()` 颜色下**不生成任何 CSS**，
  // 而改造前真正生效的焦点样式来自 App.css 的 `input.border:focus`
  //（主色 65% 边框 + 3px 10% 光晕）。也就是说旧焦点态由**应用级规则**决定：
  // A2UI 自己写的两个类，一个空操作（ring 颜色），一个被更高特异性覆盖（border 颜色）。
  // 现在收回到 A2UI 作用域：实色主色边框 + 12% 光晕，并随本片开关整体回退。
  return { form: "r3", focus: "focus:border-primary", requiredAttr: true };
}

/** R3-4 ChoiceGroup 排列开关。 */
export interface ChoiceLayoutFormClasses {
  /** `data-a2ui-choice-fill` 的取值；`undefined` = 不输出属性（保留改造前的两列网格） */
  fill: string | undefined;
}

export function choiceLayoutFormClasses(enabled: boolean): ChoiceLayoutFormClasses {
  return { fill: enabled ? "on" : undefined };
}

/** R3-4 Tabs 形制。`enabled=false` 保留改造前的类名（其中 hover 类不生成 CSS）。 */
export interface TabsFormClasses {
  /** `data-a2ui-tab-form` 的取值；`undefined` = 不输出属性（回退态） */
  form: string | undefined;
  /** 单个页签的类名 */
  tab: string;
}

const TABS_TAB_BASE =
  "a2ui-tab a2ui-pressable -mb-px min-h-8 border-b-2 border-transparent px-2.5 py-1 text-on-surface-variant " +
  motion("colors") +
  ` ${FOCUS_RING} data-[state=active]:border-primary data-[state=active]:text-primary text-sm font-medium tracking-wide`;
/** 改造前多带一个 `hover:bg-on-surface/5`——实测该类的产物为空，页签没有 hover 反馈。 */
const TABS_TAB_LEGACY = `${TABS_TAB_BASE} hover:bg-on-surface/5`;
const TABS_TAB_R3 = TABS_TAB_BASE;

export function tabsFormClasses(enabled: boolean): TabsFormClasses {
  if (!enabled) return { form: undefined, tab: TABS_TAB_LEGACY };
  return { form: "r3", tab: TABS_TAB_R3 };
}
