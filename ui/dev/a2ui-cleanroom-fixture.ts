/** Stitch 黑白稿中央画布的真实 A2UI 渲染样本；数值仅作布局演示。 */
import type { A2uiComponentDef, A2uiSurfaceSnapshot } from "../src/components/a2ui/types";

const components: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["tabs-section"] } },
  { id: "tabs-section", component: "Section", props: {
    accent: "primary",
    title: "01. 神经自适应标签流 (Morphic Tabs)",
    subtitle: "Radix Tabs · 本地切换",
    children: ["tabs"],
  } },
  { id: "tabs", component: "Tabs", props: {
    titles: ["概览流 (Overview)", "遥测明细 (Telemetry Details)", "交互表单 (Controls)"],
    selected: 0,
    children: ["overview", "details", "controls"],
  } },
  { id: "overview", component: "Column", props: { children: ["choice-section", "expression-section", "table-section"], gap: "l" } },
  { id: "details", component: "Column", props: { children: ["detail-section"], gap: "m" } },
  { id: "controls", component: "Column", props: { children: ["control-section"], gap: "m" } },

  { id: "choice-section", component: "Section", props: {
    accent: "secondary",
    title: "02. 智能单选矩阵 (Selector Matrix)",
    subtitle: "键盘可用 [1] [2] [3] · 示例选项",
    children: ["choices"],
  } },
  { id: "choices", component: "ChoiceGroup", props: {
    label: "选择优先处理的模式",
    variant: "matrix",
    mode: "single",
    selected: "选项 A · 极速吞吐模式",
    options: ["选项 A · 极速吞吐模式", "选项 B · 低功耗感知", "选项 C · 深度记忆回溯"],
    descriptions: ["High-throughput Inference [α]", "Low-latency Sensor Array [β]", "Vector Retrospective Context [γ]"],
    metrics: [["响应延迟 · 1.2ms", "99.8% 准确率"], ["响应延迟 · 4.8ms", "节能优先"], ["响应延迟 · 18.4ms", "深度召回"]],
    action: { name: "choose-preview-mode", context: { source: "cleanroom-preview" } },
  } },

  { id: "expression-section", component: "Section", props: {
    accent: "warning",
    title: "03. 表达力矩阵 (Chip · Stat · Progress)",
    subtitle: "演示数据 · 五种语义状态",
    children: ["chips", "metrics-layout"],
  } },
  { id: "chips", component: "Row", props: { children: ["chip-neutral", "chip-primary", "chip-secondary", "chip-tertiary", "chip-error"], gap: "s", wrap: true } },
  { id: "chip-neutral", component: "Chip", props: { label: "核心中性", tone: "neutral" } },
  { id: "chip-primary", component: "Chip", props: { label: "强调 · 高优先级", tone: "primary", icon: "star" } },
  { id: "chip-secondary", component: "Chip", props: { label: "数据流", tone: "secondary" } },
  { id: "chip-tertiary", component: "Chip", props: { label: "次要感知节点", tone: "tertiary" } },
  { id: "chip-error", component: "Chip", props: { label: "异常阻断", tone: "error", icon: "x" } },
  { id: "metrics-layout", component: "Row", props: { children: ["stat-card", "progress-card"], layout: "metrics", gap: "m" } },
  { id: "stat-card", component: "Card", props: { variant: "outlined", children: ["stats"] } },
  { id: "stats", component: "Row", props: { children: ["stat-one", "stat-two", "stat-three"], layout: "three", gap: "s" } },
  { id: "stat-one", component: "Stat", props: { value: "20", label: "组件总数", hint: "catalog m3/v1" } },
  { id: "stat-two", component: "Stat", props: { value: "4", label: "文本层级", hint: "Typography Spec", tone: "secondary" } },
  { id: "stat-three", component: "Stat", props: { value: "10", label: "主题包", hint: "Morphic Themes", tone: "primary" } },
  { id: "progress-card", component: "Card", props: { variant: "outlined", children: ["progress-column"] } },
  { id: "progress-column", component: "Column", props: { children: ["progress-one", "progress-two", "progress-ring"], gap: "m" } },
  { id: "progress-one", component: "Progress", props: { label: "确定进度 (Deterministic Convergence)", value: 72, tone: "primary" } },
  { id: "progress-two", component: "Progress", props: { label: "不确定拟合度 (Entropy Fit)", value: 45, tone: "secondary" } },
  { id: "progress-ring", component: "Progress", props: { label: "环形推理载荷 (Neural Radial Load)", value: 68, variant: "circular", tone: "secondary" } },

  { id: "table-section", component: "Section", props: {
    accent: "danger",
    title: "04. 智能数据网格 (Generative DataTable)",
    subtitle: "3 行示例 · 多字段映射",
    children: ["table"],
  } },
  { id: "table", component: "DataTable", props: {
    columns: ["组件标识", "类别", "渲染规格", "状态", "操作说明"],
    rows: [
      ["Text", "文本排版", "Text / variant", "就绪", "层级展示"],
      ["DataTable", "数据网格", "columns / rows", "就绪", "只读对照"],
      ["Card", "容器", "outlined / filled", "就绪", "查看结构"],
    ],
  } },

  { id: "detail-section", component: "Section", props: { title: "遥测明细", subtitle: "演示数据", children: ["detail-table"] } },
  { id: "detail-table", component: "DataTable", props: {
    columns: ["组件", "类别", "状态"],
    rows: [["Tabs", "导航", "可切换"], ["ChoiceGroup", "交互", "可选择"], ["Progress", "进度", "展示中"]],
  } },
  { id: "control-section", component: "Section", props: { title: "交互表单", subtitle: "本地预览", children: ["control-field"] } },
  { id: "control-field", component: "TextField", props: { label: "任务名称", placeholder: "输入示例内容" } },
];

export const cleanroomSample: A2uiSurfaceSnapshot = {
  surfaceId: "cleanroom-matrix-preview",
  revision: 1,
  themeId: "technical",
  title: "A2UI 组件画布",
  summary: "Stitch 黑白稿中央画布对照；本样本的指标与数据仅用于视觉预览。",
  components,
  dataModel: {},
};
