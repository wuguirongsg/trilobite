# A2UI 对 material-3-skill 的采用边界

日期：2026-10-02 09:55（Asia/Shanghai）
状态：Proposed（设计建议，尚未实施）

## 背景

用户对比新闻 A2UI 与 Material 官网后，询问引入 [`hamen/material-3-skill`](https://github.com/hamen/material-3-skill) 是否能提升生成品质。现有 A2UI 已有新闻语义组件、主题色板与视觉配方，但截图仍存在同色同权重卡片、元信息拥挤与原始 ISO 时间戳等问题。第三方技能主要面向 Jetpack Compose，Web 部分有限。

## 建议

将该技能用作开发期审计资料，提炼 Web 适用的颜色角色、排版层级、形状、布局与可访问性规则。先以固定新闻内容实现受控的响应式 feed 形制，再把必要规则写入本仓 A2UI 生成指导和组件。不要把原版技能直接注入 Trilobite Agent：运行时技能加载链、A2UI catalog 与 React 渲染器都有自己的约束，通用 Compose/Flutter 示例无法直接执行。

## 验证与边界

用同一份新闻数据对照当前版与新形制，分别检查宽窄 surface 的首屏重点、普通项密度、图片裁切、来源/时间/链接扫读。保持现有功能验收状态；L2/V5 按原计划独立验收。本决策为 proposed，不代表已安装第三方技能或已实现新布局。

详细分析见 [`docs/design/2026-10-02-a2ui-material-3-skill-assessment.md`](../../../docs/design/2026-10-02-a2ui-material-3-skill-assessment.md)。
