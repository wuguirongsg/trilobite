/** Radix interaction preview: synthetic content, no conversation data. */
import type { A2uiComponentDef, A2uiSurfaceSnapshot } from "../src/components/a2ui/types";

export const trialRows = [
  ["新闻条目完整信息", "P0", "真实模型生成、原文链接与时间校验"],
  ["实体条目", "P0", "多条真实生成与窄宽明暗截图"],
  ["L2 提交型", "P0", "选择组完整提交流程验收"],
  ["构图质量", "P0", "固定场景下的真实生成对照"],
  ["表现力包", "P0", "用 Chip、Stat、DataTable 表达信息"],
  ["主题色回归", "P2", "多套主题在浅色与暗色下检查"],
  ["设计门槛", "P1", "补充可判断的生成结果规则"],
  ["总收口", "P1", "生成、提交、回放串成闭环"],
] as const;

export const trialOptions = [
  "先重启应用，用真实模型完成场景验收",
  "先补选择组的完整提交流程",
  "先补设计门槛与视觉回归",
  "继续完善主题与排版模板",
  "优先核查新闻链接与配图",
  "先整理演示与验收记录",
] as const;

const components: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["intro", "open", "next", "multiSection"] } },
  { id: "intro", component: "Text", props: {
    text: "本 Sprint 有 8 项待收口，其中 5 项需要在真实生成场景中验证。",
    variant: "body",
  } },
  { id: "open", component: "Section", props: {
    title: "未收口项", subtitle: "按优先级梳理", children: ["tabs"],
  } },
  { id: "tabs", component: "Tabs", props: {
    titles: ["任务", "验收说明"], children: ["table", "details"],
  } },
  { id: "table", component: "DataTable", props: {
    caption: "功能与验收重点",
    columns: ["功能", "优先级", "主要卡点"],
    rows: trialRows.map((row) => [...row]),
  } },
  { id: "details", component: "Text", props: {
    text: "使用方向键切换页签；选择下一步时，方向键仅移动焦点，按 Space 或 Enter 才提交。",
    variant: "body",
  } },
  { id: "next", component: "Section", props: {
    title: "下一步先做哪个？", subtitle: "点一项即可提交", children: ["choices"],
  } },
  { id: "choices", component: "ChoiceGroup", props: {
    mode: "single", options: [...trialOptions],
    action: { name: "choose_next_step" },
  } },
  { id: "multiSection", component: "Section", props: {
    title: "验收时关注什么？", subtitle: "多选后确认提交", children: ["multiChoices"],
  } },
  { id: "multiChoices", component: "ChoiceGroup", props: {
    mode: "multi", options: ["键盘操作", "紧凑间距", "明暗配色"],
    confirmLabel: "确认关注点", action: { name: "choose_review_focus" },
  } },
];

export const trialSnapshot: A2uiSurfaceSnapshot = {
  surfaceId: "radix-interaction-preview",
  revision: 1,
  title: "A2UI Sprint 未收口项与下一步",
  summary: "固定结构样本，用于检查紧凑度与键盘交互。",
  themeId: "technical",
  components,
  dataModel: {},
};
