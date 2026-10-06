# A2UI · R3-1 DataTable 形制对齐（2026-10-06）

状态：**implemented（程序化证据完整）**。R3-1 = [Radix 综合改造方案](../design/2026-10-05-a2ui-radix-integrated-renovation-plan.md)
§6 中 R3 的第一片（需求 REQ-70 / 任务 R3-1）。

## 改了什么

**保留原生语义 `<table>`**（caption / scope / 数字对齐 / 窄屏滚动都不动），只吸收「行分隔、表头」的形制，
并补上数值列的等宽数字与窄屏不压扁。改动集中在三处：

| 位置 | 改动 |
|---|---|
| `ui/src/components/a2ui/components/data.tsx` | `A2uiDataTable` 的类名不再写死，改由切片开关给出 |
| `ui/src/components/a2ui/themes/recipes.css` | 新增 `.a2ui-table :is(th,td).a2ui-num { font-variant-numeric: tabular-nums }` |
| `ui/src/components/a2ui/formFlags.ts`（新） | 切片开关 `A2UI_FORM_FLAGS.dataTable` + `dataTableFormClasses(enabled)` |

开关打开时的具体形制：

- 表头下边线用 `outline`，行分隔用 `outline-variant`——层次由**线本身**表达，不靠给行加底色（方案 §7）。
- 行分隔去掉 `outline-variant/50` 的透明度修饰（`tokens.ts` 既有纪律：不给 `var()` 颜色叠透明度）。
- 单元格纵向内边距 `py-1.5 → py-2`（根字号 14px，实测 7px）。
- 数据行加 `hover:bg-surface-container`（实色令牌，不用透明度）。
- 数值列：右对齐 + 等宽数字；表头加 `whitespace-nowrap`。
- 表格加 `min-w-[32rem]`（本应用根字号下 = 448px）：窄于此不再压扁列宽，改由外层 `overflow-x-auto` 滚动。

**没有加斑马纹**。方案 §7 写明「不靠给所有块加底色制造设计感」；行分隔已足够定位，再加斑马是重复编码。

## 独立开关与回退

`A2UI_FORM_FLAGS.dataTable`（**构建期常量**）。置 `false` 时 `dataTableFormClasses(false)` 逐项返回改造前的类名：
`border-outline-variant/50`、`py-1.5`、无 hover、无数值列标记、无最小宽度。

为什么不做成运行时开关：R3 只改呈现层，回退要能「立刻回到旧观感」；**用户可见的外观选择**已有主题包机制
（10 包 × 明暗），再叠一层语义重叠的形制开关没有收益。应用按「构建 → 晋升代际」发布，翻转常量等于一次普通发版。
单测逐项钉住两条分支，保证回退路径可达、且不是空实现。

## 证据

### 1. 程序化（真实浏览器 DOM：Playwright + 本机 Chromium）

新增固定样本 `r3table`（`ui/dev/a2ui-form-fixtures.ts`）：**6 列 × 30 行**（`catalog.py` 的 maxColumns / maxRows
上限），含三列纯数字（预估 / 已用 / 完成度）与一列**伪数字**（截止 `10-06`）。
之所以要新样本：R0 的四个样本里**没有一列满足「整列纯数字」**，本片最硬的一条在那四份样本上根本看不出来。

| 观测量 | 920px | 420px |
|---|---|---|
| 表格宽 / 最小宽 | 852 / 448 px | 448 / 448 px |
| 容器 client / scroll | 852 / 852 | 352 / 448 |
| **容器内滚动** | 否（放得下） | **是** |
| 列对齐 | 左 左 **右 右 右** 左 | 同 |
| `font-variant-numeric` | normal normal **tabular-nums ×3** normal | 同 |
| 表头线 / 行线 | rgb(112,120,129) / rgb(192,199,209) | 同 |
| 表头 py / 单元格 py | 8px / 7px | 同 |

- 等宽数字与右对齐**只在纯数字列生效**：`截止`（`10-06`）仍是文本列、左对齐，没被误判。
- 420px 下表格保持 448px、容器 352px → **容器内横向滚动**，而不是把 6 列压到 70px。

### 2. 视觉对照

`docs/testing/assets/2026-10-06-a2ui-r3-1-datatable/`（12 张 + `manifest.json`）：R0 的 `task` / `comparison`
与新增 `r3table`，各 宽 × 窄 × 浅 × 暗。对照 R0 基线目录 `docs/testing/assets/2026-10-05-a2ui-radix-baseline/`。

- `r3table` 宽屏：数值列竖向对齐、表头线明显强于行线、行高舒展、无斑马纹 —— 与本片目标一致。
- `r3table` 窄屏：最右列越出卡片右边界、需横向滚动，**不是压扁**。

### 3. 回归

- `npx tsc --noEmit` 无错；`npx vitest run` **50 文件 368 项全过**（R2 时 49/364；新增 `formFlags.test.ts` 4 项）。
- `test_a2ui_contract.py` + `test_a2ui_action.py` **66 passed**；L2 载荷、幂等键、revision 未动。
- `npm run build` 成功（33.79s）。

### 4. 体积（vs R0 基线）

| 指标 | R0 | R3-1 | 增量 |
|---|---:|---:|---:|
| dist CSS 合计 | 311,128 B | 311,241 B | **+113 B** |
| A2UI 相关 CSS | 86,647 B | 86,680 B | **+33 B** |

**JS 不可比**：R0 记 27,730,402 B、本次 27,502,264 B（差 −228,138 B），但自 R0 起构建图已变
（A2UI 所在共享 chunk 由 `SettingsVoiceTab-*` 变为 `HistoryPanel-*`，`pnpm-lock.yaml` 亦有改动）。
R3-1 自身只加了类名字符串与一条 CSS 声明，解释不了这个量级。要精确归因须先做 chunk 归因（R0 已标注该限制）。

## 顺带查出的一个既有缺陷（**不在本片修，需要你定**）

`tabular-nums` 一开始**根本不生效**。根因（三段皆有产物证据）：

1. `.tabular-nums{--tw-numeric-spacing: tabular-nums; font-variant-numeric:var(--tw-ordinal) var(--tw-slashed-zero) var(--tw-numeric-figure) var(--tw-numeric-spacing) var(--tw-numeric-fraction)}`
   —— 工具类**生成了**，但它拼的是 base 层变量；
2. 本项目 `ui/tailwind.config.cjs` 关掉了 `preflight`，Tailwind 的 base 层变量块
   （`*,::before,::after{--tw-ordinal: ; --tw-slashed-zero: ; …}`）随之缺失——产物里 grep 不到任何一个默认值；
3. 五个变量里四个无值 → 整条声明在计算值阶段失效 → 计算值回落 `normal`（实测）。

**影响面**：Tailwind 的整个 `font-variant-numeric` 工具类族（`ordinal` / `slashed-zero` / `tabular-nums` /
`lining-nums` / …）在本项目**静默失效**。已确认的受害者不止表格：`data.tsx` 里 `Progress` 百分比
`<span className="… tabular-nums">` 同样是空操作 —— 那个归 R3-2。

本片按仓库既有做法绕开（`recipes.css` 直接写声明，与既有的 `.a2ui-news-meta`、`.a2ui-entity-attr-value` 一致），
**但这是绕，不是修**：只要有人再写 `tabular-nums`，就会再踩一次。请你二选一：

- **A（推荐）**：补回那几个 `--tw-*` 默认值（约 5 行 CSS），让该工具类族整体恢复；
- **B**：在技能 / 代码规范里明令「A2UI 内不用 `font-variant-numeric` 工具类，一律写在 `recipes.css`」。

## 未验证 / 需要你判断

1. **像素级差异**：`tabular-nums` 生效前后，本片 12 张截图**字节数完全一致**。属性层面已确认生效（见上表），
   但在这套系统字体栈下数字宽度本来就没有可见变化 —— 所以「看起来更整齐」这句话**在这些样本上没有像素证据**。
   要看到差别需要数字宽度敏感的场景（多位数金额、长数字）。
2. 真实窗口观感仍需你重启应用后看一眼（`dev:no-watch` 不监听文件变化，改动前的模块会被缓存）。
3. R3-1 只做 DataTable；Chip/Stat/Progress（R3-2）、Button/TextField/Card（R3-3）、Tabs/ChoiceGroup（R3-4）未动。



---

## 集中修：`tabular-nums` 失效的根因与修复（2026-10-06 追加）

你选了 **A（集中修）**。追下去发现根因比"缺几个变量"更靠前一步。

### 根因

`ui/src/App.css` 开头只有两条指令：

```css
@tailwind components;
@tailwind utilities;
```

**没有 `@tailwind base;`**。而 Tailwind 的 `--tw-*` 默认值（`--tw-ordinal`、`--tw-translate-x`、
`--tw-ring-color` …）是**随 base 层输出**的——这一层从未生成，所以那组变量在产物里一个都不存在。

探针：`--tw-pinch-zoom` 与 `--tw-contain-size` 没有任何工具类会用到，修前产物里计数为 **0**，是干净的判据。

### 修复

在 `App.css` 补回 `@tailwind base;`。`preflight` 仍按 `tailwind.config.cjs` 关闭，因此 base 层
**只输出那组默认值，不带来任何 reset**（产物实测：无 `tab-size:4`、无 `::-moz-focus-inner`、
无 `summary{display:list-item}`；reset 仍由 `App.css` 手工处理，分工不变）。

同时**撤回 R3-1 的绕法**：数值列改回 Tailwind 原生 `tabular-nums`，`recipes.css` 里的 `.a2ui-num` 与
它的声明一并删除。

### 验证

| 项 | 结果 |
|---|---|
| 产物探针 | `--tw-pinch-zoom` / `--tw-contain-size` 出现（修前为 0） |
| preflight 残留 | 无 |
| dist CSS 合计 | 311,241 → 313,735 B（**+2,494 B**） |
| 真实 DOM（920px） | 三个纯数字列 `font-variant-numeric` = `tabular-nums`（撤回绕法后仍如此） |
| 真实 DOM（420px） | `scrollsInside=true`（表格 448 / 容器 352） |
| `tsc` / `vitest` | 无错；**51 文件 369 项全过**（新增 `tailwindBaseLayer.test.ts` 1 项防回归） |
| 12 张截图 vs 修前 | `cmp` **逐字节一致**（本批样本没有用到受影响的那几族工具类） |

### 必须说清的连带影响

同一条根因下，**所有"自我只设一个变量、其余靠拼"的工具类族此前都是空操作**，而本仓库用得很密：
`-translate-x-1/2` / `-translate-y-1/2`（居中）、`group-hover:scale-*`、`rotate-*`、
`backdrop-blur-*`（弹层）、`focus:ring-*`、`blur-xl`、`drop-shadow-*` —— 代码里 **60+ 处**
（`grep` 已达上限被截断）。补回 base 层后这些会**开始真正生效**：

- 居中类元素（`left-1/2 -translate-x-1/2` 的浮层、拖拽把手）位置会移动；
- 弹层的背景模糊会出现；
- 焦点环、hover 缩放、图标位移会出现。

这是**「恢复本来正确的行为」，不是引入新样式**；但它是一次**全应用范围的视觉变化**，与本片
（A2UI DataTable）无关。**未经我验证**：这些变化在各界面具体长什么样。建议单独立项做前后对照截图
再决定是否随某次发布一起上。

### 一条自我更正

本轮中途我曾说"集中修已落"，那是**错的**：当时假设的路径 `ui/src/styles.css` 根本不存在，
编辑没有落盘，`a2ui-num` 绕法当时仍在原处（也因此中途那次"复采"与修前逐字节相同，属于无效证据）。
真正落盘是本节这一次；上面表格里的数据全部来自落盘之后的重新验证。
