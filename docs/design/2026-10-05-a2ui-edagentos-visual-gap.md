# A2UI 与 EdAgentOS 生成界面视觉差距分析

日期：2026-10-05。状态：**分析 / 提案**，未实施。范围：用户提供的「A2UI Sprint 未收口项与下一步」截图、对应本机 A2UI 快照，以及两个仓库的现有实现。未取得 EdAgentOS 对同一输入的实测截图，因此结论是结构与实现对照，不是同条件视觉 A/B 结果。

## 样本事实

- 对应快照使用 `technical` 主题，共 6 个节点：根 `Column`、一段 `Text`、两组 `Section`、一张 8 行 `DataTable` 和一个带动作的单选 `ChoiceGroup`。选择组有 **6 个选项**。截图中的表格和选择并非纯 Markdown 降级；渲染器按模型给出的树正常工作。
- 页面希望用户理解 8 项未收口、5 项 P0 并选下一步，但模型把主信息全放进等权表格，优先级只以 P0/P1/P2 字符表示。六个决策选项在长表之后，视觉上缺少主建议与次级选项的区别。
- `AgentPanel.tsx` 的消息列限制为 820px，A2UI Surface 又有自身画布和内边距。阅读列宽本身合理，但「状态总览 + 行动选择」这种工作台内容被当成阅读文档使用，截图中的大块周边留白没有承担信息结构。

## 主要差距

| 层次 | 当前 Trilobite | EdAgentOS 现有实现 | 在这张图中的后果 |
|---|---|---|---|
| 生成前的页面选型 | `render_ui` 提供组件清单，并对新闻、表格、选择给出局部规则；没有任务总览/决策页的成套构图范式 | `amnw_guide.py` 按新闻、对比、向导、确认/决策等场景提示先选版式 | 模型虽选对 DataTable 和 ChoiceGroup，却未把摘要、重点和行动编排成页面 |
| 组件成品度 | DataTable 是自研原生表格，主要处理对齐、表头与基础间距 | `EdDataTable` 封装 PrimeVue，具备容器边框/圆角、行状态、hover/focus/selection；`EdCard`、`EdButton` 同属一套 `Ed*` 组件 | A2UI 表格像文档内表格，选择区和数据区缺少明显的产品界面层次 |
| 主题表达 | 10 个色板映射为 4 个风格配方；`technical` 用等宽字体做标题和元信息，但不决定页面原型 | 8 个 Design Pack 带字体、表面、边框、阴影和给 Agent 的风格描述；原生组件另有全局 token | 当前主题改变了字与色，未使「任务决策」形成有识别度的构图。EdAgentOS 的方案也曾记录相同的“换肤但构图相似”问题，不能把其规划稿视作已实施能力 |
| 信息密度 | 8 行 × 3 列首先占据视线；行内关键状态只有普通文本 | EdAgentOS 至少提供 `EdBadge`、`EdStat`、`EdKpiStrip`、`EdTimeline` 等成品形态，并在写作指南里按场景选择 | A2UI 也已有 Chip/Stat/Progress，但这次生成只用了通用表格，说明「有组件」没有转化为「正确使用」 |
| 交互重点 | `ChoiceGroup` 已带动作，却有 6 个单选项且在表格之后；截图里按钮/选中 affordance 很弱 | EdButton/EdCard 明确 primary、secondary、ghost、hover/focus 等视觉状态 | 用户不易快速判断推荐选择与操作成本；具体是否禁用需要在运行窗口核实 |

## 核心判断

用户所说的“像原始结构样品”有实现依据。缺的主要是**宿主拥有的场景级页面模板**：模型只选内容类型、信息角色和有限版式，渲染端使用预置 CSS/组件规则完成整页。已有色板、字级和单个组件 CSS 是底座，但不能单独解决这张图的构图。

这里的“CSS 主题模板”应分两层：

1. **视觉主题**：品牌色、字体、背景、文字、圆角、密度与状态，继续由白名单 token 管理。
2. **页面原型**：新闻 feed、实体目录、状态总览、对比、决策等，每种规定标题、摘要、重点、详情、行动区如何组合与响应式折列。模型选择原型和语义数据，宿主拥有 CSS；不向模型开放任意 CSS/HTML。

## 建议顺序

1. 先以本截图快照做固定基线，设计一个「任务总览 + 决策」原型：顶部 8/5/1 等关键数值或状态摘要；P0 项优先显示为可扫读列表；完整 8 行表格降为详情；行动区给一个明确推荐，其他选项分组或折叠。是否能展示 8/5/1 须从真实数据计算，不能凭样式虚构。
2. 给该原型写宿主 CSS 和对应组件组合规则，技术主题的等宽字体主要用于 ID/路径/数值，中文标题和正文保持易读。统一表格、选择项、焦点、禁用与 hover 状态。
3. 在生成指导中要求先选页面原型、再分配内容角色；对「全部状态塞入 DataTable + 超过 4 个同权选项」做可解释的构图检查。必要时新增一个受限的原型枚举，保持 A2UI 组件协议与安全校验边界。
4. 固定内容对照 EdAgentOS 可提供的实际窗口截图，再用同一份内容做 Trilobite 宽/窄、明/暗图像回归；最后验证真实模型是否稳定选择该原型。已有 `feat-a2ui-composition-quality` 和 `feat-a2ui-verify` 的验收门槛继续适用，本分析不改变 `features.json`。

## 第三方开源样式候选（2026-10-05 核对）

| 候选 | 适用方式 | 本项目判断 |
|---|---|---|
| [daisyUI](https://daisyui.com/docs/themes/)（MIT） | Tailwind 组件类、主题变量与现成表格/按钮/卡片形制；EdAgentOS 的 AMNW 兼容预览已有 DaisyUI 主题覆盖代码 | **最适合隔离原型对照**。当前 Trilobite `ui` 用 Tailwind 3.4；daisyUI 4 的官方安装方式与其一致，当前 daisyUI 5 文档转为 Tailwind 4 的 CSS 插件方式。只在 A2UI 预览里试一个主题和一个决策页，核对全局类名及 `data-theme` 作用域后再决定是否吸收。不要把 35 套主题直接暴露给模型 |
| [shadcn/ui](https://ui.shadcn.com/docs/theming) 与 [Typeset](https://ui.shadcn.com/docs/typeset)（MIT） | React 组件源码、语义 CSS 变量、表单/数据展示形制；Typeset 为阅读型内容提供一份可本地维护的排版 CSS | **最适合作为生产实现参考**。选择性吸收 DataTable/选择项/状态/排版的细节到现有 A2UI React 组件，避免全局初始化改写应用样式；当前官方示例的 Tailwind 配置须按项目 3.4 版本评估 |
| [Open Props](https://open-props.style/)（MIT） | 间距、阴影、排版、动效等 CSS 变量 | 适合作为 token 尺度参考；它不提供整页组件模板，单独引入对这张图的构图问题帮助有限 |

推荐先完成同内容的 **现状 / daisyUI 隔离试点 / 自有受控模板** 三方截图对照；根据用户观感与布局稳定性选择最终方案。外部样式进入生产时继续由宿主编译和控制，A2UI JSON 只传语义数据与有限枚举。

## 证据入口

- Trilobite：`ui/src/components/a2ui/A2uiSurface.tsx`、`components/data.tsx`、`components/choice.tsx`、`themes/recipes.ts`、`themes/recipes.css`、`sidecar/tlb_agent/a2ui/tools.py`、`ui/src/components/AgentPanel.tsx`。
- EdAgentOS：`apps/common/amnw_guide.py`、`apps/common/graph.py`、`apps/common/design_briefs.py`、`desktop/src/amnw/designPacks.ts`、`desktop/src/ui/EdDataTable.vue`、`EdCard.vue`、`EdButton.vue`、`tokens.css`。
- EdAgentOS 的 `docs/design/EdAgentOS-M3生成式UI设计优化方案v0.1.md` 是规划稿，明确指出其自身在构图、角色和视觉评测方面仍有缺口；上述比较仅使用已可在代码中确认的实现。
