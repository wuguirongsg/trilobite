# A2UI 的 Radix Primitives、Radix Themes 与 Radix Icons 综合改造方案

日期：2026-10-05。状态：**Proposed / 仅设计**。本文件给出实施切片与验收门槛；本次不改生产渲染器、A2UI catalog 或 `features.json`。既有 [视觉质量计划](2026-10-01-a2ui-visual-quality-plan.md) 的 V0–V5 与用户已完成的 V0–V4 手测继续有效，本方案补上组件成品度、图标与主题适配，不用“换组件库”替代真实生成和 V5 验收。

## 1. 目标与现状

目标是在对话内的有限画布上，让生成界面具有稳定的层级、清晰的操作状态和一致的品牌视觉；同时保持 A2UI JSON 可校验、旧快照可回放、L2 动作不能绕过原有授权与幂等门控。

已实现的底座：

- 前后端各有一份严格对齐的 **20 种组件**目录；`Tabs`、`ChoiceGroup` 单选/多选已使用 Radix Primitives。目录包括 Text、Icon、Image、Divider、Row、Column、List、Card、Button、TextField、Tabs、Chip、Stat、Section、NewsItem、EntityItem、Link、Progress、DataTable、ChoiceGroup。
- 10 个语义主题包 × 明暗色板以 HCT 构建，输出 25 个 M3 色角色；4 种视觉配方映射主题；现有表面、排版与对比度门禁已上线。
- Radix Themes 3.3.0 目前只是**开发依赖**，已有同内容双栏试验。它改善表格分隔、Badge、按钮及焦点等组件细节，但没有改变“8 行等权表格 + 6 个等权选项”的构图。[试验记录](../testing/2026-10-05-a2ui-radix-themes-trial.md)。
- A2UI 图标白名单目前用 `lucide-react`，语义名已经写入 JSON 契约和历史快照。全应用也用 Lucide；本方案只讨论 A2UI 图标层，不做应用图标全局替换。

要解决的缺口：组件间视觉细节不一致，生成页缺任务总览/决策等受控构图，图标语言在 A2UI 内缺统一映射与语义审查；新组件是否可被模型稳定选中尚缺真实样本证据。

## 2. 三层职责与不可变边界

| 层 | 职责 | 对模型开放什么 |
|---|---|---|
| Radix Primitives | 键盘、焦点、ARIA 与弹出层等交互行为 | 不开放包名或任意组件；由宿主渲染器选实现 |
| Radix Themes | 已定型组件的外观与主题变量，先用于表格、按钮、标签和必要的表单控件 | 只开放已有的语义 `variant`、`tone`、`themeId` 闭集，不开放 Radix 的 `color`、CSS、className 或 Theme 参数 |
| `@radix-ui/react-icons` | A2UI 内一致的线性图标资产 | 继续使用现有语义图标名白名单；前端把名字映射到图标组件 |
| Trilobite A2UI 宿主 | catalog/校验、场景模板、数据真实性、主题包、动作准入与回放 | 有界语义数据和页面原型枚举；不让模型写 HTML/CSS 或任意图标名 |

官方将 [Primitives 定位为无样式、可渐进采用的行为基础件](https://www.radix-ui.com/primitives/docs/overview/introduction)，[Themes 定位为带预制 CSS 的组件库](https://www.radix-ui.com/themes/docs/overview/getting-started)；[Radix Icons 的 React 包名是 `@radix-ui/react-icons`](https://www.radix-ui.com/icons)。因此不要求把所有展示元素“Radix 化”：图片、文章、实体条目和场景排版仍由宿主维护。

保持四条现有边界：

1. 已存储 surface 的组件名、属性和图标名继续可回放；不能因为换库删除或改名。A2UI 协议版本与 catalog ID 不因内部 React 依赖变化而更新；只有 JSON 契约变化才走相应兼容审查。
2. 新展示组件也必须通过 sidecar 属性白名单、节点/深度/字节上限；不能以 React 组件存在代替可生成契约。
3. L2 按钮/选择仍走当前 action 记录、revision、幂等、授权队列。Radix 只处理 UI 交互，不赋予新权限。
4. 内容真实性优先：图标不能暗示未经证实的状态，新闻图继续来自可核实原文，不以装饰图填空。

## 3. 主题样式：一个语义来源，受控映射到 Themes

**主来源仍是 `themeId` → 现有 M3 语义色板与视觉配方。** 不另建一组与它竞争的“Radix 主题包”。Radix Themes 的 `appearance`、`scaling`、`radius`、`accentColor`/`grayColor` 由宿主根据已校验的主题与显示模式给定；初始只做 `neutral`、`technical` 两个代表包，再扩到其余包。既有 `editorial` 新闻阅读版式先保留，避免把整页变成通用 Radix 卡片。

适配层 `a2uiRadixTheme` 应完成：

- **颜色**：先选现有 10 包中 `neutral`/`technical` 的浅暗 4 组，对照 M3 的主色、正文、次要文字、表面、描边与错误色，生成并审查 Themes 所需的完整 accent/gray 阶梯与功能色；不能把 `--ink-primary` 只赋给 `--accent-9` 就宣称整套主题一致。Radix 的 12 阶色板、透明阶梯和相关变量见[官方颜色说明](https://www.radix-ui.com/themes/docs/theme/color)。无法稳定映射的包暂由当前 A2UI 样式实现，不能静默降为另一种颜色。
- **排版与密度**：对话内正文保持可读的 14px 及合理行高，中文优先系统字体，标题/正文/元信息分级；`scaling=95%` 只作为已测候选，不作为直接缩小所有文本的手段。表格和操作控件使用局部 `size`，允许内容型页面比操作型页面宽松。[Themes 字体变量](https://www.radix-ui.com/themes/docs/theme/typography)由作用域内设置。
- **形状与状态**：外层画布保留现有层级；填色、描边、焦点、禁用、加载、已提交按同一视觉表定义。主操作用实色，次操作用 soft/outline，危险状态用语义错误色；一个 surface 的强强调区域原则上不超过一处。
- **作用域**：Themes 的 `<Theme>` 只包 A2UI surface，不包整个桌面应用。`styles.css` 顶部含 `:root` 颜色变量，CSS 动态导入也不能保证只影响该节点；实际生产接入前须审查拆分 CSS、导入顺序、Tailwind 3 preflight 与弹出层 Portal。官方也提示 [Tailwind 与 Themes 的样式次序/覆盖风险](https://www.radix-ui.com/themes/docs/overview/styling)。若无法证明应用外壳与旧 surface 不受影响，就保留 Radix Primitives，提取可用的组件细节到 A2UI 自有 CSS，Themes 不进入生产入口。

主题采用的验收门槛：10 包 × 明暗及“统一应用主题”可读，正文字色/背景至少 4.5:1、信息性边界/焦点至少 3:1；浅暗、窄宽下不出现按钮背景丢失、深色浮层亮底、表格横向溢出或应用其他区域颜色变化。现有构建期色板门禁继续执行，新加的 Themes 适配变量也要进入门禁。

## 4. 组件改造清单

### 4.1 先改已有组件：不变更 A2UI JSON

| 组件/形态 | 实施方向 | 关键验收 |
|---|---|---|
| Tabs、ChoiceGroup | 保留现有 Radix Tabs、Toggle Group、Checkbox 行为；统一 Themes 风格的大小、描边、焦点与已提交态。单选方向键只移动焦点，Space/Enter 才提交的语义必须保留。 | L1 不联网；L2 一次提交、旧 revision 禁用、键盘操作可解释 |
| DataTable | 在当前原生语义表格与 Themes Table 做固定样本对照；优先保留原生 `<table>` 的 caption、scope、数字对齐、窄屏滚动，再吸收行分隔、表头、优先级状态的形制。若使用 Themes Table，必须逐一兑现这些行为。 | 6 列/30 行上限仍生效；长中文、数字列、键盘阅读与窄屏可读 |
| Button、TextField、Card | 逐个试点 Themes Button/TextField/Card，保留旧 A2UI props 的语义映射；禁止因为 `Card` 易用就把每条新闻/实体包成独立色块。 | 当前 JSON 和旧快照不变；loading、focus、disabled、error、submit 状态完整 |
| Chip、Stat、Progress、Section | Chip 可以在实现层对照 Themes Badge，但 JSON 仍叫 `Chip`，不增加同义 `Badge`；Stat/Section 保留宿主编排，Progress 核对明暗与不确定态。 | 模型不会在 Chip/Badge 间二选一；数值、来源和状态层级清楚 |
| NewsItem、EntityItem、Image、Link | 保留经过真实新闻/选品样本校正的专属构图、图片比例、来源和安全链接；只吸收字级、间距和焦点规则。 | 新闻字段与原图真实性、实体属性和外链可用，旧快照无回归 |
| Text、Row、Column、List、Divider、Icon | 维持轻量渲染，收敛到统一排版、间距及图标 adapter。 | 复杂度和包体不因“库统一”无故增加 |

### 4.2 再补信息形态：有样本证据才加 catalog

首批候选最多三个，不一次开放完整 Radix 组件清单：

| 候选 | 明确用途与边界 | 契约草案 / 行为 |
|---|---|---|
| `Callout` | 对事实状态、注意事项或结果作短提示；不取代新闻头条，也不凭颜色推断危险等级 | `title?`、`body`、`tone` 闭集、可选白名单图标；纯 L0，正文长度封顶 |
| `KeyValueList` | 多个“字段名 → 值”的扫读区；不同于多列比较表，也不重复 EntityItem 自带属性 | 有界二维字符串 `items`（建议至多 8 行、两列）；缺值有显式展示，窄容器一列 |
| `Disclosure` | 把表格详情、说明与长文本折叠为 L1；用于首屏优先呈现摘要与行动 | 标题 + 一个受控 childlist，默认状态闭集；用 Radix Collapsible，切换不触发 run |

另外新增**宿主预置的任务总览 + 决策页面原型**，它先复用 `Stat`、`Chip`、`Section`、`DataTable`、`ChoiceGroup`：顶部由真实数据算出任务数/P0 数，优先事项先于完整表格出现，行动区明确推荐项和其他选项。只有固定样本证明确实无法用现有组件表达，才评估新增 `ActionGroup` 等协议组件。`Avatar`、Select、Dialog、Toast、Chart 暂不进入模型目录；Avatar 仍在既有 expressive-tokens 待办内，先用真实人物/主体场景证明需要。

每个真正新增的 JSON 组件都要同步 `sidecar/tlb_agent/a2ui/catalog.py`、`ui/src/components/a2ui/catalog.tsx`、对应渲染器、契约测试、生成技能和旧快照回归；给出何时选它、不选它的短骨架与反例。新组件不能只在独立预览可看。

### 4.2.1 R4 收口修订（2026-10-06）

R4 收口的结论：**本阶段不登记 `Callout` / `KeyValueList` / `Disclosure`**。这里要记清这个结论的**强度**，避免被读成「已证明不需要」：

- **门槛的性质**：本节的门槛是**举证责任分配**——「有样本证据才加 catalog」。它规定「谁来举证」，不是「已证明无用」。
- **本轮证据是结构性无信号**：`render_ui` 只能从目录里选组件；目录里**没有**的组件既不会被选中，也不会被报告成缺口。所以「九次真实生成没出现缺组件」**在逻辑上不可能**否定任何候选组件。它只支持一件事：**三类已模板化的场景（任务总览 / 资讯 / 实体）不需要新组件**。
- **未覆盖的部分**：`Callout`（事实状态与注意事项的短提示）与 `Disclosure`（折叠长文、表格详情）的本职场景，本轮**一次都没出现**，正反证据皆无；`KeyValueList` 的「字段名→值扫读区」被 `EntityItem.attributes` 正面覆盖——而那正是它声明「不去重复」的对象。
- **更便宜的替代解法**：三次生成里复现的「优先区只能用很短的 `Chip`」是**用法 / 设计选择**问题（优先区本就该是「先于完整表格出现的简短信号」）。若要增强表达力，先给 `Chip` 加可选 `sublabel`，不是引入新组件。
- **再评估触发条件**：① 生产盲测中同一构图点反复被迫退化；② 出现本职恰为候选组件 niche 的场景，且现有组件表达明显别扭；③ 出现高频 hack（例如用 `Text` 硬拼字段表）。
- **待议项（未并入本次收口）**：用户提出过「按能力集合而不是观察到的缺口来定目录，Radix 有的信息形态组件全量补」。这条与本节门槛**不同，但不冲突**——它要改的是**门槛本身**。在门槛被正式修订前，本节「举证责任在新增方」仍是本阶段执行口径；若修订，须同时给出「布局原语」（`Box`/`Flex`/`Grid` 等）与「有状态交互件」（`Select`/`Dialog` 等）的排除清单，避免把选择歧义与「看起来能点、其实没接线」的假交互一并放进目录。

## 5. Radix Icons 接入方案

安装 `@radix-ui/react-icons` 为**正式 UI 依赖**，仅在 `ui/src/components/a2ui` 设一个图标适配注册表。第一版保留现有 `check`、`search`、`external-link` 等语义键；对每个键人工核对 Radix 图标的含义、实际导出名与视觉形状后映射。Radix Icons 是统一的 15×15 图形，A2UI 的 `s/m/l` 继续由宿主控制尺寸、笔画对齐与颜色。[官方图标包](https://www.radix-ui.com/icons)。

过渡策略：有语义等价 Radix 图标的键迁入；无等价者保留 Lucide **局部回退**，不强行用错误图形替代，也不让模型看到两套库名。待覆盖率和旧快照回归确认后再决定是否删除 A2UI 的 Lucide 导入；应用其他区域继续使用原有图标。新增语义键必须同步 sidecar `ICON_NAMES`、前端映射与契约测试。

图标只提供视觉辅助：有可见文字的 Button/Link，其 SVG `aria-hidden`；单独可操作图标需要可见 tooltip 与 `aria-label`，不能只写 `title`；独立传达信息的 Icon 才增加受控可读标签。未知旧图标显示可解释的占位并记录降级，不能白屏。[Themes Icon Button 文档](https://www.radix-ui.com/themes/docs/components/icon-button)也要求为无文字图标按钮提供可访问名称。

## 6. 实施切片与回退

| 顺序 | 交付物 | 依赖与退出门槛 |
|---|---|---|
| R0 固定基线 | 同一 JSON 的新闻、任务决策、实体目录、对比/表单四类样本；现状与候选宽/窄、浅/暗截图，记录 CSS/JS 增量与字体回退 | 复用当前双栏试验；把截图对应的 JSON、窗口宽度和应用版本一并留档 |
| R1 主题适配 | `Theme` 只在 A2UI 范围试点，`neutral`/`technical` 的明暗变量桥接，Tailwind/CSS/Portal 审查 | 应用壳和旧 surface 无变化，对比度、首屏体积、键盘焦点过门；失败即保持试验隔离 → **2026-10-06 结论：失败，走 fallback（见下）** |
| R2 图标 adapter | 安装图标包、逐键映射及 Lucide 局部回退；按钮/链接/独立图标语义测试 | 现有 `ICON_NAMES` 和旧快照全可渲染，不添加任意图标字符串 |
| R3 现有组件切片 | DataTable → Chip/Stat/Progress → Button/TextField/Card → Tabs/ChoiceGroup 的视觉一致性；每个切片独立开关及回退 | 每片前端单测、A2UI 契约、视觉对照通过；L2 提交载荷与时序不变 |
| R4 信息形态与构图 | 固定任务总览/决策模板；按样本缺口依次评估 Callout、KeyValueList、Disclosure，逐个进入 catalog | 资讯/实体/任务各多次真实生成能正确选组件，不能只在手写 JSON 中好看；模型误选时先改选择规则 |
| R5 总验收 | 四套应用主题 × 十包浅暗抽样矩阵、键盘/读屏、窗口宽窄、真实生成、L2、回放/重启、构建与体积对比 | 满足既有 V5 和相关 `features.json` 验收项后才更新 `passes` |

生产接入采用 A2UI 局部 feature flag。一个切片失败可以退回当前自有样式/图标实现；旧 JSON 与持久化快照不迁移。组件依赖继续按需使用现有三个 `@radix-ui/react-*` 包，暂不为统一名称整体切到聚合 `radix-ui`；升级时统一版本并重测共享依赖与产物。Themes 从 devDependency 移至 runtime dependency 只发生在 R1 通过后。

### 6.1 R1 试点结论（2026-10-06）：不通过，走 fallback

按 §3 的门槛做了一次真实试点（`<Theme>` + 16 个 `--ink-*` 角色全量桥接，只接 neutral/technical），
结论：**不通过，走 fallback**。三条判定依据：

1. **对比度不过**（结构性）：主按钮文字 8.59 → 3.26、激活页签 8.59 → 3.18、表头线 4.48 → 1.86。
   根因是 `--ink-primary` 一个角色同时当填充与文字用，而 Themes 的色阶把两者分成 step 9 / 11——
   A/B 实测两档都无法同时满足浅暗两侧；要过就得先重构 A2UI 自己的令牌层（14 处调用 + 10 包 × 明暗门禁）。
2. **成本不划算**：CSS +713,019 B（A2UI 全部自有 CSS 才 86,647 B），换来的指标改善为 0。
3. **需要与库的默认行为对抗**：3.3.0 的公开 `Theme` 强制 `isRoot: true`，会给包裹层加
   `min-height: 100vh`（每块界面预留一整屏空白）并让 `:has()` 规则改掉 `<html>` 的 `color-scheme`；
   该属性不可关闭，只能 CSS 抵消。

澄清一条第一版曾误判的结论：**隔离本身可以做到**——抵消根副作用后，8 个视图的外壳指纹全部零差异；
`:root` 上多出的 892/932 个变量是惰性污染（与 89 个自有变量零重名）。Portal **通过**
（Themes 自带 portal 容器重新套 `.radix-themes`，弹层不丢主题）。

因此按 §3 的 fallback 执行：**保留 Radix Primitives 与 A2UI 自有令牌/配方，Themes 留在 devDependency**；
试点代码保留但默认关闭，再评估条件写在 `docs/testing/2026-10-06-a2ui-r1-radix-themes-pilot.md` §3。

## 7. 验收与“设计感”判据

- **正确性**：前后端 catalog/图标白名单一致；新旧快照回放；合法 JSON 无丢字段，非法样式/组件被拒；L2 的 action payload、幂等、revision、授权没有变化。
- **可用性**：键盘完成页签、选择、折叠与主要操作；焦点可见；无文字图标有名称；加载、空、长文、缺图、错误、禁用及已提交态均有明确反馈。
- **视觉**：同一任务样本首屏能看到主要状态和下一步，而不先被整张表格淹没；新闻头条/栏目/次条与原文入口有稳定层级；实体目录图、属性、链接不互抢空间。窄宽、明暗、10 主题下保持一致的信息先后顺序，不靠给所有块加底色制造“设计感”。
- **真实性**：真实模型重复生成的页面符合上述结构，新闻图与来源/时间/链接可核实；对不确定数据明确写未知，避免纯视觉美化掩盖错误。
- **体积与隔离**：在 R0 留产物基线后比较 A2UI 相关 JS/CSS 增量、初次打开耗时与 app shell 样式；无门槛数据前不凭 `npm install` 认定性能可接受。

本方案映射既有 `feat-a2ui-expression-pack`、`feat-a2ui-expressive-tokens`、`feat-a2ui-composition-quality`、`feat-a2ui-design-lint`、`feat-a2ui-action-l2` 和 `feat-a2ui-verify`。若进入正式排期，再按 R0–R5 在 `features.json` 登记必要新增项；本设计文件不改变这些功能的完成状态。

## 8. 预计改动位置

- 主题与渲染：`ui/src/components/a2ui/A2uiSurface.tsx`、`themes/packs.ts`、`themes/recipes.css`、`tokens.ts`，新增局部 Themes adapter 与 CSS 边界检查。
- 组件与图标：`ui/src/components/a2ui/components/*`、`catalog.tsx`，新增 A2UI 图标 adapter；`ui/package.json` 在 R1/R2 分别调整 Themes/Icons 依赖。
- 契约与生成：`sidecar/tlb_agent/a2ui/catalog.py`、`validator.py`、`sidecar/skills/agent-generated-ui/SKILL.md`；只在 R4 或新图标语义键进入 JSON 时改契约。
- 预览与验收：`ui/dev/a2ui-radix-themes-trial.tsx`、`ui/dev/a2ui-radix-fixture.ts` 及现有 A2UI/sidecar 契约测试；另留真实应用截图和生成 JSON。
