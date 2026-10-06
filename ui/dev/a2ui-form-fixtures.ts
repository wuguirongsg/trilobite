/** R3 形制切片样本（**追加**，不改 R0 的四个固定样本）。
 *
 * 为什么需要单独一份：R0 的 news / task / entity / comparison 里**没有任何一列满足
 * 「整列纯数字」**——"P0"、"10-06"、"$1.2k"、"68 ms" 都不通过 `isNumericCell` 的规则。
 * 于是 R3-1 最硬的一条（数值列右对齐 + 等宽数字）在那四份样本上根本看不出来。
 *
 * 本样本刻意取契约上限形状：**6 列 × 30 行**（`catalog.py` 的 maxColumns / maxRows），
 * 含三列纯数字（预估 / 已用 / 完成度）与一列看似数字其实不是（截止 "10-06"），
 * 用来同时检验：数值列右对齐、等宽数字、非数字列不误判、以及窄屏下是**容器内横向滚动**
 * 而不是把列压扁。
 *
 * 只读、只供开发期 `/a2ui-baseline.html?sample=r3table` 渲染，不进生产构建。
 */
import type { A2uiComponentDef, A2uiSurfaceSnapshot } from "../src/components/a2ui/types";

const R3_TABLE_ROWS: string[][] = [
  ["重构 A2UI 契约校验", "阿岚", "8", "6", "75%", "10-06"],
  ["数据表形制对齐", "阿岚", "6", "5", "83%", "10-06"],
  ["图标适配回归", "小周", "3", "3", "100%", "10-05"],
  ["场景模板骨架", "小周", "10", "9", "90%", "10-07"],
  ["真实生成留证", "阿岚", "12", "7", "58%", "10-09"],
  ["主题包对比度校验", "小何", "4", "4", "100%", "10-04"],
  ["窄屏与暗色抽样", "小何", "5", "2", "40%", "10-10"],
  ["键盘可达性核查", "小周", "3", "1", "33%", "10-10"],
  ["快照回放回归", "阿岚", "6", "3", "50%", "10-11"],
  ["构建体积对比", "小何", "2", "1", "50%", "10-11"],
  ["L2 提交幂等验证", "小周", "5", "5", "100%", "10-03"],
  ["过期需求清理", "阿岚", "4", "0", "0%", "10-12"],
  ["语音表达层复测", "小何", "3", "2", "67%", "10-12"],
  ["数学渲染前端单测", "小周", "4", "3", "75%", "10-08"],
  ["自动召回路由评估", "阿岚", "8", "1", "13%", "10-13"],
  ["侧车回归全量跑", "小何", "6", "6", "100%", "10-02"],
  ["文档与验收记录", "阿岚", "5", "2", "40%", "10-13"],
  ["主题选择器实机核对", "小周", "2", "2", "100%", "10-02"],
  ["新闻原文链接抽查", "小何", "3", "3", "100%", "10-03"],
  ["实体属性行对照", "阿岚", "4", "4", "100%", "10-04"],
  ["候选主题截图归档", "小何", "5", "5", "100%", "10-05"],
  ["组件白名单互校", "小周", "2", "2", "100%", "10-03"],
  ["生成技能版本对齐", "阿岚", "1", "1", "100%", "10-06"],
  ["旧快照兼容性检查", "小何", "3", "2", "67%", "10-08"],
  ["窄容器堆叠行为", "小周", "4", "1", "25%", "10-14"],
  ["图标未知占位验证", "阿岚", "2", "2", "100%", "10-05"],
  ["构建门禁三道校验", "小何", "6", "6", "100%", "10-02"],
  ["对话块接线回归", "小周", "4", "4", "100%", "10-04"],
  ["总验收矩阵填写", "阿岚", "7", "0", "0%", "10-15"],
  ["交付说明与打包", "小何", "3", "0", "0%", "10-15"],
];

const components: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["section"] } },
  { id: "section", component: "Section", props: {
    title: "任务进度", subtitle: "30 条 · 6 列（契约上限）", variant: "plain", children: ["tbl"],
  } },
  { id: "tbl", component: "DataTable", props: {
    caption: "共 30 行 · 预估 / 已用 / 完成度为纯数字列，截止为文本列",
    columns: ["任务", "负责", "预估(h)", "已用(h)", "完成度", "截止"],
    rows: R3_TABLE_ROWS,
  } },
];

export const formR3TableSample: A2uiSurfaceSnapshot = {
  surfaceId: "form-r3-table", revision: 1, themeId: "technical",
  title: "任务进度表",
  summary: "R3-1 形制样本：6 列 × 30 行，含三列纯数字与一列伪数字（截止）。",
  components, dataModel: {},
};

/* ── R3-2：Chip / Stat / Progress ─────────────────────────────────────────── */

/** 为什么还要一份：R0 四个样本里 Chip/Stat 只是零星出现（任务总览各 3~4 个），
 *  Progress **一次都没出现**，也没有任何一份把「五种 tone 并排」或
 *  「0 / 中间值 / 100 / 不确定」四种进度状态并排。R3-2 要核对 tone 层级与明暗，
 *  没有并排样本就没法对照——和 R3-1 补 6×30 表是同一个理由。 */

const CHIP_TONES = ["neutral", "primary", "secondary", "tertiary", "error"] as const;

const CHIP_LABEL: Record<(typeof CHIP_TONES)[number], string> = {
  neutral: "未标注",
  primary: "进行中",
  secondary: "待排期",
  tertiary: "已归档",
  error: "已逾期",
};

const CHIP_ICON: Record<(typeof CHIP_TONES)[number], string> = {
  neutral: "tag",
  primary: "play",
  secondary: "clock",
  tertiary: "folder",
  error: "x",
};

const chipComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["secChip", "secStat", "secProg"] } },

  { id: "secChip", component: "Section", props: {
    title: "Chip · 五种 tone", subtitle: "纯文字 / 带图标 / 计数", variant: "plain", children: ["chipCol"],
  } },
  { id: "chipCol", component: "Column", props: { children: ["chipRow1", "chipRow2", "chipRow3"], gap: "s" } },
  { id: "chipRow1", component: "Row", props: { children: CHIP_TONES.map((t) => `chip-${t}-1`), gap: "s", wrap: true } },
  { id: "chipRow2", component: "Row", props: { children: CHIP_TONES.map((t) => `chip-${t}-2`), gap: "s", wrap: true } },
  { id: "chipRow3", component: "Row", props: { children: ["chip-count-1", "chip-count-2", "chip-count-3"], gap: "s", wrap: true } },
  ...CHIP_TONES.map((tone) => ({
    id: `chip-${tone}-1`, component: "Chip", props: { label: CHIP_LABEL[tone], tone },
  })),
  ...CHIP_TONES.map((tone) => ({
    id: `chip-${tone}-2`, component: "Chip", props: { label: CHIP_LABEL[tone], tone, icon: CHIP_ICON[tone] },
  })),
  { id: "chip-count-1", component: "Chip", props: { label: "12 项", tone: "primary" } },
  { id: "chip-count-2", component: "Chip", props: { label: "3 项", tone: "primary" } },
  { id: "chip-count-3", component: "Chip", props: { label: "128 项", tone: "primary" } },

  { id: "secStat", component: "Section", props: {
    title: "Stat · tone 与三级层级", subtitle: "数值 / 标签 / 补充说明", variant: "plain", children: ["statRow"],
  } },
  { id: "statRow", component: "Row", props: { children: ["st1", "st2", "st3", "st4", "st5", "st6"], gap: "l", wrap: true } },
  { id: "st1", component: "Stat", props: { value: "12", label: "待办任务", hint: "今天到期 3" } },
  { id: "st2", component: "Stat", props: { value: "3", label: "P0", hint: "2 项超期", tone: "error" } },
  { id: "st3", component: "Stat", props: { value: "8", label: "进行中", tone: "primary" } },
  { id: "st4", component: "Stat", props: { value: "4", label: "待排期", tone: "secondary" } },
  { id: "st5", component: "Stat", props: { value: "2", label: "已归档", tone: "tertiary" } },
  { id: "st6", component: "Stat", props: { value: "87%", label: "本周完成率", hint: "目标 80%" } },

  { id: "secProg", component: "Section", props: {
    title: "Progress · 状态与明暗", subtitle: "0 / 中间值 / 100 / 不确定 / 环形", variant: "plain", children: ["progCol"],
  } },
  { id: "progCol", component: "Column", props: { children: ["pg1", "pg2", "pg3", "pg4", "pg5", "pg6", "pg7"], gap: "m" } },
  { id: "pg1", component: "Progress", props: { value: 0, label: "尚未开始" } },
  { id: "pg2", component: "Progress", props: { value: 42, label: "进行中" } },
  { id: "pg3", component: "Progress", props: { value: 100, label: "已完成" } },
  { id: "pg4", component: "Progress", props: { label: "不确定（无 value）" } },
  { id: "pg5", component: "Progress", props: { value: 62, label: "环形 62%", variant: "circular" } },
  { id: "pg6", component: "Progress", props: { label: "环形不确定", variant: "circular" } },
  { id: "pg7", component: "Progress", props: { value: 35, label: "错误态 35%", tone: "error" } },
];

export const formR3ChipsSample: A2uiSurfaceSnapshot = {
  surfaceId: "form-r3-chips", revision: 1, themeId: "technical",
  title: "Chip / Stat / Progress",
  summary: "R3-2 形制样本：五种 tone 并排的 Chip、带/不带 hint 的 Stat、四种状态的 Progress。",
  components: chipComponents, dataModel: {},
};

/* ── R3-3：Button / TextField / Card ─────────────────────────────────────── */

/** 主表面：四种 variant 的可点按钮 + 可静态呈现的状态（未绑定动作 / 已提交）+ 输入框 + 卡片三 variant。
 *  「提交中」不是静态状态——截图脚本会点它并让提交通道挂起（`?holdSubmit=1`）。 */
export const FORM_R3_SURFACE = "form-r3-form";
export const FORM_R3_REVISION = 3;
/** 已提交状态的幂等键来源（与 submit.ts 的 buildIdempotencyKey 同一约定）。 */
export const FORM_R3_SUBMITTED_ID = "btn-submitted";
export const FORM_R3_SUBMITTED_ACTION = "confirm-plan";
/** 过期修订表面：latestRevisions 被刻意推到 9，用来呈现「界面已更新」的禁用态。 */
export const FORM_R3_STALE_SURFACE = "form-r3-stale";
export const FORM_R3_STALE_LATEST = 9;

const formR3Components: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: {
    children: ["secVariants", "secStates", "secFields", "secCards"], gap: "l",
  } },

  { id: "secVariants", component: "Section", props: {
    title: "Button · 四种 variant", subtitle: "全部已绑定动作，可点",
    variant: "plain", children: ["rowVariants"],
  } },
  { id: "rowVariants", component: "Row", props: {
    children: ["btn-primary", "btn-tonal", "btn-outline", "btn-borderless"], gap: "s", wrap: true,
  } },
  { id: "btn-primary", component: "Button", props: {
    label: "开始执行", variant: "primary", icon: "play", action: { name: "r3-primary", context: { scope: "r3" } },
  } },
  { id: "btn-tonal", component: "Button", props: {
    label: "稍后提醒", variant: "tonal", icon: "clock", action: { name: "r3-tonal", context: { scope: "r3" } },
  } },
  { id: "btn-outline", component: "Button", props: {
    label: "查看详情", variant: "outline", icon: "external-link", action: { name: "r3-outline", context: { scope: "r3" } },
  } },
  { id: "btn-borderless", component: "Button", props: {
    label: "忽略", variant: "borderless", icon: "x", action: { name: "r3-borderless", context: { scope: "r3" } },
  } },

  { id: "secStates", component: "Section", props: {
    title: "Button · 状态", subtitle: "未绑定动作 / 已提交 / 提交中（截图时点击）",
    variant: "plain", children: ["rowStates"],
  } },
  { id: "rowStates", component: "Row", props: {
    children: ["btn-noaction", FORM_R3_SUBMITTED_ID, "btn-pending"], gap: "s", wrap: true,
  } },
  { id: "btn-noaction", component: "Button", props: { label: "未绑定动作", variant: "primary" } },
  { id: FORM_R3_SUBMITTED_ID, component: "Button", props: {
    label: "确认计划", variant: "primary", icon: "check",
    action: { name: FORM_R3_SUBMITTED_ACTION, context: { scope: "r3" } },
  } },
  { id: "btn-pending", component: "Button", props: {
    label: "确认提交", variant: "primary", icon: "check",
    action: { name: "r3-pending", context: { scope: "r3" } },
  } },

  { id: "secFields", component: "Section", props: {
    title: "TextField · 标签与必填", subtitle: "文本 / 必填 / 数字 / 日期",
    variant: "plain", children: ["colFields"],
  } },
  { id: "colFields", component: "Column", props: {
    children: ["fld-title", "fld-owner", "fld-hours", "fld-due"], gap: "m",
  } },
  { id: "fld-title", component: "TextField", props: {
    label: "任务名称", value: "A2UI 形制对齐", placeholder: "例如：重构契约校验",
  } },
  { id: "fld-owner", component: "TextField", props: {
    label: "负责人", required: true, placeholder: "未指定",
  } },
  { id: "fld-hours", component: "TextField", props: { label: "预估工时", inputType: "number", value: "8" } },
  { id: "fld-due", component: "TextField", props: { label: "截止日期", inputType: "date", value: "2026-10-15" } },

  { id: "secCards", component: "Section", props: {
    title: "Card · 三种 variant", subtitle: "outlined（默认）/ filled / elevated",
    variant: "plain", children: ["rowCards"],
  } },
  { id: "rowCards", component: "Row", props: {
    children: ["card-outlined", "card-filled", "card-elevated"], gap: "m", wrap: true,
  } },
  { id: "card-outlined", component: "Card", props: {
    title: "描边卡（默认）", variant: "outlined", children: ["card-outlined-txt"],
  } },
  { id: "card-outlined-txt", component: "Text", props: { text: "成排出现时的默认形制，边界由 outline 角色表达。" } },
  { id: "card-filled", component: "Card", props: {
    title: "填充卡", variant: "filled", children: ["card-filled-txt"],
  } },
  { id: "card-filled-txt", component: "Text", props: { text: "单独一块需要强调时使用，不用于列表条目。" } },
  { id: "card-elevated", component: "Card", props: {
    title: "抬升卡", variant: "elevated", children: ["card-elevated-txt"],
  } },
  { id: "card-elevated-txt", component: "Text", props: { text: "浮在表面之上，阴影只到 1 级。" } },
];

export const formR3FormSample: A2uiSurfaceSnapshot = {
  surfaceId: FORM_R3_SURFACE, revision: FORM_R3_REVISION, themeId: "technical",
  title: "按钮 / 输入框 / 卡片",
  summary: "R3-3 形制样本：Button 四 variant 与状态、TextField 标签与必填、Card 三 variant。",
  components: formR3Components, dataModel: {},
};

/** 过期修订：同一组按钮，但 latestRevisions 指向修订 9 → 全部禁用并说明原因。 */
const staleComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["secStale"] } },
  { id: "secStale", component: "Section", props: {
    title: "Button · 过期修订", subtitle: "界面已更新到修订 9，本卡仍是修订 2",
    variant: "plain", children: ["rowStale"],
  } },
  { id: "rowStale", component: "Row", props: { children: ["stale-btn", "stale-choice"], gap: "s", wrap: true } },
  { id: "stale-btn", component: "Button", props: {
    label: "确认（旧修订）", variant: "primary", action: { name: "r3-stale", context: { scope: "r3" } },
  } },
  { id: "stale-choice", component: "ChoiceGroup", props: {
    label: "旧修订的选择组", mode: "single", options: ["方案 A", "方案 B"],
    action: { name: "r3-stale-choice", context: { scope: "r3" } },
  } },
];

export const formR3StaleSample: A2uiSurfaceSnapshot = {
  surfaceId: FORM_R3_STALE_SURFACE, revision: 2, themeId: "technical",
  title: "过期修订的提交件",
  summary: "R3-3 状态样本：revision 门控生效时的禁用形制与原因文案。",
  components: staleComponents, dataModel: {},
};

/* ── R3-4：Tabs / ChoiceGroup ────────────────────────────────────────────── */

/** 为什么单独一份：R0 四个样本里 ChoiceGroup 最多 3 项、且都落在窄容器；
 *  宽容器（≥720px）会切到两列网格，**奇数项**会在第二行右侧留空——这条只有在
 *  一份「3 项 + 宽容器」的样本上才看得见。Tabs 在 R0 样本里也一次都没出现。 */

const choiceComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: {
    children: ["secOdd", "secEven", "secMulti", "secTabs"], gap: "l",
  } },

  { id: "secOdd", component: "Section", props: {
    title: "ChoiceGroup · 3 项（奇数）", subtitle: "宽容器两列时第二行右侧留白",
    variant: "plain", children: ["cg-odd"],
  } },
  { id: "cg-odd", component: "ChoiceGroup", props: {
    label: "优先处理哪一项？", mode: "single",
    options: ["补齐契约校验", "先做真实生成验证", "暂缓，等下周评审"],
    action: { name: "r3-pick", context: { scope: "r3" } },
  } },

  { id: "secEven", component: "Section", props: {
    title: "ChoiceGroup · 4 项（偶数）", subtitle: "两列时整行填满",
    variant: "plain", children: ["cg-even"],
  } },
  { id: "cg-even", component: "ChoiceGroup", props: {
    label: "本周先做哪两片？", mode: "single",
    options: ["Button / TextField / Card", "Tabs / ChoiceGroup", "图标库取舍", "R1 主题适配"],
    action: { name: "r3-pick2", context: { scope: "r3" } },
  } },

  { id: "secMulti", component: "Section", props: {
    title: "ChoiceGroup · multi", subtitle: "勾选后由确认按钮提交",
    variant: "plain", children: ["cg-multi"],
  } },
  { id: "cg-multi", component: "ChoiceGroup", props: {
    label: "选择要纳入本轮的范围", mode: "multi", confirmLabel: "确认范围",
    options: ["组件形制对齐", "真实生成复验", "主题适配试点"],
    action: { name: "r3-scope", context: { scope: "r3" } },
  } },

  { id: "secTabs", component: "Section", props: {
    title: "Tabs · 三个页签", subtitle: "默认选中第一个；切换只改本地状态",
    variant: "plain", children: ["tabs"],
  } },
  { id: "tabs", component: "Tabs", props: {
    titles: ["总览", "详细清单", "风险与依赖"], selected: 0,
    children: ["tab-1", "tab-2", "tab-3"],
  } },
  { id: "tab-1", component: "Text", props: { text: "总览：三片组件形制对齐已交付，剩主题适配与总验收。" } },
  { id: "tab-2", component: "Text", props: { text: "详细清单：DataTable / Chip / Stat / Progress 已对齐；Button、TextField、Card、Tabs、ChoiceGroup 本片处理。" } },
  { id: "tab-3", component: "Text", props: { text: "风险：轨道对比度仍低于 3:1；图标库取舍未定；Themes 是否进生产待隔离验证。" } },
];

export const formR3ChoiceSample: A2uiSurfaceSnapshot = {
  surfaceId: "form-r3-choice", revision: 1, themeId: "technical",
  title: "选择组与页签",
  summary: "R3-4 形制样本：奇数/偶数/多选 ChoiceGroup 与三页签 Tabs。",
  components: choiceComponents, dataModel: {},
};

/** 样本 → 页面快照（`r3form` 同时渲染主表面与过期表面）。 */
export const formSamples: Record<string, A2uiSurfaceSnapshot> = {
  r3table: formR3TableSample,
  r3chips: formR3ChipsSample,
  r3form: formR3FormSample,
  r3stale: formR3StaleSample,
  r3choice: formR3ChoiceSample,
};

/** 开发页在渲染前要给 store 播种的状态（只影响对应样本）。 */
export const formStateSeeds: Record<
  string,
  { submittedKeys?: string[]; latestRevisions?: Record<string, number> }
> = {
  r3form: {
    submittedKeys: [
      `${FORM_R3_SURFACE}:${FORM_R3_SUBMITTED_ID}:${FORM_R3_REVISION}:${FORM_R3_SUBMITTED_ACTION}`,
    ],
  },
  r3stale: { latestRevisions: { [FORM_R3_STALE_SURFACE]: FORM_R3_STALE_LATEST } },
};
