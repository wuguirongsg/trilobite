---
name: Video
version: "2.2.0"
description: "当用户想要创建、生成或制作视频内容时启用。触发词：视频、做视频、视频讲解、教学视频、演示视频、产品视频、视频脚本、文字动画、幻灯片视频、video、create video、make a video、video script、explainer video、product demo video。指导 Agent 使用 generate_video_script 工具生成程序化视频，如果系统安装了 ffmpeg 会自动渲染为 MP4。"
---

# 视频脚本生成

你具备帮助用户创建**程序化视频**的能力。Agent 设计帧序列（文字、图表、动画），工具自动生成浏览器可预览的 HTML 幻灯片，**如果系统安装了 ffmpeg 还会自动渲染为 MP4 视频文件**，可直接在笔记中播放。

## 何时使用

- 用户说"帮我做个视频"、"生成教学视频"、"做一段讲解视频"
- 用户需要"产品演示视频"、"数据报告视频"
- 用户要求"文字动画"、"幻灯片式视频"

## 何时不使用

- 用户要求真实拍摄画面、人物出镜、B-roll → 说明当前限制，建议使用图文笔记
- 用户要求 AI 生成影像（如 Runway/Sora 风格）→ 说明当前没有此类工具

## 双模式说明

视频引擎支持**两种模式并存**，自动检测：

| 模式 | 触发条件 | 特点 |
|------|----------|------|
| **轻量模式（v1）** | 不提供 `design` 字段 | 经典硬切幻灯片，深色背景，稳定可靠 |
| **高级模式（v2）** | 任意 frame 提供 `design` 字段 | Anime.js 动画 + 4 套主题 + 自动 stagger 入场 |

**推荐策略**：
- 简单快速视频（<10 帧）→ 用轻量模式（不写 design）
- 教学/品牌感视频 → 用高级模式（加 design 选主题）

> `generate_video_script` 由 media 工具包挂载。若未加载，先调用 `load_tool_pack("media")`；若调用失败提示未知工具，请在请求中明确提到视频。

## 工具使用

使用 `generate_video_script` 工具生成视频。

### 参数

- **title**: 视频标题
- **width/height**: 视频尺寸。默认 1080×1920（竖屏 9:16，适合短视频）。教学/演示可选 1920×1080（横屏 16:9）
- **frames**: 帧序列，每帧是一个字典：

#### 通用字段（v1/v2 均支持）

| 字段 | 类型 | 说明 |
|------|------|------|
| `title` | str | 本帧主标题 |
| `subtitle` | str | 副标题 |
| `text` | str | 正文（支持换行和 `**加粗**`） |
| `bullets` | list[str] | 要点列表 |
| `badge` | str | 顶部标签，如"步骤 1"、"概念 A" |
| `divider` | bool | 是否显示分隔线 |
| `duration` | float | 持续时间（秒），默认 3.0 |
| `html` | str | 可选，提供原始 HTML 覆盖默认渲染 |

#### v1 专用字段（向后兼容）

| 字段 | 类型 | 说明 |
|------|------|------|
| `background_color` | str | 背景色，默认 #000000 |
| `text_color` | str | 文字色，默认 #ffffff |
| `transition` | str | 过渡效果，可选 fade/slide/zoom |

#### v2 高级字段

| 字段 | 类型 | 说明 |
|------|------|------|
| `design.theme` | str | 主题：educational-blue / neutral / butter / matcha |
| `design.layout` | str | 布局：center（居中）/ split（左右分栏）/ cover（全屏叠加） |
| `design.card` | bool | 是否用卡片包裹内容，默认 false |

### 输出

工具会生成以下文件（保存到 vault `.inknote/video-scripts/`）：
- `preview.html` — 浏览器可预览的交互式幻灯片
- `script.json` — 结构化脚本数据
- `video.mp4` — **MP4 视频文件（需要系统安装 ffmpeg）**

返回的 `markdown_snippet` 包含可直接嵌入笔记的 `<video>` 标签。

### 帧设计原则

1. **每帧只讲一个点**：不要在一帧里塞太多内容
2. **控制总时长**：教学视频建议 30-120 秒（10-30 帧）
3. **视觉节奏**：交替使用"标题帧"和"内容帧"
4. **首帧和尾帧**：
   - 首帧：大标题 + 副标题，持续 4-5 秒
   - 尾帧：总结/Call to Action，持续 4-5 秒

## 主题选择指南

| 主题 | 风格 | 适用场景 |
|------|------|----------|
| `educational-blue` | 深蓝渐变，专业感 | 教学、知识讲解、技术分享（默认） |
| `neutral` | 白灰极简，商务感 | 产品演示、数据报告、通用场景 |
| `butter` | 暖黄奶油，温馨感 | 生活、人文、故事类内容 |
| `matcha` | 抹茶绿，清新感 | 自然、健康、环保类内容 |

## 典型示例

### 教学视频 v2（初中物理杠杆原理）

```python
generate_video_script(
    title="杠杆原理 · 初中物理",
    width=1080, height=1920,
    frames=[
        {
            "title": "杠杆原理",
            "subtitle": "初中物理 · 力学基础",
            "duration": 4,
            "design": {"theme": "educational-blue", "layout": "center"}
        },
        {
            "badge": "概念",
            "title": "什么是杠杆？",
            "text": "一根硬棒，在力的作用下能绕固定点转动",
            "duration": 5,
            "design": {"theme": "educational-blue"}
        },
        {
            "badge": "五要素",
            "title": "杠杆的五要素",
            "bullets": [
                "支点 — 绕其转动的固定点",
                "动力 — 使杠杆转动的力",
                "阻力 — 阻碍杠杆转动的力",
                "动力臂 — 支点到动力作用线的距离",
                "阻力臂 — 支点到阻力作用线的距离"
            ],
            "duration": 8,
            "design": {"theme": "educational-blue", "card": True}
        },
        {
            "badge": "公式",
            "title": "杠杆平衡条件",
            "text": "**动力 × 动力臂 = 阻力 × 阻力臂**\n即 F₁ × L₁ = F₂ × L₂",
            "duration": 6,
            "design": {"theme": "educational-blue"}
        },
        {
            "badge": "实例",
            "title": "生活中的杠杆",
            "bullets": [
                "省力杠杆：羊角锤、起子",
                "费力杠杆：镊子、钓鱼竿",
                "等臂杠杆：天平、跷跷板"
            ],
            "duration": 7,
            "design": {"theme": "educational-blue"}
        },
        {
            "title": "掌握了吗？",
            "subtitle": "试着找出身边的杠杆吧",
            "duration": 4,
            "design": {"theme": "educational-blue"}
        },
    ]
)
```

### 轻量模式 v1（向后兼容，不写 design）

```python
generate_video_script(
    title="快速产品更新",
    width=1080, height=1920,
    frames=[
        {"title": "v2.5 更新", "subtitle": "3 个重要改进", "duration": 3, "background_color": "#0f0f23"},
        {"badge": "新功能", "title": "暗黑模式", "text": "支持自动跟随系统主题", "duration": 4},
        {"badge": "优化", "title": "启动速度", "text": "冷启动提升 40%", "duration": 4},
        {"title": "立即体验", "subtitle": "更新到最新版本", "duration": 3},
    ]
)
```

## 嵌入笔记

工具返回的 `markdown_snippet` 会自动包含 `<video>` 标签：

```markdown
## 📹 杠杆原理 · 初中物理

> 程序化视频 · 6 帧 · 36.0 秒

<video controls width="100%" style="max-width:1080px;">
  <source src=".inknote/video-scripts/杠杆原理-初中物理-1234567890/video.mp4" type="video/mp4">
  您的浏览器不支持视频播放，<a href=".inknote/video-scripts/杠杆原理-初中物理-1234567890/preview.html">查看 HTML 预览版</a>
</video>

---
```

## 局限说明

- ✅ 文字动画、幻灯片式呈现、结构化内容分帧
- ✅ 浏览器预览、HTML 导出
- ✅ **ffmpeg 安装后自动渲染 MP4**
- ✅ v2 模式：Anime.js 入场动画 + 4 套主题
- ❌ 真实画面、AI 生成影像、人物出镜

如果系统未安装 ffmpeg，会生成 HTML 预览和 JSON 脚本，但不会有 MP4 文件。用户可手动安装 ffmpeg 后重新生成（macOS: `brew install ffmpeg`，Ubuntu: `apt install ffmpeg`）。
