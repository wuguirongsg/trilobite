---
version: 1
slug: "voice-results"
primary_target: "ui/src/components/companion/VoiceResultWindow.tsx"
related_targets: ["ui/src/components/companion/VoiceResultCards.tsx", "ui/src/components/companion/voiceResults.css", "ui/src/components/companion/CompanionVoiceHistory.tsx", "ui/src/components/companion/CompanionBubble.tsx", "ui/src/lib/voice/results.ts"]
---

# 语音对话结果

Read 为主，历史找回为 Operate。面向正在与机器人交谈、需要查看完整长文或重新打开旧结果的桌面用户：声音简短，完整内容留在可独立收起的结果窗口。入口为 `companion.html?surface=voice-results`，原回复下的卡片、对话段的“结果”汇总及气泡中的“查看”入口均可打开具体结果。

这是既有 Tauri/React UI 的代码增量，沿用现有视觉系统；没有新视觉世界、概念种子、批准效果图、QUALITY BAR 或独立方向契约。产品范围见 `docs/design/2026-11-12-voice-result-presentations.md`；功能完成状态仅以 `.harness/state/features.json` 为准。

## 当前实现

- 第一阶段为结果底座与 Markdown。卡片携带标题、摘要、保存/删除状态和固定 `result_id:revision`，并关联来源对话段与轮次；点击按该修订读取正文，不以当前项目同名文件代替历史版本。保存后的结果与窗口生命周期分离；跨重启恢复仍需原生验收。
- 工具栏显示标题、版本与保存状态，提供来源对话、复制 Markdown、导出、放大和独立收起。收起调用结果窗口的 hide，不是删除文档，也不结束语音。删除单独确认，并明确作用于该文档所有版本；已删除结果保留可辨认状态。
- 来源视图只读历史，明确提示“不会开麦或恢复执行”；打开历史结果不启动麦克风、播放声音或重新执行工具。
- 手动选择旧结果后停止自动跟随；新自动结果进入“新的文档已就绪”提示，保留正在阅读的内容，由用户点击“查看新结果”切换。
- 加载、读取失败/重试、来源暂不可读、复制反馈与删除中均有对应文案。正文读取和来源读取分开，来源失败仍可查看正文。
- 正文支持 GFM 标题、列表、表格与代码；跳过原始 HTML。外部 HTTP(S) 链接由明确点击打开；远程图片显示为链接，不在重开历史时自动加载，未附资源显示说明。

## 视觉与布局

复用 `--ink-background`、`--ink-on-surface`、`--ink-on-surface-variant`、`--ink-outline-variant`、`--ink-surface-container-low`、`--ink-primary` 与错误语义色，保持浅色/深色主题。继承应用字体与现有文档排版，不新增字体或调色板；没有新增随产品交付的栅格资产。

窗口采用紧凑工具栏、结果切换区、独立滚动正文及底部恢复提示。正文约束为 `76ch`，基础字号为 15px、行高 1.85，标题以层级和段间距组织长文；表格与代码块可横向滚动，长标题与正文可换行。按钮使用细边框与轻微圆角，卡片展示标题、版本和两行摘要。可见键盘焦点使用主题主色；减少动态效果偏好下关闭平滑滚动。

宽桌面侧栏为 220px，800px 以下收窄为 172px；660px 以下以工具栏中的原生选择器替代侧栏，并允许操作区换行。已检查 1280×850 与 640×600 的桌面窗口覆盖；小桌面窗口不代表移动端交付。

**固定版本规则：** 历史入口始终指向当时保存的修订。

**阅读位置规则：** 用户主动查看旧结果后，新结果先提示再切换。

**继承主题规则：** 局部文档样式维持现有主题可读性，不把本窗口排版升级为全局规范。

## 证据与边界

已核对上述六个当前源码文件及以下六张实际组件的 Chromium 截图；截图使用合成演示内容和模拟原生 IPC，不是原生窗口或真实语音证据：

- `output/playwright/voice-results/desktop.png`：宽桌面正文、侧栏、工具栏与底部提示。
- `output/playwright/voice-results/compact.png`：640×600 的换行工具栏与结果选择器。
- `output/playwright/voice-results/dark.png`：深色正文、表格、引用和代码。
- `output/playwright/voice-results/source.png`：只读来源与不开麦提示。
- `output/playwright/voice-results/pending.png`：待查看新结果提示，旧正文保持显示。
- `output/playwright/voice-results/history.png`：原机器人回复内的结果卡片与对话段结果计数。

finish reviewer 的 disposition 为 `ship`，在这六张截图及其模拟环境的范围内没有要求修复的实质问题。原生窗口与导出、真实麦克风/供应商调用、完整重启恢复尚未验收；不能据此将第一阶段 feature 的 `passes` 改为 `true`。

第二阶段 HTML 模板、主题/样式和交互规范及外站结果，以及第三阶段 Excalidraw 与讲解仍为 planned。截图正文中的三类方案比较是演示内容，不是这些能力已交付的证据。

全局 `DESIGN.md`、`PRODUCT.md`、设计 sidecar、现有浏览器 brief 均保留；既有浏览器语境漂移不在此次交接中修复，也不作为本结果窗口的视觉规则。
