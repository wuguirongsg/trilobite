# Reka UI 与 Trilobite A2UI 的兼容性核对

日期：2026-10-05。状态：**Proposed**（仅选型核对，未实施迁移）。

## 事实

- EdAgentOS `desktop/package.json` 采用 Vue 3，并依赖 `reka-ui@2.10.1`、PrimeVue。其 `EdDialog`、`EdTabs`、`EdTooltip`、`EdFormField` 包装了 Reka UI；`EdDataTable` 使用 PrimeVue。
- EdAgentOS 的这些包装组件使用自定义 `tokens.css` 控制字号、颜色、边框、间距、圆角和阴影。AMNW 预览另有 `designPacks.ts` 定义视觉配方，并在隔离页面使用 DaisyUI。Reka UI 只提供无样式、可访问的 Vue 交互基础件，不负责上述视觉语言。
- Trilobite 当前前端是 React 18，A2UI 是 React catalog 与渲染器。Reka UI 官方定位为 Vue 组件库，不能直接作为 React 组件接入。

## 建议

维持 React 架构。若 A2UI 的 Dialog、Tabs、Tooltip、Select 或选择组需要成熟的键盘操作、焦点管理和 ARIA 语义，按组件逐个评估 React 生态的 Radix Primitives；它同样无样式，因此继续由 Trilobite 的语义 tokens 和受控页面模板负责视觉设计。优先以已有 daisyUI 对照页确认「主题外观」与「页面编排」各自的贡献，再选一个真实交互组件做小范围试点。不要为使用 Reka UI 将现有 React A2UI 整体改成 Vue，或在同一聊天 surface 中嵌入 Vue island。

参考：<https://www.reka-ui.com/>、<https://www.radix-ui.com/primitives>；本地实现：`/Users/wuguirong/sourceCode/EdAgentOS/desktop/src/ui/`、`/Users/wuguirong/sourceCode/EdAgentOS/desktop/src/amnw/designPacks.ts`、`ui/src/components/a2ui/`。
