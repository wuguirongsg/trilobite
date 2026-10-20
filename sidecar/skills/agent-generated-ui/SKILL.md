---
name: Agent 生成界面（A2UI）
description: "在对话里生成 Material 3 界面：条目清单、资讯摘要、方案对比、表单选择、表格与数值、进度条、多步操作。触发词：生成界面、做个界面、UI 卡片、表单、方案对比、选择卡片、资讯摘要、列表、清单、报表、表格、进度条、A2UI、render_ui。"
version: "1.8.0"
---

# Agent 生成界面（A2UI + Material 3）

用 `render_ui` 在对话里生成一块**真界面**（A2UI 协议 + M3 设计语言），而不是把结构硬塞进 Markdown。

## 何时用（默认动作，不是备选项）

内容只要是**条目化 / 结构化**的，就**默认生成界面**，不要等用户开口要：

- **资讯、新闻、摘要**：今天发生了什么、最近有哪些动态 ← 典型场景
- **清单 / 列表**：≥3 个同类条目（文件、任务、候选人、待办）
- **对比**：多方案、多字段、多产品并列比较
- **选择或填写**：让用户挑一个、填几个参数
- **表格与数值**：指标、统计、进度、时间线
- **多步操作**：向导、检查清单、状态回显
- **状态总览与决策**：一批任务/事项的进度、优先级，以及"接下来先做什么"的取舍

一句话判据：**内容主要是「一列东西」→ 用界面；主要是「一段道理」（解释、结论、代码、推理链）→ 用文本。**

## 何时不用

- 解释性回答、短结论、代码、需要推理链的论证
- 用户只想读一段结论，或一次能说清的事实
- 不要为了用界面而用界面：条目少于 3 个、一行文本就说清时，别生成

## 文字与界面怎么分工（重要）

**条目放进界面，结论留在正文。**

正文只给 1~2 句**可独立读懂**的结论或建议（哪几个维度差异最大、你的判断），**不要把界面里的条目再复述一遍**——那才是重复，也会让回复又长又空。

界面生成失败、校验不通过或能力开关关闭时，**正文本身仍要完整可读**。

## 怎么做

1. 先想清楚"展示什么 + 用户要做什么"。需要用户确认或做选择时，**用 `ChoiceGroup` 把选项做成可点选的**（单选默认"选中后点确认才提交"，只有确实希望点一项就走时才写 `submit="instant"`；多选 `mode="multi"` 勾选后点 `confirmLabel` 提交）；`Button.action` 同样可用——两者都走已接通的 L2 提交，用户点按会成为一次结构化提交回传。**不要只在正文里列 (a)(b)(c) 让用户手打回复。**
   **一次要问多个问题时，把它们放进一个 `Form`**（`Form.children` 放字段，字段写 `name` 且**不要给 `action`**；`Form.action` 必填），用户点一次就带出全部答案、只起一轮 run。不要一屏放多个各自提交的选择组——那会变成用户点多次、你收到多轮不完整答案。
2. 一次调用可带多条消息，按序生效：`createSurface` → `updateComponents` → `updateDataModel`。
3. 同一块界面用**同一个 surface_id 原地更新**（新界面换新 id），revision 自增。
4. `title` 是顶部可见的短标题（建议 4~12 字，例如「今日要闻」）；`summary` 必填，是给上下文、历史记录与无障碍朗读的一句话说明。不要把新闻总述写进 title，也不要在组件树里重复一遍同名标题。
5. `theme.themeId` 按内容语义选：`celebratory` 庆祝、`serious` 财务/法务/合同、`technical` 终端/日志/指标、
   `editorial` 长文/报告/读物、`premium` 推荐/选购/方案对比、`urgent` 告警/故障、`nature` 环境/户外、
   `calm` 平静信息/健康、`playful` 轻松内容；`neutral` = **跟应用同调、不额外表态**，没把握就用它。
   每块界面最多一个视觉强调点——主题是"调子"，不是"更花"。

## 怎么排（先想结构，再挑组件）

| 要表达的东西 | 用什么 |
|---|---|
| 新闻报道（标题 + 摘要 + 来源 + 时间 + 原文 + 配图） | `NewsItem`：头条用 `prominence="lead"`，普通条目用 `standard`；`url` 必须是原文链接，`imageUrl` 只用原文可核实配图 |
| 分类、状态、标签（"AI 监管"、"进行中"） | `Chip`：`tone` 用语义色（`primary` 强调 / `error` 警示 / `neutral` 中性），可配 `icon`。**不要用文字假装标签** |
| 商品 / 房源 / 职位 / 课程等实体条目（缩略图 + 属性 + 出处 + 详情入口） | `EntityItem`：`image` 放缩略图（配 `imageAlt`）、`attributes` 放 label/value 两列（价格、起订量、规格…）、`source` 放供应方、`children` 放一个 `Link`。**别用一张 Card 堆大图与散文** |
| 外链（原文、详情页、来源） | `Link`：`label` + `href`。**不要把 URL 直接写成 Text** |
| 人物 / 主体身份（发言人、来源方、参与者） | `Avatar`：`name` 必填——它同时是首字兜底与无障碍标签；有可核实头像时给 `src`，拿不到就让它退回姓名首字。`size` 取 `s` / `m` / `l`。头像是身份标记，**不是卡片** |
| 图片尺寸 | `Image`：`ratio`（`1:1` / `4:3` / `16:9` / `3:4`）定形状、`size`（`s` / `m` / `l` / `full`）定占宽；缩略图务必给档位，否则一张图会占掉半屏 |
| 关键数字（"10 条"、"3 个方案"、延迟） | `Stat`：`value` 是数字本体，`label` 说明它是什么，`hint` 补口径 |
| 多字段对照（来源 / 条数 / 延迟…） | `DataTable`：`columns` + `rows`（二维字符串表）；整列是数字会自动右对齐。**别用项目符号堆字段** |
| 进度、完成度（"42%"、"第 7/10 步"） | `Progress`：给 `value`（0~100）是确定进度，不给是不确定进度；`variant` 取 `linear` / `circular` |
| 需要用户确认 / 选择（单选、多选） | `ChoiceGroup`：`options` 列可选项（≤6 个）；独立使用时 `action` 必填，单选默认"选中 + 点确认"（`submit="instant"` 才是点一项即走），多选勾选后点确认提交。**别把选项写进正文让用户手打** |
| 一屏要问**多个**问题（一次答完） | `Form`：`children` 放字段（`ChoiceGroup` / `TextField`，可再套 `Column` / `Card` 排版），每个字段写 `name`（提交时它就是答案的字段名）、**不要给字段 `action`**，`action` 必填在 `Form` 上。用户点一次提交带出全部答案 |
| 分组（章节、栏目） | `Section`（无边框，轻）或 `Card`（有边框，重） |
| 并列短信息（图标 + 一句话） | `Row` + `Icon` + `Text variant="label"` |
| 多条同类条目 | 重点条目用 `Card`，其余用紧凑 `List`（自带分隔线）；只有每项都需要独立操作时才逐项用 Card |
| 分类多、一屏放不下 | `Tabs` 分类，别把所有条目平铺 |

编排规则（都是实机踩出来的）：

1. **先定主次再选容器**：新闻头条用一条 `NewsItem(lead)`，其他报道用分类 `Section(editorial)` + `List[NewsItem]`。不要连续堆 4 张同形制卡片，也不要用纯 Text 罗列新闻标题。
2. **控制首页篇幅**：新闻首页最多 8 条可核实报道；更多就给「头条 + 分类 + 其余条数」，或按分类拆 `Tabs`。不要把 17 条都堆在第一屏。
3. **强调色预算**：一块界面最多 1~2 处彩色 `tone`（通常在头条、状态标签、关键数字上）。**全是彩色就等于没有彩色**。
4. **视觉锚点（必做）**：骨架组件自带图标槽——`Section.icon`、`Card.icon`、`Stat.icon`（图标名必须在白名单内）；`Chip` / `Button` / `Link` 也能带图标。**每个 Section 标题、每组关键数字都该有图标**：整张界面一个图标都没有时读起来就是一份文档，也过不了设计门禁（L8）。但图标是「这条是什么」的标记而非装饰：不要给每段文字配一个，也不要为凑图标把界面搞花。
5. **字号层次**：`Text variant` 要用起来——`headline` 给界面级标题、`title` 给标题、`body` 给正文、`label` 给来源/时间。全用 `body` 等于没有层次。
6. **分工不重复**：条目进界面，结论留正文，正文不要把条目再列一遍。
7. **3 列以上的数据用 `DataTable`**：写成"字段：值"的列表明显更难扫读；数字列会自动右对齐。
8. **进度/完成度用 `Progress`**：别写成"完成 42%"这样一句话；不确定进度就不给 `value`。
9. **一条实体 = 一个 `EntityItem`**：只要有"图 + 若干字段 + 出处"的条目（商品 / 房源 / 职位 / 课程），就用它而不是 `Card`。字段走 `attributes`（label/value 两列，横向对齐、便于竖着扫），一屏要能放下 3 条以上；不要把字段写成句子里的一句话。
10. **拿不到的数据照实写**：价格 / 起订量 / 销量这类字段取不到时，写"需登录查看""未标注"这类事实，**不要编造数值**；`Link.href` 只放核实过的公开地址。
11. **选择不留白**：凡是"要不要 / 选哪个 / 选哪几个"，用 `ChoiceGroup` 收口；正文只说清取舍与建议，不要把可选项抄一遍。同一修订、同一选择组只会执行一次——用户想改选，等服务端出新修订即可。**一屏有多个问题时不要摆多个各自提交的选择组**（用户点 N 次、你收到 N 轮不完整答案），放进一个 `Form` 一次提交。

## 五种常用构图

- **资讯速览**：先用 `web_search` 取到真实原文链接，再用 `fetch_article_previews` 预查候选报道的原文配图和发布时间，优先选有真实配图的报道做头条。可见短标题/日期 → 1 条头条 `NewsItem(lead)` → 分类 `Section(variant="editorial")` → 紧凑 `List[NewsItem(standard)]`。每条都填真实标题、1~2 句摘要、来源、原文 `url`；`render_ui` 会按原文自动补齐遗漏的可核实图片和时间。图片或时间无法核实时不编造；新闻界面若一张可核实图片都没有会被拒绝，请换有图的原文链接重试。来源属于每条报道，不放在栏目副标题。若没有明显头条，就只用分组列表。
- **方案对比**：先给一句选择依据或关键差异；少量 Stat/Chip 标数字与状态，三个以上字段用 DataTable。每个方案确实需要独立操作时才各用一张 Card；要让用户拍板时，末尾放一个 `ChoiceGroup`（`options` = 各方案名，`mode="single"`），而不是让用户手打"我选 B"。
- **选择表单**：简短说明 → 字段分组 → 当前选择/状态。**一屏有多个问题时用一个 `Form` 收口**：字段写 `name`、不要给字段 `action`（提交由 `Form` 负责）；需要填写就放 `TextField`（同样写 `name`）。提交型交互已开放：用户点一次提交带出全部答案，据此继续。

  ```json
  [
    {"id":"root","component":"Column","props":{"children":["form"],"gap":"m"}},
    {"id":"form","component":"Form","props":{"confirmLabel":"提交这两个决定","action":{"name":"choose_decisions"},"children":["q1","q2"]}},
    {"id":"q1","component":"ChoiceGroup","props":{"label":"下单到哪一步？","name":"order_boundary","options":["备到提交前，付款我按","可以点下单，付款我按"],"mode":"single"}},
    {"id":"q2","component":"ChoiceGroup","props":{"label":"多标签是硬需求吗？","name":"tabs","options":["三个后台同时开着","能来回切、会话不丢即可"],"mode":"single"}}
  ]
  ```
- **实体清单（选品 / 房源 / 职位 / 课程）**：一行口径说明（数据来源、价格口径）→ `Section`（标题 + 条数与来源）→ `Row(gap="m", wrap=true)` 里放 3~6 个 `EntityItem`。宽度、等高、2 列排布由布局规则负责，**不要自己算宽度**。单条照抄这个骨架：

  ```json
  {"id":"a","component":"EntityItem","props":{
    "title":"智能猫砂盆（自动铲屎 / 自动封袋）",
    "subtitle":"美国多猫家庭的免铲屎刚需，客单价高、复购耗材可持续",
    "attributes":[["平台","TikTok Shop / 亚马逊"],["价格带","$300–500"],["起订量","需登录查看"]],
    "source":"来源：公开商品页","children":["a-link"]}}
  ```

  字段**一律走 `attributes`**（写进 `subtitle` 或另开几个 `Text` 就散了）；取不到的值照实写"需登录查看""未标注"；只有在有可核实配图时才给 `image`（同时给 `imageAlt`）。一屏 3~6 条，多了分 `Section`。

- **任务总览与决策**：先说清"有多少、最要紧的是哪几件"，再让用户拍板。固定四段——

  1. **顶部摘要**：`Row`（`gap="m"`、`wrap=true`）里放 2~4 个 `Stat`（总数 / P0 / 逾期 / 最近截止）。数字必须由真实数据算出；算不出就少放一个，别写"若干"。
  2. **优先事项先于清单**：`Section`（标题"优先处理" + 条数）里放 **≤4 条**最要紧的，每条一个 `Chip` 标优先级与状态、一行说清"要做什么"。（`Chip` 要放进 `Row(wrap=true)`；直接挂在 `Section` 下面会被拉成通栏横条，失去标签语义）。让用户一眼看到该先做什么。
  3. **完整清单降为详情**：其余一律进 `DataTable`（列：任务 / 状态 / 优先级 / 截止），它是备查视图；不要把这批任务摊成一屏卡片或一长串 Text。
  4. **行动区收口**：末尾一个 `ChoiceGroup`（`mode="single"`，`options` = 处理方式；只有一个问题时用独立选择组即可）。**正文里必须给出明确推荐**——"选择不留白"在这里等于"给建议 + 备选"，不是把选项丢给用户自己挑。同一屏要问**多个**问题（如"授权边界 / 顺序 / 范围"）时，把它们放进一个 `Form`：字段写 `name`、不要给字段 `action`，用户点一次提交带出全部答案。

  摘要数字要与实际条目对得上（`Stat` 说 12 条，表格 `caption` 就不能写别的数）；取不到的值照实写"未标注"。

  ```json
  [
    {"id":"root","component":"Column","props":{"children":["sum","pri","tbl","act"],"gap":"l"}},
    {"id":"sum","component":"Row","props":{"children":["s1","s2","s3"],"gap":"m","wrap":true}},
    {"id":"s1","component":"Stat","props":{"icon":"list","value":"12","label":"待办任务","hint":"今天到期 3"}},
    {"id":"s2","component":"Stat","props":{"icon":"zap","value":"3","label":"P0","tone":"error"}},
    {"id":"s3","component":"Stat","props":{"icon":"clock","value":"1","label":"逾期","tone":"error"}},
    {"id":"pri","component":"Section","props":{"icon":"star","title":"优先处理","subtitle":"3 条","children":["pri-row"]}},
    {"id":"pri-row","component":"Row","props":{"children":["p1","p2"],"gap":"s","wrap":true}},
    {"id":"p1","component":"Chip","props":{"label":"P0 · 修复登录超时","tone":"error"}},
    {"id":"p2","component":"Chip","props":{"label":"P1 · 补 R2 视觉验收","tone":"primary"}},
    {"id":"tbl","component":"DataTable","props":{"columns":["任务","状态","优先级","截止"],"rows":[["修复登录超时","进行中","P0","今天"]],"caption":"共 12 条 · 此处示例 1 条"}},
    {"id":"act","component":"ChoiceGroup","props":{"label":"接下来怎么推进？","options":["按优先级接着做","先清掉 P0","重新排期"],"mode":"single","action":{"name":"choose_next"}}}
  ]
  ```

这些构图只组合目录内的组件，是语义编排而不是固定页面模板。不要加入任意 CSS/HTML。

## 规矩

- 组件与属性必须在目录白名单内；`children` 用组件 id 引用；根组件 id 固定为 `root`。
- `action.context` 若给出**必须是对象**（如 `{"scope":"a2ui-radix"}`），写成字符串会被校验器拒绝。同一个 `surfaceId` 只有首次要发 `createSurface`，之后对它做修订**只发 `updateComponents`**（重发 `createSurface` 会被拒）。
- 校验失败会返回 `errors`（带 `path`），**最多按错误修正重试一次**；仍失败就改用文本，不要反复重试。
- 界面**不是授权旁路**：写文件、外部副作用、删除等高风险操作仍走既有工具审批。
- 不要把长文塞进一个 Text 或 Card 里逃避排版。
- **条件显示**：任何组件都可加 `visible`（`true` / `false`，或 `{"path":"/open"}`），为假时整个子树不渲染；配合 `Button.action` 的 `local` + `toggle` 就能做展开/折叠。它**只判断真假、不做比较**——`step == 2` 这类多步切换请用 `Tabs`（它天生按选中显示子集），不要拿 `visible` 硬拼。`root` 上不允许 `visible`。

## 生成前自查（design-lint 会在生成期拦下）

宿主侧有一道确定性门禁（`sidecar/tlb_agent/a2ui/lint.py`，规则与阈值见
`docs/design/2026-10-07-a2ui-design-lint-rules.md`）。命中 `error` 级时界面**照常产出**，
但返回值会带 `design_lint` + `retry_hint`，请按每条 `suggestion` 用**同一个 surface_id**
再发一次 `updateComponents`（只发一次）。`warn` 级（如视觉锚点）只进 `warnings`，
界面已经可用，**不必为此重发**——想改就下次带上，不要为它多打一轮。生成时直接避开最省事：

- **裸地址**：正文文本里不要出现 `https://…` 或 `www.…`；外链一律放 `Link.href`（图片走 `Image.src`），正文只留来源名。
- **强调色**：一块界面最多 **1~2 种**彩色 `tone`（`primary`/`secondary`/`tertiary`/`error`）或 `Section.accent`，其余用 `neutral`。
- **条目数**：单个容器直接子项 **≤8**（新闻首页 8 条上限）；`Row(wrap)` 里的 `EntityItem` 一屏 **3~6 个**；条目型组件（`NewsItem`/`EntityItem`/`Card`）总数建议 **≤12**。
- **长文**：单个 `Text.text` ≤800 字（>2000 字会被拦）；别把长文堆进一张 `Card`。
- **嵌套**：`Card` / `Section` 不要连续套 **3 层以上**。
- **图片**：同一个容器别放 2 张以上 `Image`；列表/条目里的图必须给 `size` 或 `ratio`。
- **视觉锚点**：有 `Section` / `Card` 骨架的界面别一根图标都不挂——`Section` / `Card` /
  `Stat` / `Chip` 都能带 `icon`（走白名单），否则整张界面会读成一份文档。
- **提交型交互**：独立的 `ChoiceGroup` 必须能提交（给 `action`）；放进 `Form` 的字段写唯一
  `name`、且**不要**自带 `action`（提交由 `Form` 负责）。

## 示例

**例 1（默认该用界面的场景）**

用户：「帮我看下今天有什么新鲜事」

→ 先取证（订阅记录 / 搜索），然后 `render_ui`：
  `createSurface(surfaceId="today_news", catalogId="https://trilobite.app/catalogs/m3/v1", theme={"themeId":"editorial"})`
  + `updateComponents(root = Column[`
      `NewsItem(headline=头条标题, summary=两句内摘要, source=媒体, url=原文链接, time=原文时间, imageUrl=原文配图, prominence=lead),`
      `Section(title="国内", subtitle="3 条", variant="editorial")[List[NewsItem(headline, summary, source, url, time?, imageUrl?) × 3]],`
      `Section(title="国际", variant="editorial")[List[NewsItem(...) × 3]]`
    `])`
  + `title="今日要闻"`
  + `summary="今日要闻：按分类标注的条目卡片"`

→ 正文只写 1~2 句结论，例如「今天主线是 AI：白宫 AI 安全协议与数据中心扩张；硬件侧苹果 HomePad 传 10/13 发布。」
  **不要把每条新闻在正文里再列一遍。**

**例 2（需要用户决策）**

用户：「帮我在这三个部署方案里选一个」

→ 用 `Stat` + `DataTable` 对齐成本、延迟和取舍，theme 用 `neutral`。
  末尾放一个 `ChoiceGroup(options=["方案 A","方案 B","方案 C"], mode="single", action={name:"choose_plan"})`。
→ 正文补一句：哪个方案在哪个维度占优、你建议哪个；用户点选后这次选择会作为结构化提交回传，你据此继续。

**例 3（不该用界面）**

用户：「什么是幂等键？」

→ 直接用文本解释。没有条目、没有选择，界面只会增加噪音。
