# A2UI 确定性设计门禁（design-lint）：规则集与判定口径

- 状态：**已定稿并落地实现**（2026-10-07；用户选定接入方式 A：生成期软门禁）
- 归属：REQ-73 / `feat-a2ui-design-lint`（P1，passes=false）
- 上游依据：`docs/design/2026-10-01-a2ui-visual-quality-plan.md` 第 3 节（L3 确定性设计门禁）、`docs/testing/2026-10-02-a2ui-impeccable-trial.md`（Impeccable `detect` 在渲染页抓到 `nested-cards` / `side-tab`）

## 1. 为什么把口径定在 surface JSON 层

渲染页截图能发现的问题，只要能在组件树上表达，就不必依赖像素：

- sidecar 手里只有 surface JSON（`components` 邻接表 + `props` + `children` 引用），拿不到渲染后的元素尺寸；
- 生成期就能算，才有可能把违规**回灌给模型自纠**（与既有 catalog 校验同一通路），而不是等截图后人工发现；
- 阈值全部取自**技能里已经写给模型的编排规则**（`sidecar/skills/agent-generated-ui/SKILL.md`），避免出现「模型照技能写、门禁却拒」的自相矛盾。

不依赖像素的代价：「图片占比」只能重定义为**结构性阈值**（单条目图片数、同容器图片数），不是屏占比。屏占比类判断继续留人工与固定样本。

## 2. 规则表

计数单位是**已经过 catalog 校验的 surface 组件树**；`url`/`href`/`src`/`image`/`imageUrl` 等 URL 类型属性一律不扫（它们本来就该是链接）。

| 规则 | 判定口径（JSON 层可计算） | 阈值 | 级别 |
|---|---|---|---|
| **L1 裸露 URL** | 对自由文本属性做 `(?:https?://\|www\.)` 匹配：`Text.text`、`Card.title`、`Section.title/subtitle`、`Stat.value/label/hint`、`Chip.label`、`Button.label`、`NewsItem.headline/summary/source`、`EntityItem.title/subtitle/source/attributes`、`DataTable` 单元格与 `caption`、`Tabs.titles`、`ChoiceGroup.label/options/descriptions`、`Progress.label` | 命中 ≥ 1 处 | error |
| **L2 强调色预算** | **不同彩色语义角色数**：`set(tone ∈ primary/secondary/tertiary/error) ∪ {"accent:<值>"}`；另计彩色出现总次数 | 角色数 > 2 提示、> 4 拦截；出现次数 > 8 提示 | warn / error |
| **L3 一屏条目数** | (a) 每个带 childlist 的容器的**直接子项数**；(b) `Row(wrap)` 里**全为 EntityItem** 的子项数；(c) 条目型组件总数 = `NewsItem` + `EntityItem` + `Card` | (a) > 8 拦截；(b) > 6 提示；(c) > 12 提示 | error（a）/ warn（b·c） |
| **L4 长文塞容器** | `max(len(Text.text))`；任一 `Card` 子树内 `Text.text` 长度之和 | 单 Text > 800 提示、> 2000 拦截；Card 子树文本合计 > 1200 提示 | warn / error |
| **L5 容器嵌套** | 从 root 到每个节点，路径上 `Card` / `Section` 出现次数（root 不计） | ≥ 3 层 | error |
| **L6 图片密度与档位** | (a) 同一容器直接子项中 `Image` 组件个数；(b) `Image` 是否给了 `size` 或 `ratio` | (a) > 1 提示；(b) 在列表/条目上下文（父容器为 List 或 wrap Row，或在 EntityItem.children / Card 内）且 `size`、`ratio` 都缺 → 提示 | warn |
| **L7 提交型交互** | (a) 独立 `ChoiceGroup`（不在任何 `Form` 子树内）是否给了 `action`；(b) `Form` 子树里的字段（`ChoiceGroup` / `TextField`）`name` 是否非空且互不相同；(c) `Form` 是否至少有一个字段、是否嵌套了 `Form`；(d) `Form` 内的字段是否自带 `action`；(e) `Form` 的字段数 | (a)(b)(c) 命中即拦截；(d) > 0 提示；(e) > 8 提示 | error（a·b·c）/ warn（d·e） |

### 修法建议（随失败信息一并回灌）

| 规则 | 建议改法 |
|---|---|
| L1 | 把该地址放进 `Link.href`（或 `Image.src`），正文只留来源名 |
| L2 | 只保留 1~2 处彩色 `tone`（通常在头条、状态标签、关键数字上），其余改 `tone="neutral"` |
| L3 | 给「头条 + 分类 + 其余条数」，或按分类拆 `Tabs`；条目数降下来再排版 |
| L4 | 拆成多条条目（List / NewsItem / EntityItem）；结论留正文，条目进界面 |
| L5 | 去掉内层容器，或把内层 `Card` 换成 `List` 分隔线形制 |
| L6 | 一条条目只留一张图；缩略图给 `size="s"` 或 `ratio="1:1"` |
| L7 | 独立选择组补 `action`（`name` 必填），或把它放进一个 `Form`；`Form` 里给每个字段写唯一 `name`，并去掉字段自己的 `action`（提交由 `Form` 负责）；一屏多问请合并成一个 `Form` |

### 阈值出处

| 规则 | 依据（原文位置） |
|---|---|
| L1 | 技能「怎么排」表：外链一律用 `Link`，**不要把 URL 直接写成 Text** |
| L2 | 技能编排规则 3：一块界面最多 **1~2 处**彩色 `tone`。实现修正：按**不同角色**计数——项目已验收的「任务总览」模板用 `error` 标 P0、`primary` 标 P1（4 处、2 种角色），按次数算会把自家模板误报 |
| L3 | 技能编排规则 2：新闻首页最多 **8 条**；「实体清单」一屏 **3~6 条**；「不要把 17 条都堆在第一屏」 |
| L4 | 技能「规矩」末条：**不要把长文塞进一个 Text 或 Card** 里逃避排版 |
| L5 | Impeccable `detect` 在渲染页命中 `nested-cards`；`Card`/`Section` 是同一层语义的分组手段，套三层即失去分组意义 |
| L6 | 2026-10-02 电商样本教训：无尺寸语义时一条商品卡被一张图占掉半屏；技能「缩略图务必给档位」 |
| L7 | 2026-10-17 实机再现（REQ-104 / REQ-105）：一屏三个单选选择组 = 用户点三次、三轮不完整答案；技能编排规则 11 与「选择表单」构图「一屏多问用 `Form` 一次提交」。字段数 8 与提交期 20 键 / 2048 字节上限（§11.2）同源 |

## 3. 严重级与接入方式（建议）

- **error**：计入回灌，与 catalog 校验失败同一形态返回给模型（结构化 `issues`：`path` + 规则号 + 建议改法），模型按既有「自纠一次」机制重试；**不阻塞文本回答**，二次仍失败则照既有降级。
- **warn**：不拦，附在 `render_ui` 的返回里（模型可见但不强制），并在回归脚本中统计。
- **接入点建议（二选一，实现时定并留档）**：
  - A（推荐）**生成期软门禁**：`render_ui` 校验通过后跑 lint，error 级回灌提示、`ui_surface` 照常产出；回归脚本对固定样本做**硬断言**。
  - B **回归期硬门禁**：只在测试/构建期跑，不进运行时链路。
  - 理由：A 把问题挡在生成时且能自纠，同时不新增「界面被拒」的失败面；B 更保守但错过自纠时机。

## 4. 零误报基线（error 级）

实现阶段必须先用现有固定样本跑一遍，**error 级零命中**才算达标；命中则按基线调整阈值或字段白名单（不得反向改样本以迁就规则）：

- `ui/dev/a2ui-baseline-fixtures.ts`、`ui/dev/a2ui-form-fixtures.ts`、`ui/dev/a2ui-theme-preview.tsx`、`ui/dev/a2ui-cleanroom-fixture.ts`
- `sidecar/tests/fixtures/` 下的既有快照
- 近期真实生成的三块界面快照（本轮对话产出的 surface 结构）

## 5. 明确不做（留人工）

图片是否切题、来源是否真实、头条层级是否足够、观感是否「像稿子」——这些不可机器判定，继续由固定样本与人工验收负责。门禁只处理**可判定且可自动修**的部分。

## 6. 定稿决策（2026-10-07）

1. **接入方式 A（生成期软门禁）**：`render_ui` 在 catalog 校验通过后跑 lint；`error` 级进返回值的 `design_lint` 并附 `retry_hint`，`ui_surface` 照常产出（不新增「界面被拒」的失败面）；`warn` 级进 `warnings`。
2. **L2 按不同角色计数**（见上表），不按出现次数——否则会把项目已验收的任务总览模板误报。
3. **L1 不豁免** `DataTable` 单元格：表格里贴裸地址同样应走 `Link`；固定样本中无此形态，故保持 `error`。
4. **L3 拆三档**：单容器 > 8 拦截；实体行 > 6 提示；条目总数 > 12 提示。

## 7. 实现与验证

- 实现：`sidecar/tlb_agent/a2ui/lint.py`（`lint_surface`）；接入：`sidecar/tlb_agent/a2ui/tools.py`；单测：`sidecar/tests/test_a2ui_lint.py`。
- 每条 issue 含 `rule` / `severity` / `message` / `suggestion` / `path`（从 root 起的组件引用链），模型可直接按 `suggestion` 自纠。
- **零误报基线（硬断言）**：5 个固定样本——新闻、实体、任务总览、对比、Radix 交互——当前**一条 issue 都没有**（比要求的「error 级零命中」更严）。
- 回归：`pytest tests/test_a2ui_lint.py tests/test_a2ui_contract.py tests/test_a2ui_action.py tests/test_a2ui_submission.py` → **98 passed**。
- 未纳入「干净基线」的样本及原因：`ui/dev/a2ui-form-fixtures.ts` 的 R3 切片是**刻意的极值探针**（五种 tone 并排对照、6×30 契约上限表），它的用途是「形制探针」而不是「好界面」，因此（也理应）命中 L2 提示——把它当零误报基线会让 L2 失去意义。`ui/dev/a2ui-theme-preview.tsx`、`ui/dev/a2ui-cleanroom-fixture.ts` 与 `sidecar/tests/fixtures/` 待补回归脚本时一并纳入。
- 回退方式：门禁只是 `tools.py` 里一段独立调用（`lint_surface`），删掉该段即回到「无门禁」行为；不涉及协议字段、数据迁移或存储格式变更。
