# Windows 设置界面字号整体 +1 档（2026-11-13，FIX / implemented）

## 用户反馈

Windows 上「系统设置」界面字体偏小，macOS 上合适；要求把 Windows 上的设置界面字号统一调大一档。

## 根因

`:root` 的 `font-size` 是 `14px`（`ui/src/App.css`），Tailwind 的 rem 字号 token 因此被压小：

| token | 声明 | 实际计算值 |
|---|---|---|
| `text-2xs` | 10px | 10px |
| `text-xs` | 0.75rem | **10.5px** |
| `text-sm` | 0.875rem | **12.25px** |
| `text-base` | 1rem | 14px |
| `text-lg` | 1.125rem | 15.75px |
| `text-xl` | 1.25rem | 17.5px |

设置页大量标签/说明使用 `text-2xs` / `text-xs` / `text-sm`，即 10–12px 区间。同一串中文在 Windows 的微软雅黑下比 macOS 苹方更瘦，因此只有 Windows 显得过小。

## 改动

`ui/src/App.css` 新增 `:root[data-platform="windows"] .settings-page` 一套字号覆盖（+72 行，含注释），紧接既有的 `.agent-conversation` Windows 覆盖之后：

- 作用域锚点是 `SettingsPage` 的唯一根节点 `.settings-page`，覆盖左侧导航 + 全部 Tab 内容；不涉及工作区 / 侧栏 / Agent 对话。
- 档位映射与 `.agent-conversation` 完全一致：10→11、10.5/11→12、12→13、12.25→13、14→15、15.75→17、17.5→19。
- 只改 `font-size` 与「未显式写 `leading-*` 时」的 `line-height`，不动 padding / gap / 图标尺寸。
- `.agent-md`（技能正文预览）同步 14→15、标题 16/14/13→17/15/14。
- 平台判定来自 `ui/index.html` 的内联脚本写入的 `data-platform`，非 Windows 平台解析结果不变。

## 验证（已执行）

1. **构建**：`ui && npm run build` → 版本检查一致、gen:themes 通过、`tsc` 0 错、`vite build` 成功（2m04s，exit 0）。
2. **计算值实测**：取 `ui/dist` 真实构建的 CSS，用 Chromium 渲染最小 DOM，分别以 `data-platform=macos` / `windows` 读取 `getComputedStyle`（`font-size` / `line-height`）：

| token | 设置页（macos） | 设置页（windows） | 设置页外（windows） |
|---|---|---|---|
| `text-2xs` | 10 / 14 | 11 / 15 | 10 / 14 |
| `text-[10px]` | 10 / normal | 11 / normal | 10 / normal |
| `text-xs` | 10.5 / 14 | 12 / 16 | 10.5 / 14 |
| `text-[11px]` | 11 / normal | 12 / normal | 11 / normal |
| `text-[12px]` | 12 / normal | 13 / normal | 12 / normal |
| `text-sm` | 12.25 / 17.5 | 13 / 19 | 12.25 / 17.5 |
| `text-base` | 14 / 21 | 15 / 22 | 14 / 21 |
| `text-lg` | 15.75 / 24.5 | 17 / 26 | 15.75 / 24.5 |
| `text-xl` | 17.5 / 24.5 | 19 / 26 | 17.5 / 24.5 |
| `text-xs leading-relaxed` | 10.5 / 17.06 | 12 / 19.5 | 10.5 / 17.06 |

   结论：Windows 下设置页逐档 +1，作用域外元素完全不变；显式 `leading-*` 的行高按比例自然放大、未被覆盖。

## macOS 回归实测（改动前后对比）

方法：从 `ui/dist` 构建产物里按正则删掉全部 `:root[data-platform="windows"] .settings-page …` 规则
（17 个规则块，删后残留 0 条）作为「改动前」基线，与当前产物在同一 Chromium 里分别以
`data-platform=macos` / `windows` 渲染同样的设置页 DOM，读 `getComputedStyle`：

- **macos：10 项逐字相同，`diff_count = 0`** —— 10 / 10.5 / 12.25 / 14 / 15.75 / 17.5px，技能正文 13px·21.45px，与改动前一致。
- **windows：10 项全部变化，`diff_count = 10`** —— 证明被删掉的正是这批规则，测试不是假阴性。

结论：macOS 渲染结果与改动前完全一致。改动严格限定在 `data-platform="windows"` 之下；
`ui/index.html` 的平台判定只产出 `windows` / `macos` / `linux` 三者，macOS 写入 `macos`。
源码层面也一致：`git diff --numstat HEAD~1 HEAD -- ui/src/App.css` = `72 0`（只新增、未删除或修改任何既有行），
新增的 20 条选择器全部以 `:root[data-platform="windows"] .settings-page` 开头。

## 补充修正：技能正文行高

首轮实现里 `.text-sm:not([class*="leading-"])` 会给 `.agent-md`（技能正文预览）补 19px 行高，
把它自身的 1.65 倍行高压紧（15px 字号配 19px 行高偏挤）。已改为
`.text-sm:not(.agent-md):not([class*="leading-"])`：Windows 下技能正文实测回到 **15px / 24.75px**（保留 1.65），
macOS 仍为 13px / 21.45px 不变。

## 未验证

- **真实 Tauri 原生窗口观感**：纯浏览器打开 `ui/dist` 会因为缺少 Host 停在「Trilobite 准备失败」（`Cannot read properties of undefined (reading 'invoke')`），无法截取真机设置页。需用户重载新包后目视确认：字号是否合适、左侧导航 176px 宽度是否出现换行、各 Tab 卡片是否被挤压。
- 辅助说明文字放大后与背景的对比度未重测（颜色 token 未改动）。

## 回退

删除 `ui/src/App.css` 中 `Windows：设置界面字号整体 +1 档` 注释块即可，其它平台与逻辑均未改动。
