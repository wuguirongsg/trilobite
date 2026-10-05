# A2UI 交互基础件采用 Radix Primitives

日期：2026-10-05。状态：**Accepted / partial implementation**。

用户反馈 daisyUI 的现成外观在 Trilobite 中过于松散，决定改用 Radix UI 构建当前 A2UI 的交互组件。Trilobite 使用 React 18，选择 React 版 Radix Primitives，而非 Vue 版 Reka UI。

本次先迁移 Tabs、ChoiceGroup 单选与多选，保留现有 A2UI schema、catalog、L1/L2 提交通路与主题包。Radio Group 的方向键会改变值，单选动作又是即时 L2 提交，直接组合会误触发提交；因此使用 Toggle Group 的单选模式，方向键只移动焦点，Space / Enter 激活选项。多选使用 Checkbox。

Radix 不负责视觉。组件密度、文字颜色、背景和状态样式继续在 `themes/recipes.css` 与主题令牌中维护。DataTable、Text、Section 等展示组件无须为了“全量 Radix 化”替换。daisyUI 试验已归档并移除依赖；场景级构图质量与 V5 真实生成验收仍是独立待办。
