# A2UI 借鉴 Stitch 的范围

日期：2026-10-02 10:01（Asia/Shanghai）
状态：Proposed

## 背景

用户希望解释 Google Stitch 的设计感来源，并评估 Trilobite 能否借鉴。Google 公开了多模态设计输入、项目级设计系统和可视化迭代等能力，未披露完整内部算法。Trilobite 当前以 A2UI 组件树一次生成和 catalog 渲染为主，缺少视觉结果点评闭环。

## 建议

先做一个新闻 feed 试点：将品牌/主题规则整理为与现有 token 一致的简短视觉规范；模型负责内容语义与优先级，渲染器负责受控响应式构图；开发阶段用同内容宽窄截图进行对照、点评和局部修正。保留 A2UI 组件白名单、真实数据约束与操作授权边界。Stitch 可用于离线探索参考方案，生成代码不直接进入实时渲染。

## 状态

这是设计建议，未接入 Stitch，也未实现视觉反馈循环。验收与具体步骤见 [`docs/design/2026-10-02-a2ui-stitch-method-assessment.md`](../../../docs/design/2026-10-02-a2ui-stitch-method-assessment.md)。
