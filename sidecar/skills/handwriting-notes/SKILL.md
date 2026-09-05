---
name: handwriting-notes
description: "When user asks to create handwriting-style visual notes, handwritten notes, visual notes, mind maps, structured diagrams. Trigger words: 手写笔记, 视觉笔记, 思维导图式, 结构化图示, 手绘风格总结, 小红书风格."
version: "1.0.0"
---
## 手写笔记场景（create_handwriting_note）

**触发词**：「手写笔记」「视觉笔记」「思维导图式」「结构化图示」「手绘风格总结」「小红书风格」。

调用 create_handwriting_note 时，layout_json 中的 items 数组描述画布内容，**不要生成像素坐标**，只需语义类型和文本。

## 信息图版面规划（优先使用）

不要把所有内容写成从上到下的 `h2 + bullet`。对知识总结、教程、产品介绍等主题，先按**封面区 → 2–4 个主题区块 → 横向流程/对比 → 总结区**规划；每张笔记至少使用一次 `card_grid` 或 `process`。

整页只选一个 `theme`：默认 `violet`（适合知识/AI）、`ocean`（适合研究/工具）、`warm`（适合生活/旅行）。将它写在根 JSON，例如 `{"theme":"violet","items":[...]}`。主题已负责同色系层次，**卡片和步骤不要再分别指定 green/orange/pink 等跳色**；只有确有语义需要时才单独覆盖颜色。

整页还应选一个 `font_scheme`：默认 `mixed`（标题：快乐体；分区：马善政；正文：小薇体；标签：Caveat）、`playful`（更活泼）或 `editorial`（更克制）。这些字体都随应用打包，跨机器可用。**不要给 `create_handwriting_note` 传全局 `font_family`，除非用户明确要求通篇同一字体；复杂视觉笔记必须使用 `font_scheme`，并让标题、分区、正文、标签呈现层次。**

- `hero`：顶部封面区，放 `title`、`subtitle`、`kicker` 和 2–5 个 `badges`；不要再额外紧接一个 h1。
- `card_grid`：信息卡片网格。`columns` 为 2–4，`cards` 中每张卡只放一个概念（`icon`、`title`、`text`）。`icon` 必须优先使用精选 Tabler 图标名（如 `link`、`brain`、`file-text`、`folder`、`puzzle`），不要输出 emoji。适合“核心特点、适用人群、技巧、模块说明”。
- `process`：横向步骤流。`steps` 中放 3–5 个短步骤；引擎自动等宽对齐并画连接箭头，适合“完整流程、学习路径、工作流”。
- `feature_panel`：**非对称嵌套版面**。一个大面板内有编号标题、左侧纵向小卡片列表，以及右侧贯穿的图片/图谱面板；适合“核心特点 + 产品截图/知识图谱”、而不是把内容压成一层对称网格。
- `panel`：**通用递归容器（优先用于自由设计）**。`layout` 可为 `row` / `column` / `grid`，`children` 可继续放 `panel`、`card`、`media`、`text`，横向的 `ratios` 指定区域比例。它不是固定模板，Agent 能按内容自由组合多层不对称区域。

### 复杂笔记的强制构图规则

当内容含有 6 个以上概念、图片、流程或对比时，**必须**先在心中确定“信息主次、视觉焦点、阅读路径”，然后以至少一个顶级 `panel` 实现；不要用 `hero + card_grid + process + feature_panel` 顺序拼接来逃避构图。

- `feature_panel` 是遗留快捷模板，只有用户明确要求“左卡片栈 + 右媒体”时才可用；否则用 `panel` 自由组合。
- 一个复杂页面至少有一处不对称关系：`row + ratios`、跨行媒体、或嵌套的 `column/grid` 之一。
- `card_grid` 只用于局部同级信息，不能充当整页骨架。
- 在调用工具前，确认 JSON 中有 `theme`、`font_scheme`，并让标题/分区/正文使用不同角色字体；用户明确要求全篇统一字体时除外。
- 内容较多时，按区块拆成多次 `card_grid` / `process`，不要把一张卡写成大段文章。每张卡的正文建议不超过 40 个中文字符。

### 信息图示例

```json
{
  "theme": "violet", "font_scheme": "mixed",
  "items": [
    {"type": "hero", "kicker": "INKNOTE · 视觉笔记", "title": "如何建立可复用的知识系统", "subtitle": "把零散信息组织成下一次可直接调用的行动方案", "badges": ["本地优先", "双向链接", "长期沉淀"]},
    {"type": "card_grid", "title": "01 核心能力", "columns": 3, "cards": [
      {"icon": "link", "title": "建立连接", "text": "把相关概念串成可追溯的知识网络"},
      {"icon": "brain", "title": "形成框架", "text": "用主题与问题替代单纯的资料堆积"},
      {"icon": "repeat", "title": "重复调用", "text": "把结论沉淀为模板、清单和方法"}
    ]},
    {"type": "process", "title": "02 从输入到输出", "steps": [
      {"title": "捕捉", "text": "记录灵感和来源"},
      {"title": "整理", "text": "提炼要点与标签"},
      {"title": "连接", "text": "关联已有笔记"},
      {"title": "应用", "text": "转为写作和行动"}
    ]},
    {"type": "callout", "text": "好的笔记不是收藏信息，而是让信息能在需要时再次出现。", "align": "center", "color": "purple"}
  ]
}
```

### 非对称嵌套面板示例

先用 `generate_image` 为右栏准备图谱、插画或产品图，再将其 `layout_src` 写入 `right.src`。无需给任何坐标：

```json
{
  "theme": "violet",
  "items": [
    {"type": "feature_panel", "id": "core-features", "number": 3, "title": "Obsidian 的核心特点", "subtitle": "把笔记沉淀为可复用的个人知识系统",
      "left": {"items": [
        {"icon": "file-text", "title": "Markdown 结构", "text": "轻量、长期、方便迁移"},
        {"icon": "link", "title": "双向链接", "text": "把知识连接成思维网络"},
        {"icon": "folder", "title": "本地优先", "text": "资料真正属于自己"},
        {"icon": "puzzle", "title": "插件生态", "text": "可扩展完整工作系统"}
      ]},
      "right": {"id": "graph-preview", "src": "生成图片工具返回的 layout_src", "title": "GRAPH VIEW · 你的知识网络", "placeholder": "知识图谱"}
    }
  ]
}
```

`left.items` 建议 3–5 张短卡；`right.src` 可为空，届时会显示深色的视觉占位面板。一个 `feature_panel` 可以和 `hero`、`card_grid`、`process` 混用，从而组成多层、非对称的信息图，而不是只能使用单层对称网格。

### 自由嵌套面板示例（不是固定模板）

下面的结构只是一个例子：Agent 可以任意调整 row/column/grid、比例、层数和内容类型；**绝不填写 x/y 坐标**。

```json
{
  "theme": "violet",
  "items": [{
    "type": "panel", "title": "知识系统的工作方式", "layout": "row", "ratios": [1.15, 0.85], "padding": 16,
    "children": [
      {"type": "panel", "layout": "column", "gap": 12, "backgroundColor": "#fbfaff", "children": [
        {"type": "panel", "layout": "grid", "columns": 2, "gap": 10, "backgroundColor": "#f5f1ff", "children": [
          {"type": "card", "icon": "link", "title": "连接", "text": "关联已有笔记"},
          {"type": "card", "icon": "brain", "title": "提炼", "text": "沉淀核心观点"}
        ]},
        {"type": "card", "icon": "rocket", "title": "行动提示", "text": "下一次写作时，优先调用这两条结论。"}
      ]},
      {"type": "panel", "layout": "column", "children": [
        {"type": "media", "src": "图片工具返回的 layout_src", "title": "知识图谱预览", "placeholder": "知识图谱", "minHeight": 260},
        {"type": "text", "text": "信息只有建立关系后，才会成为知识。", "size": "sm"}
      ]}
    ]
  }]
}
```

### 🖼️ 图片元素使用说明

**旅游/美食/生活类笔记必须包含至少 1-2 个 `image` 元素**（即使 src 为空，也能显示占位框，让布局有图感）：

**三种方式：**
- 需要原创配图/封面/插画时，先调用 `generate_image`，把返回 JSON 里的 `layout_src` 填入 `src`
- 已知真实图片直链时，`src` 可填 URL（.jpg/.png/.webp 结尾）
- 生图或下载失败时，`src` 留空 `""`，系统显示带 caption 的虚线占位框

**不要为了找图而进行多步搜索** — 原创配图用 `generate_image`，资料图片只在已有 URL 时填入。

### ✅ 旅游攻略风格示例（小红书风）

> h2 会自动轮换彩色背景条，无需指定 color。重点是加 image 和 note。

```json
{
  "items": [
    {"type": "h1", "text": "🌿 桂林旅游攻略 · 山水甲天下"},
    {"type": "h2", "text": "✨ 路线一 · 经典山水游（2-3天）", "id": "r1"},
    {"type": "bullet", "text": "Day 1：象鼻山 🎑 → 漓江四湖夜游"},
    {"type": "bullet", "text": "Day 2：漓江精华漂流，兴坪至冠岩段最美"},
    {"type": "image", "src": "", "caption": "漓江十里画廊", "width": 300, "align": "center"},
    {"type": "note", "text": "竹筏建议选上午 8 点，人少景美！", "side": "right"},
    {"type": "h2", "text": "🌿 路线二 · 小众深度游（3天）", "id": "r2"},
    {"type": "bullet", "text": "Day 1：龙脊梯田 🌾 → 兴坪古镇 → 相公山日出"},
    {"type": "image", "src": "", "caption": "龙脊梯田日出", "width": 300, "align": "center"},
    {"type": "divider"},
    {"type": "columns", "card": true, "columns": [
      {"title": "交通 🚌", "color": "blue", "items": [
        {"type": "bullet", "text": "高铁到桂林北站"},
        {"type": "bullet", "text": "市内租小电驴"}
      ]},
      {"title": "住宿 🏨", "color": "teal", "items": [
        {"type": "bullet", "text": "市区 1200-1800/人"},
        {"type": "bullet", "text": "阳朔西街附近"}
      ]},
      {"title": "预算 💰", "color": "orange", "items": [
        {"type": "bullet", "text": "3天约 900-1200"},
        {"type": "bullet", "text": "门票+竹筏约 400"}
      ]}
    ]},
    {"type": "callout", "text": "🌸 最佳季节：9-10月秋高气爽；4-6月雨季漓江最壮观", "align": "center"}
  ]
}
```

### ✅ 知识整理与对比示例（带框图、表格和箭头）

```json
{
  "items": [
    {"type": "h1", "text": "主题名称"},
    {"type": "divider"},
    {"type": "h2", "text": "一、核心结论", "id": "section1", "color": "blue"},
    {"type": "box", "text": "最重要的结论或定义", "id": "conc1", "backgroundStyle": "solid", "backgroundColor": "#e3f2fd"},
    {"type": "bullet", "text": "支撑要点 1"},
    {"type": "arrow", "from": "conc1", "to": "conc2", "label": "推导出"},
    {"type": "divider"},
    {"type": "h2", "text": "二", "text": "二、方案对比表", "color": "purple"},
    {"type": "table", "tableRows": 3, "tableCols": 3, "tableData": [
      ["维度", "方案 A", "方案 B"],
      ["成本", "低", "高"],
      ["复杂度", "中", "低"]
    ], "backgroundStyle": "solid", "backgroundColor": "#ffffff", "borderStyle": "solid", "borderColor": "purple", "borderWidth": 1},
    {"type": "divider"},
    {"type": "h2", "text": "三、对比分析", "color": "orange"},
    {"type": "columns", "card": true, "columns": [
      {"title": "方案 A", "id": "conc2", "color": "blue", "items": [
        {"type": "bullet", "text": "优点"},
        {"type": "box", "text": "适用场景", "color": "blue", "backgroundStyle": "grid", "backgroundColor": "#e3f2fd"}
      ]},
      {"title": "方案 B", "id": "col-b", "color": "teal", "items": [
        {"type": "bullet", "text": "优点"},
        {"type": "box", "text": "适用场景", "color": "teal", "backgroundStyle": "slash", "backgroundColor": "#e0f2f1"}
      ]}
    ]},
    {"type": "callout", "text": "核心总结", "align": "center"}
  ]
}
```

### 元素类型速查

| 类型 | 说明 | 常用属性 |
|------|------|---------|
| h1 | 大标题（全宽下划线） | text, id, **fontFamily** |
| **hero** | **信息图顶部封面区** | **title, subtitle, kicker, badges[], color, backgroundColor** |
| **card_grid** | **等宽知识卡片网格** | **title, columns(2-4), cards[{icon,title,text,color,id}]** |
| **process** | **横向步骤卡与自动箭头** | **title, steps[{number,title,text,color,id}], columns(2-5)** |
| **feature_panel** | **标题 + 左卡片栈 + 右媒体大面板** | **number, title, left.items[], right{src,title,placeholder}** |
| **panel** | **递归自由布局容器** | **layout(row/column/grid), children(panel/card/media/text), ratios, padding, gap** |
| **card / media / text** | `panel` 的子元素 | card: icon/title/text；media: src/title/placeholder；text: text/size |
| h2 | 次级标题 | text, id, **color**, **size**(sm/md/lg/xl), **fontFamily** |
| bullet | 圆点要点 | text, id, **color**, **size**, indent(0/1/2), **fontFamily** |
| p | 普通段落 | text, color, size, **fontFamily** |
| **highlight** | 荧光笔高亮条 | text, **color**(yellow/green/pink/blue/orange/purple), size, **fontFamily** |
| box | 矩形圆角框住关键内容 | text, id, color, **fontFamily**, **backgroundStyle**(none/solid/grid/slash), **backgroundColor**(hex), **borderStyle**(solid/dashed/dotted/none), **borderColor**, **borderWidth**(px) (默认带 rx=8 优雅圆角) |
| callout | 椭圆圈住（核心总结） | text, id, align(left/center), color, **fontFamily**, **backgroundStyle**, **backgroundColor**, **borderStyle**, **borderColor**, **borderWidth** |
| note | 各种背景和边框的便利贴 | text, side(left/right/center), **fontFamily**, **backgroundStyle**, **backgroundColor**, **borderStyle**, **borderColor**, **borderWidth** (文本上下左右居中显示) |
| **table** | **🆕 二维表格** | **tableRows**(行数), **tableCols**(列数), **tableData**(二维嵌套数组), **fontFamily**, **backgroundStyle**, **backgroundColor**, **borderStyle**, **borderColor**, **borderWidth** |
| **image** | 图片（自动下载 HTTP URL） | **src**(URL或空串), **caption**, width(px,默认300), align, id |
| arrow | 箭头连接线 | from, to, label |
| divider | 水平虚线分隔 | — |
| columns | 多列卡片 | card(true), columns 数组 |
| spacer | 额外间距 | height(px) |

**颜色值**（color 属性）：`ink`(黑) `accent`/`green`(绿) `blue`(蓝) `red`(红) `orange`(橙) `purple`(紫) `pink`(粉) `teal`(青) `gray`；或直接用 `#hexcode`

**字体（支持单独指定，不是统一死字体）**：
- 工具参数 `font_family`：整篇默认字体。用户说「用娃娃体/马善政/行楷」时**必须传入**，不要声称不支持。
- 元素属性 `fontFamily`：单个文字块覆盖默认。
- 常用别名：`娃娃体`→`Wawati SC`，`马善政`→`Ma Shan Zheng`，`行楷`→`STXingkai`，`楷体`→`Kaiti SC`；也可直接写系统字体族名。
- 未指定时：中文默认 `Ma Shan Zheng`，英文默认 `Caveat`（前端已打包，不依赖系统安装）。
- 注意：`Wawati SC` 等系统字体需本机已安装；未安装时会按手写 fallback 栈回退。

**columns 列对象**：title, id, color, items（支持 box/callout/bullet 子元素）

### ⚠️ 禁止的错误模式

❌ **纯 h2+bullet 列表**：没有 hero/card_grid/process 等分区结构 → 效果等于普通笔记
❌ **视觉类笔记永远空图**：旅游/美食/生活类笔记应优先用 generate_image 生成 1-2 张配图，失败时才用空占位
❌ **不加 divider**：内容连成一大块
❌ **columns 不加 card:true**：列内容无边框
❌ **颜色单调**：所有 h2 都用默认绿色，不根据主题选色

### ✅ 视觉丰富的布局原则

1. **旅游/生活类** = hero + image 配图 + note 便利贴 + card_grid 实用信息 + callout 总结
2. **知识整理类** = hero + card_grid(核心概念) + process(逻辑连接) + table/columns(对比) + callout
3. **每个 highlight 颜色要不同**，体现层次感
4. **图片宽度建议 260-360px**，align center 或 right
5. **节与节之间** 必须加 divider
6. **结尾** 必须用 callout 椭圆圈住核心总结
