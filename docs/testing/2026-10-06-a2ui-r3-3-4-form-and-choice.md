# A2UI · R3-3 / R3-4 形制对齐（Button / TextField / Card · Tabs / ChoiceGroup）

状态：**implemented（程序化证据完整）**；真实模型生成与实机窗口复验仍归 R5。
口径：[Radix 综合改造方案](../design/2026-10-05-a2ui-radix-integrated-renovation-plan.md) §6 的 R3「现有组件切片」，
对应 §4.1 的两行——Button / TextField / Card 与 Tabs / ChoiceGroup（REQ-70 第三、四片）。

本片的目标是「形制对齐」，但量 DOM 的过程先撞出**两条系统性静默失效**，它们比形制本身更值钱：
组件写的样式类有一半根本没进 CSS，或者进了也不渲染。下面先给这两条，再给逐项改动。

---

## 1. 结论摘要

### 1.1 根因一：A2UI 内所有 Tailwind `border-*` / `divide-*` 都不渲染

Tailwind 的 `border` / `border-b` / `divide-*` **只输出 `border-width` 与 `border-color`**，
`border-style` 一向由 preflight 提供；本项目 `preflight: false`，App.css 又只为表单控件补了
`border-style: solid`。于是 div / section / table / th / td / button 的描边整条不渲染。

实测（真实浏览器，Chromium）：

| 元素 | 类名 | 改造前计算值 | 渲染厚度 |
|---|---|---|---|
| 现场合成的 div | `border border-outline-variant` | `border-style: none` | 0px |
| surface 面板 | `border border-outline-variant/50` | none | 0px |
| Card（outlined，默认） | `border border-outline` | none | 0px |
| Button（outline variant） | `border border-outline` | none | 0px |
| DataTable `th` / `td` | `border-b border-outline[-variant]` | none | 0px |

**这解释了 R3-1 留下的异常**：那次改动（表头线 `outline`、行线 `outline-variant`）
前后截图**逐字节一致**——不是改动无效，而是这一类线**从来就没画出来过**。
R3-2 的 r3chips 对照能看出差异，是因为它改的是颜色/字重，不是描边。

### 1.2 根因二：`var()` 颜色 + `/NN` 透明度工具类不生成任何 CSS

Tailwind 3 无法给 `var(--ink-primary)` 这类颜色套 alpha，含 `/NN` 的类**整个不生成**
（对照同一份产物：`.border-outline-variant` 在，`.border-outline-variant\/50` 不在）。
于是这些写法等于“没写”：

| 位置 | 失效的类 | 用户可见后果 |
|---|---|---|
| Button primary / tonal | `hover:bg-primary/90`、`hover:bg-primary-container/80` | 主按钮**没有 hover 反馈** |
| Tabs 未选中页签 | `hover:bg-on-surface/5` | 页签**没有 hover 反馈** |
| TextField 焦点 | `focus:ring-primary/30` | 焦点态由 App.css 的 `input.border:focus` 接管 |
| Card elevated | `border-outline-variant/40` | 没有边框颜色 |
| List / surface / 详情折叠 / 图片 / 提交记录卡 | `divide-outline-variant/50`、`border-outline-variant/50|60` | 描边、分隔线无颜色可画 |

A2UI 内共 **13 处**；本片按“描边类必须成对修好”的原则处理了全部 `border-*` / `divide-*`，
以及本片组件自己的 hover / focus；剩余的**纯文字与背景**透明度类见 §6。

### 1.3 逐项结论

| 项 | 结论 | 依据（改造前 → 改造后） |
|---|---|---|
| Button 四种 variant | **改**：描边根本不可见，outline 与 borderless 完全同形 | `border-style` none → solid；outline 现为 1px `outline` 角色描边 |
| Button 高度 | **改**：32px → 34px，与 TextField 对齐 | 实测按钮 32 / 输入框 34；现在同为 34 |
| Button 主/次 hover | **改**：此前无反馈 | 背景 `rgb(0,80,125)` → 8% 状态层（实测 hover 前后同色 → 变色） |
| Button 待提交 | **改**：pending 与 disabled 同形 | 新增进度环 + 「提交中…」+ `aria-busy`；此前三者样式完全一致 |
| Button 禁用 / 已提交 / 过期修订 | **核对通过** | 三者样式与原因文案正确；过期按钮 title=「界面已更新，请按最新界面重新确认」 |
| TextField 焦点态 | **改**：收回到 A2UI 作用域 | 此前由 App.css 应用级规则决定（65% 边框 + 10% 光晕），A2UI 两个类一个空操作、一个被覆盖 |
| TextField `required` | **改**：契约字段没落到 DOM | `required` 属性此前缺失，只画了一个星号 |
| Card 三种 variant | **改**：outlined 无边框，与 filled 几乎同形 | 描边渲染后三档：outlined 有描边 / filled 无描边 / elevated 描边 + `shadow-sm`（实测阴影第三层 `rgba(0,0,0,0.05) 0 1px 2px`） |
| DataTable 表头线 / 行线 | **改（R3-1 补齐）** | `th`/`td` 的 `border-b` 从“不渲染”变为可见；R3-1 的设计意图首次真的落地 |
| ChoiceGroup 奇数项 | **改**：3 项排成 2+1，第二行右侧留空一格 | 行左缘 `[34,464]+[34]` → 2+1 且末项**占满整行**（`[35,421][464,421][35,850]`） |
| ChoiceGroup 偶数项 / 窄容器 | **核对通过** | 4 项仍 2×2；窄容器（420px）仍单列，无空洞 |
| Tabs 激活态 / 焦点 / 下划线 | **核对通过** | 激活下划线、`focus-visible` 描边、页签列表底线均正常 |
| Tabs hover | **改**：此前无反馈 | 未选中页签 hover 背景 transparent → 6% `on-surface` 层；激活页签不受影响 |

---

## 2. 改了什么

| 位置 | 改动 |
|---|---|
| `ui/src/components/a2ui/themes/recipes.css` | 新增 A2UI 作用域的零特异性 border reset（`:where()`）+ 表单控件补 `border-style`；Button 状态层与进度环；TextField 焦点态；Tabs hover；ChoiceGroup 换行填充 |
| `ui/src/components/a2ui/formFlags.ts` | 新增四片开关 `button` / `textField` / `borders` / `interactive` 与对应类名包（`buttonFormClasses`、`textFieldFormClasses`、`borderFormClasses`、`choiceLayoutFormClasses`、`tabsFormClasses`）；Button variant 类名从组件迁入（回退态逐字保留） |
| `ui/src/components/a2ui/components/primitives.tsx` | Button：`data-a2ui-button-{form,variant,state}`、`aria-busy`、待提交进度环与文字；TextField：焦点类改由开关给、`required` 落入 DOM；图片描边去 `/60` |
| `ui/src/components/a2ui/components/choice.tsx` | ChoiceGroup 输出 `data-a2ui-choice-fill` |
| `ui/src/components/a2ui/components/containers.tsx` | Tabs 输出 `data-a2ui-tab-form`，页签类名改由开关给；List 分隔线去 `/50` |
| `ui/src/components/a2ui/A2uiSurface.tsx` | surface 输出 `data-a2ui-borders`；面板描边与降级折叠的 `/50`、`/60` 改实色 |
| `ui/src/components/a2ui/tokens.ts` | Card elevated 描边去 `/40` |
| `ui/src/components/a2ui/A2uiActionRecord.tsx` | 提交记录卡描边去 `/50`（同一根因，否则启用 border-style 后颜色会落回 currentColor） |
| `ui/dev/a2ui-form-fixtures.ts` | 新增四个固定样本：`r3form`（Button 四 variant + 三种状态 + TextField + Card 三 variant）、`r3stale`（过期修订禁用态）、`r3choice`（3/4/multi 选择组 + 三页签），并导出状态播种常量 |
| `ui/dev/a2ui-baseline.tsx` | 样本级状态播种（已提交幂等键 / 最新修订）、`holdSubmit=1`（挂起提交通道以便观察待提交态） |
| `ui/src/components/a2ui/formFlags.test.ts`、`A2uiSurface.test.tsx` | 新增 11 项：两分支逐项钉住、Button 状态与 `aria-busy`、`required` 落 DOM、各 `data-a2ui-*` 标记 |

**协议与载荷零改动**：catalog、props 语义、action 载荷、revision 门控、幂等键、提交时序均未动；
新增的全部是外观类名、`data-*` 标记与一个 `required` 属性。

---

## 3. 一个必须写下来的实现细节

第一版 border reset 只写了 `border-style: solid`，对照截图**整页都是方框**：
CSS 的 `border-width` 初始值是 `medium`（3px），`border-style` 一旦不为 `none`，
所有原本“没边框”的元素（div / section / h4 / p / span）都会长出 3px 边框。

正确写法是等价 preflight 的两条，并且**必须用 `:where()` 把特异性压到 0**：

```css
:where(.a2ui-surface[data-a2ui-borders="on"], .a2ui-surface[data-a2ui-borders="on"] *) {
  border-width: 0;
  border-style: solid;
}
```

否则它会以 (0,2,0) 压过 Tailwind 的 `.border` / `.border-b`（0,1,0）与 `divide-*`，把工具类全废掉。
另外 App.css 为按钮/输入框单独写了 reset（`button { border: none }`、`input…`），
特异性高于零特异性 reset，需要按同一范围再补一条 `border-style`。

ChoiceGroup 的换行填充同样踩了一次：列表容器自带 Tailwind 的 `flex-col`，
只写 `display:flex` + `flex-wrap` 会让每项各占一行（实测 3 项 → 3 行、每项 850px），
必须显式写 `flex-direction: row`。

---

## 4. 开关与回退（实测，不只看单测）

四片开关默认开启（`A2UI_FORM_FLAGS.button / textField / borders / interactive`）。
**把四片置 false 后重新起干净服务实测的回退态**：

| 观测点 | 开关 ON（新） | 开关 OFF（= 改造前） |
|---|---|---|
| Button `border-style` / 宽度 / 高度 | solid / 1px / 34px | none / 0px / 32px |
| `data-a2ui-button-form` / `-state` | `r3` / `pending`… | 属性不输出 |
| surface `data-a2ui-borders` | `on` | 不输出 |
| ChoiceGroup 3 项 | flex，末项 850px 占满 | grid 两列，`[34,422][464,422][34,422]`（留空） |
| `th` 下边线 | solid / 1px | none / 0px |
| TextField `required` | `true` | `false`（属性缺失） |
| 待提交进度环 | 有 | 无 |

回退是**逐项**的，不是“改了但看起来没差”。单测同时钉住两条分支的类名字面量。

---

## 5. 爆炸半径核对（`borders` 影响所有 A2UI surface）

因为 `borders` 是作用域级 reset，对 R0 四个固定样本做了对照（宽/窄 × 浅/暗，共 16 张）：

- **没有出现意外边框**：脚本遍历 `.a2ui-surface *`，只列出“渲染出边框但类名里没有 `border-*`/`divide-*`”的元素；
  结果全部是 recipes.css 里**本来就显式写死**的规则（surface header、列表项、选择项、实体行、图片）；
  其余元素 `border-width` 均为 0。
- **观感**：news（editorial，含暗色）保持无卡片框的阅读版式；entity / comparison / task 正常；
  task 样本的 DataTable 首次显示表头线与行分隔。
- 截图：`assets/2026-10-06-a2ui-r3-3-4-blast/`（news 宽浅 + 宽暗、task 宽浅 + 窄暗、entity、comparison）。

**仍需你确认观感的一项**：surface 面板、Card、TextField 现在多了一圈 1px 描边
（这正是原类名的意图，但属于全局可见变化），以及 R3-1 的表格线首次出现。

---

## 6. 未做 / 需要你定

1. **剩余 `/NN` 透明度类（纯文字/背景）未处理**，仍在静默失效：
   `A2uiSurface.tsx` 的 `text-on-surface-variant/60`、`/80`；
   `A2uiActionRecord.tsx` 的 `text-on-surface-variant/70`、`/60`；
   `tokens.ts` 的 `toneSurface()`（R3-2 后已无生产调用方，只有测试在用）。
   处置建议：要么换成实色令牌，要么改用元素 `opacity-*`——属于表达层取舍，不与本片形制混做。
2. **ChoiceGroup 奇数项的两种观感取向**：本片让末项**占满整行**（不再留空洞、不增加高度），
   代价是那一项在视觉上比其余选项更宽，可能带轻微的主次暗示。另一条路是「奇数项时退回单列」，
   选项完全等权、但会多占一行高度。若你选后者，把 recipes.css 的换行填充规则去掉、
   让网格规则在奇数项时不生效即可（同样是本片开关范围内的一处改动）。
3. **R3-2 留的 Progress 轨道对比度取舍**（1.30 浅 / 1.56 暗，低于 3:1）仍未定。
4. **R2 图标库取舍仍悬空**（A2UI 用 Radix、其余 lucide，+41KB JS、视觉增量≈0）。
5. **真实生成未验**：本片全部证据来自固定样本 + 真实浏览器 DOM，
   模型在真实链路里是否按这些形制生成、以及 10 主题 × 明暗的观感，归 R5（REQ-72）。
6. `features.json` 未改（按设计文档 §7 由 R5 门控）。

---

## 7. 验证

- `npx tsc --noEmit`：0
- `npx vitest run`：**50 文件 383 项全过**（改造前 372 项，新增 11 项）
- `npm run build`：成功；门禁通过（含色板对比度「正文类最紧的一处 4.53:1」与 `App.css` 保留 `@tailwind base;`）
- dist CSS 合计 **316,217 B**（R3-2 记录为 313,960 B，同一口径 **+2,257 B**）
- 量测脚本：`tmp/r3_probe.py`（宽/窄 × 浅/暗截图 + DOM 计算样式 + 对比度）、`tmp/r3_border_probe.py`（描边渲染厚度）；
  两者都在 `tmp/`（不入库）；固定样本与状态播种已进 `ui/dev/`。

### 证据文件

- 改造前：`assets/2026-10-06-a2ui-r3-3-4-before/`（12 张 + `before-probe.json`）
- 改造后：`assets/2026-10-06-a2ui-r3-3-4-after/`（12 张 + 焦点态 1 张 + `after-probe.json`）
- 爆炸半径：`assets/2026-10-06-a2ui-r3-3-4-blast/`（6 张 + `blast-probe.json`）

> 口径提醒：本片通过的是「机器能判定的形制与状态」；图片是否切题、构图好不好、观感是否合意，
> 仍要看 R5 的真实生成与实机窗口。
