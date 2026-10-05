# A2UI 的 Radix 三层集成边界

日期：2026-10-05。状态：**Proposed**；尚未实施或排入新的功能项。详细实施与验收见 `docs/design/2026-10-05-a2ui-radix-integrated-renovation-plan.md`。

## 背景

现有 Radix Primitives 切片解决了 Tabs/ChoiceGroup 的交互语义，Radix Themes 隔离试验让表格、徽标和按钮状态更统一，但没有解决任务总览/决策页的页面构图。A2UI 同时已有 10 套 HCT 主题色板、20 种组件的前后端契约及 Lucide 图标白名单；直接全量换库会令主题权威、旧快照和全局 CSS 边界不清。

## 提议

1. Radix Primitives 管交互行为，Radix Themes 在 A2UI 作用域内按组件切片试用成品样式，`@radix-ui/react-icons` 管 A2UI 图形资产。现有 M3 语义主题包与 A2UI JSON 契约继续由 Trilobite 拥有。
2. 图标仍由旧语义名白名单驱动，前端映射到 Radix 图标；缺等价图形时保留 Lucide 局部回退。Themes 先以 neutral/technical 浅暗试点，完成色板适配和 CSS 外溢检查后才可进入正式渲染器。
3. 先迁移现有组件外观，再用真实样本验证 Callout、KeyValueList、Disclosure 等信息形态；任务总览/决策采用宿主受控模板。每个新增 JSON 组件必须同步校验器、前端注册、生成指导及回放测试。

## 后果与门槛

- 可以局部获得 Radix 的焦点、状态和样式一致性，同时保留新闻、实体等已有专属构图。
- Themes CSS 含 `:root` 变量且官方提示 Tailwind 样式顺序问题；即使包了 `<Theme>` 也不能假设 CSS 已隔离。若无法证明 app shell 不受影响，正式版仍使用 Primitives + 自有样式。
- 本提案不改变 `features.json`。待按 R0–R5 完成可审阅的基线后，再进入正式 PLAN/BUILD；V5、真实模型生成和 L2 继续按原验收。
