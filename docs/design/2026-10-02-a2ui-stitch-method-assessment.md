# 借鉴 Stitch 工作方式改进 A2UI 视觉质量

日期：2026-10-02。阶段：DESIGN。状态：Proposed；本次没有接入 Stitch、修改运行时代码或更改功能完成状态。

## 可确认的公开事实

Google 2025 年介绍 Stitch 时明确其用 Gemini 的多模态能力接收文字、图片或线框，生成界面及前端代码；支持主题选择、设计变体、交互式修改与 Figma 导出：[Google Developers Blog](https://developers.googleblog.com/stitch-a-new-way-to-design-uis/)。2026 年 Google 又介绍了可纳入文字、图片、代码的设计画布、跨项目演进的设计 Agent、交互原型、即时点评与设计规则导入/导出：[Google Blog](https://blog.google/innovation-and-ai/models-and-research/google-labs/stitch-ai-ui-design/)。Google 的 [DESIGN.md 说明](https://blog.google/innovation-and-ai/models-and-research/google-labs/stitch-design-md/)强调角色化颜色与品牌规则，以免生成时反复猜测设计意图。公开资料没有披露 Stitch 的完整内部模型链、训练数据、排序器或自动审美打分算法；不能将这些猜测写成事实。

Google 开源的 [Stitch 生成技能](https://github.com/google-labs-code/stitch-skills/blob/main/plugins/stitch-design/skills/generate-design/SKILL.md) 展示了一种可参考的**工具工作流**：先识别项目设计系统，再把页面目的、平台、结构写清楚；主题在项目级约束，布局/内容在页面级描述；生成后预览并针对局部修改。它是公开工具指导，不足以证明 Stitch 产品内部完全按相同流程实现。

## Trilobite 当前差距

- 当前 `render_ui` 要求模型一次产出 A2UI 消息与组件树；工具描述、`agent-generated-ui/SKILL.md` 已有头条、栏目、List、字段、图片及主题提示，但主要在校验 JSON/字段，并不评估渲染后的视觉层级。生成后没有“截图 → 视觉点评 → 定点修正”的闭环。
- 前端 `A2uiSurfaceCard` 按组件 catalog 和 `themeId` 渲染固定视觉形制；模型可以选语义组件，无法控制完整页面的版式节奏。现有 editorial 配方使外层、头条和次卡使用相近色调，视觉权重仍容易接近。
- Stitch 是设计时高保真屏幕工作台，Trilobite A2UI 是对话中的实时、可信内容界面。不能把 Stitch 生成的自由 HTML/CSS 直接放入聊天渲染链；应保留 catalog 白名单、数据校验和操作授权边界。

## 建议借鉴的三层方法

1. **持久设计语境**：建立本仓简短的 A2UI 视觉规范，包含品牌语气、颜色角色、字阶、密度、容器/图片规则，以及 editorial/technical 等配方的使用边界。它应与实际 CSS token 和 catalog 对应，避免另外维护一套会漂移的色值。界面生成时只传递相关配方与页面目的，不重复塞入长篇泛化技能。
2. **先选构图，再装内容**：模型先确定用户任务、内容类型、主次与主题；新闻类由受控 `feed` 形制安排头条、重点次条与紧凑列表。模型提交语义字段和优先级，渲染器按 surface 宽度、图片有无及条目数决定列数、图片比例与折叠。主题负责外观，构图负责层级，新闻数据负责事实。
3. **视觉反馈循环**：开发阶段用同一份真实新闻 JSON，在宽/窄、明/暗下渲染当前版与候选版截图，按首屏焦点、信息密度、扫读、截断、品牌一致性与可访问性人工点评，并将明确失败项固化成回归规则。后续可探索机器视觉点评，但不应在每次实时生成时增加多轮截图/模型调用，除非延迟和稳定性可接受。

## 最小试点与验收

只做新闻 `feed` 一个试点，不新增通用自由布局引擎。以现有真实新闻样本固定内容和图片，提供当前版与新形制同屏对照。候选版应让头条成为唯一高权重区域，次条采用中性色背景、紧凑元数据与合理图片比例；时间不显示原始 ISO 字符串。宽面板支持重点/普通项分区，窄面板能自然折叠且无横向溢出。再由用户在真实窗口验证观感；通过前不调整 `features.json`。

若试点有效，再把构图选项推广到方案对比和数据概览。Stitch 可作为离线原型或参考图来源；其生成代码不能直接替代现有 A2UI catalog 与授权机制。
