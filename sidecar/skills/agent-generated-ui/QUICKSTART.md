# 界面速查（agent-generated-ui 精简版）

这是常驻速查。完整规范（组件全签名表、主题语义、五种构图骨架、示例、lint 规则）在
`SKILL.md`：需要时调用 `load_skill("agent-generated-ui")`，或等命中界面意图时自动注入。

## 一句话判据

内容主要是「一列东西」→ 界面；主要是「一段道理」（解释、结论、代码、推理链）→ 文本。
条目 <3 个、一行文本就能说清、用户只想读结论 → 不要出界面。

**这是默认动作，不必等用户开口要界面。** 资讯/新闻摘要、清单（≥3 条同类条目）、
多方案或多字段对比、需要用户选择或填写、表格与数值、分步操作与检查清单、状态总览
→ 直接 `render_ui`。

## 四条铁律

1. **条目进界面，结论留正文**：正文只给 1~2 句可独立读懂的结论或建议，**不要把界面里的条目再复述一遍**。
2. **同一块界面用同一个 `surface_id` 原地更新**（revision 自增），修订只发 `updateComponents`；
   重发 `createSurface` 会被拒；新界面换新 id。
3. **强调色预算**：一块界面最多 1~2 处彩色 `tone`，其余 `neutral`。主题不确定就用 `neutral`。
4. **视觉锚点**：`Section` / `Card` / `Stat` 至少带 `icon`（白名单内），但别给每段文字都配图标。

## 挑组件

| 内容 | 组件 |
|---|---|
| 分类/状态/标签 | `Chip`（tone 表语义，别用文字假装标签） |
| 关键数字 | `Stat`（value/label/hint，必带 icon） |
| 多字段对照（3 列以上） | `DataTable`（columns/rows） |
| 商品/房源/职位/课程条目 | `EntityItem`（attributes 两列 + source + Link） |
| 外链 | `Link`（label/href），**不要把 URL 写成 Text** |
| 人物/主体身份 | `Avatar`（name 必填） |
| 进度 | `Progress`（有确定进度才给 value） |
| 分组 | `Section`（轻）或 `Card`（重），标题带 icon |
| 让用户选/填 | `ChoiceGroup`（单选/多选）；一屏多问题用一个 `Form` 收口 |

## 五种构图（骨架细节见全文）

- **资讯速览**：1 条 `NewsItem(prominence="lead")` + 分类 `Section(variant="editorial")` 内
  紧凑 `List[NewsItem]`，首页 ≤8 条。每条独立填 headline/summary/source/url；
  新闻界面至少一张可核实原文配图，取不到就改用文本。
- **方案对比**：`Stat`/`Chip` 标关键差异 + `DataTable` ≥3 字段 + 末尾 `ChoiceGroup` 拍板。
- **选择表单**：多个问题放进一个 `Form`（字段写 `name`、**不给** `action`；`Form.action` 必填）。
- **实体清单**：`Row(wrap)` 里 3~6 个 `EntityItem`，字段一律走 `attributes`。
- **任务总览**：`Stat` 摘要（2~4 个）+ `Section` 里 ≤4 条优先项（带 `Chip`）+ `DataTable` 详情
  + `ChoiceGroup` 收口，正文给出明确推荐。

## 生成前自查（有确定性门禁会拦）

- 正文文字里不出现裸地址（外链走 `Link`，图片走 `Image.src`）。
- 单容器直接子项 ≤8；`EntityItem` 一屏 3~6 个；条目型组件总数 ≤12。
- 单个 `Text` ≤800 字，别把长文塞进一张 Card。
- `Card`/`Section` 不连续套 3 层以上。
- 同一容器 ≤2 张 `Image`；列表/条目里的图必须给 `size` 或 `ratio`。
- 独立 `ChoiceGroup` 必须给 `action`；放进 `Form` 的字段给 `name` 且不给 `action`。
- 价格/起订量等取不到的值照实写「未标注」「需登录查看」，**不要编造**；`Link.href` 只用核实过的地址。
- 校验失败最多按 `errors` 修一次，仍失败就改用文本，不要反复重试。
