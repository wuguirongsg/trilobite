# A2UI 排版规范化（字级 / 行高 / 字距 / 字重 / 间距 + technical 标题族）

状态：**implemented（程序化 + 截图证据）**；真实模型生成的观感验收仍归 R5。
开关：`A2UI_FORM_FLAGS.typography`（构建期常量），surface 输出 `data-a2ui-typography="on"`，
规则全部写在 `recipes.css` 的该作用域内——置 false 即整体回到改造前的度量。

起因：用户看过 radix-ui.com/themes 的两组 demo 后指出「**主要不是颜色的问题，是排版/字体样式的问题**」。
这与 R1 试点和"官网观感"对照切片的结论一致（配色不是瓶颈）。本切片把这句话变成可量化的改造。

---

## 1. 病灶：与 Radix 排版令牌的逐项对照

Radix 的字级（本地 `styles.css` 实测）：12/16、14/20、16/24、18/26、20/28、24/30（字号/行高，px），
字距随字号从 +0.0025em 收敛到 −0.025em，正文默认 16px/1.5。

改造前我们的真实渲染值（四个样本实测）：

| 角色 | 字号 | 字重 | 行高 | 行高比 | 字距 | 字体 |
|---|---|---|---|---|---|---|
| surface-title | 23px | **700** | 28.1 | 1.22 | −0.018em | **JetBrains Mono** |
| news-headline | 26px | 600 | 35.1 | **1.35** | normal | Newsreader |
| section-title | 19px | **700** | 25.7 | 1.35 | normal | **JetBrains Mono** |
| card-title | 16px | **700** | 21.6 | 1.35 | normal | **JetBrains Mono** |
| body | 14px | 400 | 23.1 | **1.65** | normal | Inter |
| news-meta | 13px | 500 | 19.5 | 1.5 | +0.025em | Inter |
| button / tab | **12.25px** | 500 | 17.5 | 1.43 | +0.025em | Inter |
| table-td | **10.5px** | 400 | 17.1 | 1.63 | normal | Inter |

五条具体问题：

1. **字号混着两套度量**：12.25 / 10.5 / 17.5 是 Tailwind `rem × 14px root` 的零头，而 recipes.css 里
   另有一批手写 px（14 / 19 / 23 / 26）。同一块界面里两套体系并存。
2. **行高排反**：正文 1.65、表格 1.63，比标题的 1.22–1.35 还松。Radix 是"字越大越紧"。
3. **字距体系缺失**：只有 surface-title 一个负值，其余 normal；大字不收，小标签却带 tracking-wide。
4. **字重只有 400/500/700，三级标题一律 700**：层级全靠字号硬撑，还显得笨重
   （Radix 的层级来自尺寸 + 行高 + 字距，不是加粗）。
5. **间距不成 4px 阶**：`gap-1/2/3/5/7` 在 14px root 下 = 3.5 / 7 / 10.5 / 17.5 / 24.5px，卡片 padding 12.25px。
6. **字体族在三档之间跳**：technical 用 JetBrains Mono 当标题族（"机械感"的直接来源），
   editorial 换 Newsreader，playful 又是默认——这是用户所说"字体样式"最扎眼的一处。

---

## 2. 改了什么

| 项 | 改造前 | 改造后 |
|---|---|---|
| 字级阶 | 23 / 19 / 16 / 14 / 13 / 12.25 / 10.5 | **24 / 20 / 16 / 14 / 13 / 12**（全部 px 整数阶） |
| 行高 | 标题 1.22–1.35，正文 1.65，表格 1.63 | 界面标题 1.25、区块 1.3、卡片 1.4、正文 1.5、控件/小字 1.45 |
| 字距 | 仅标题 −0.018em | 阶梯：标题 −0.012em → 区块 −0.008em → 条目 −0.004em → 小字 +0.0025em |
| 字重 | 三级标题一律 700 | **600**（正文 400 / 标签 500 不变） |
| 间距 | 3.5 / 7 / 10.5 / 17.5 / 24.5px，卡片 padding 12.25px | **4 / 8 / 12 / 16 / 24px**，表面 padding 16px、卡片 padding 16px、区块间距 24px |
| technical 标题族 | JetBrains Mono | **正文字体**（等宽只留给代码与数字列）；`--a2ui-font-meta` 同步改回正文族 |

> **更正（2026-10-07）**：本表与 §3 里的「Mono → Inter」是**声明变化**——实测本机并未安装 Inter，
> 当时实际字形仍是 PingFang SC。真正的字体切换在次日完成（正文族改系统 UI 字体），
> 见 `docs/testing/2026-10-07-a2ui-ui-font.md`。
| editorial | 30 / 26 / 15px、间距 30 | 保留阅读版式的 28 / 22 / 15px 与衬线标题，只并入新阶的行高、字距与 4px 间距 |

实现方式：**纯 CSS 度量层**（recipes.css 尾部一个 `[data-a2ui-typography="on"]` 作用域块）。
不动组件结构、不动 props 语义、不动 JSON 契约、不新增字段。

---

## 3. 改造后的实测（同一探针，同一批样本）

| 角色 | 字号 | 字重 | 行高 | 字体 |
|---|---|---|---|---|
| surface-title | 23 → **24px** | 700 → **600** | 28.1 → 30 | Mono → **Inter** |
| section-title | 19 → **20px** | 700 → **600** | 25.7 → 26 | Mono → **Inter** |
| card-title | 16px | 700 → **600** | 21.6 → 22.4 | Mono → **Inter** |
| body | 14px | 400 | 23.1 → **21** | Inter |
| button / field | 12.25 → **13px** | 500 / 400 | 17.5 → 18.9 | Inter |
| table-th / td | 10.5 → **12px** | 500 / 400 | 14 → 17.4 | Mono → **Inter** |
| 表面 padding | 18 → **16px** | — | — | — |
| 卡片 padding | 12.3 → **16px** | — | — | — |
| 区块间距 | 18 → **24px** | — | — | — |
| 行间距（gap） | 7 → **8px** | — | — | — |

截图：`assets/2026-10-06-a2ui-typography/`
（`before-*` / `after-*`：r3form、task、news、entity；左侧列表 = 组件族 + 表格 + 选择组，
editorial 的衬线标题与阅读字号按设计保留）

---

## 4. 回退

`A2UI_FORM_FLAGS.typography = false` → surface 不再输出 `data-a2ui-typography`，
全部度量规则失效，逐项回到 §1 的改造前数值。单测钉住两条分支（`typographyFormClasses`），
组件测钉住属性存在性。

---

## 5. 未做 / 边界

1. **没有做响应式缩放**：Radix 用 `--scaling` 让整套字级随密度缩放；我们只固定了一套阶。
   窄容器下目前靠换行与已有的容器查询，不额外缩字——缩字会牺牲可读性，不建议顺手加。
2. **没有设行宽（measure）**：正文最大行长仍由容器决定；editorial 的 `68ch` 是既有实现。
3. **只改了 technical 的标题族**：editorial 的 Newsreader 与 playful 的默认族按设计保留。
4. **字体族本身没换**：正文仍是 `Inter → Noto Sans SC → PingFang SC …`；若要与官网 demo 完全一致，
   可以把系统 UI 字体（`-apple-system`）提到最前，但那会影响中文回退，需单独评估。
5. 真实模型生成的观感（模型会不会因为字级变化而改变组件选择）归 R5。

---

## 6. 验证

- `npx tsc --noEmit`：0
- `npx vitest run`：**50 文件 384 项全过**（新增排版开关 1 项 + surface 属性断言）
- `npm run build`：成功；门禁通过（含色板对比度「正文类最紧的一处 4.53:1」与 `App.css` 保留 `@tailwind base;`）
- dist CSS 合计：316,217 → **319,729 B（+3,512 B）**
- 前后端契约、props、action 载荷、revision 门控、幂等键：**零改动**
