# Impeccable 对 A2UI 视觉质量的适配评估

日期：2026-10-02。阶段：DESIGN。状态：Proposed。本轮仅评估，没有安装或运行第三方工具，也没有改变 A2UI 代码、Sprint 或 `features.json`。

后续状态：用户授权安装后，已在 Codex 个人技能目录安装并完成一次 A2UI 新闻预览检测。实际结果见 [`2026-10-02-a2ui-impeccable-trial.md`](../testing/2026-10-02-a2ui-impeccable-trial.md)；上句仅描述最初评估时的状态。

## 结论

[Impeccable](https://impeccable.style/) 对当前 A2UI 的**开发期设计审查**有直接帮助，比先前评估的 Compose 优先的 `material-3-skill` 更贴合本仓 React/CSS。项目自述提供一项设计技能、24 个命令、浏览器中比较变体，以及 61 条确定性前端检测规则：[仓库 README](https://github.com/pbakaus/impeccable)。它的 [`critique`](https://impeccable.style/docs/critique/) 用于分析视觉层级、清晰度与设计品格；[`audit`](https://impeccable.style/docs/audit/) 检查可访问性、性能、主题、响应式与实现完整性；[`detect`](https://impeccable.style/docs/detector/) 可扫描源码或本地渲染页面。官方文档也明确：规则和分数只是证据，不能代替对实际页面的设计判断。

它是面向**开发代理和代码界面**的工具。安装到 Codex 不会让 Trilobite 运行时 Agent 直接获得新的 A2UI 组件、构图能力或视觉反馈。将整项技能写入运行时提示词仍无法改变 `A2uiSurfaceCard`、`NewsItem` 和 `recipes.css` 的固定形制，且会扩大上下文成本。若采用，应先用于离线构图与样式迭代，改动经本仓测试和真实窗口验收后进入受控 catalog。

## 与当前新闻截图的对应关系

Impeccable 的[反模式目录](https://impeccable.style/slop/)与截图有几处直接对应：外层面板内连续有色卡片容易形成“嵌套卡片”；头条与次条权重接近、两张次卡同形制对应“扁平层级/相同卡片网格”；原始 ISO 时间在窄卡换行对应“文本溢出/信息密度”；大面积粉底与文字搭配需要审查对比度和强调色用途。检测器不一定自动识别这张真实截图中的每一个问题，特别是内容优先级和图片是否切题，仍需 `critique` 和人工比较。

项目当前 `sidecar/skills/agent-generated-ui/SKILL.md` 已要求一条头条、分类 `List`、真实配图与最多 8 条报道；问题已超出再加通用提示词能解决的范围。已有 `skills/design/DESIGN.md` 描述的是 Claude 的品牌视觉参考，并非 Trilobite 当前 A2UI 的产品规范；不能直接作为 Impeccable 的本仓设计真相源，也不能让自动 `document` 把当前待优化的粉色卡片固化为目标系统。

## 建议接入方式

1. **沿用固定样本试点**：以相同新闻 JSON、文字和图片生成当前版/候选版，在宽窄、明暗四种条件下对照。先明确“阅读新闻摘要”任务和期望层级，再用 `critique` 提炼 3–5 个可操作问题；按问题分别用 `layout`、`typeset`、`quieter`/`colorize`、`distill` 的规则指导本仓组件和 CSS 修改。
2. **分离设计和确定性检查**：视觉点评负责头条权重、栏目节奏、图片构图与品牌性；`detect` 负责已知反模式、溢出、对比度、字体/色值漂移。检测目标应含实际渲染的静态 A2UI 预览页面，而不只扫描 TypeScript/CSS：模型输出的组件组合才是用户看到的结果。真实新闻来源、图片与链接仍按现有 A2UI 验收单独核对。
3. **记录目标系统，再增加门禁**：若试点有效，整理与当前 `--ink-*` 色角色、主题配方和组件 catalog 一致的产品视觉规范；只把稳定的检测规则接到 UI 构建/回归。`PRODUCT.md`/`DESIGN.md` 的职责见其[上下文文件说明](https://impeccable.style/docs/context/)；自动生成后的文档需人工审核，避免与 `AGENTS.md`、既有 token 和实际产品目标冲突。默认不启用自动改写或全仓 Hook。

## 与既有方向的关系

- `material-3-skill`：提供 M3 原则和组件参考。
- Stitch：参考“设计语境 → 变体 → 预览 → 反馈”的工作方式。
- Impeccable：补开发阶段的设计批评、局部修正方法和可重复检测。

三者都不替代当前 A2UI 的结构化组件约束。下一步的最小改造仍是新闻 feed 的受控构图、字体与元信息层级、图片比例、强调色预算，并以固定样本和真实窗口验收。Impeccable 的检测零告警不等于 `feat-a2ui-composition-quality` 或 V5 已通过。
