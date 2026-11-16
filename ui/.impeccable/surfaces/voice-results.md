---
version: 2
slug: "voice-results"
primary_target: "ui/src/components/companion/VoiceResultWindow.tsx"
related_targets: ["ui/src/components/companion/InteractiveResult.tsx", "ui/src/components/companion/VoiceResultCards.tsx", "ui/src/components/companion/voiceResults.css", "ui/src/components/companion/CompanionVoiceHistory.tsx", "ui/src/components/companion/CompanionBubble.tsx", "ui/src/lib/voice/results.ts", "sidecar/tlb_agent/presentations/assets/presentation.css", "sidecar/tlb_agent/presentations/assets/templates.json", "sidecar/tlb_agent/presentations/assets/runtime.js"]
---

# 语音对话结果

Read 为主，交互探索与历史找回为 Operate。面向正在与机器人交谈、需要查看完整长文、操作生成页面或重新打开旧结果的桌面用户：声音简短，完整结果留在可独立查看的窗口。入口为 `companion.html?surface=voice-results`，原回复下的卡片、对话段的“结果”汇总及气泡中的“查看”入口均可打开具体结果。

这是既有 Tauri/React UI 的普通增量，保留现有结果窗口与应用主题；没有新视觉世界、概念种子、批准效果图、QUALITY BAR 或独立方向契约。产品范围见 `docs/design/2026-11-12-voice-result-presentations.md` 与 `docs/design/2026-11-16-presentation-runtime-phase2.md`。此文件记录局部实现与证据，功能完成状态唯一权威仍为 `.harness/state/features.json`。

## 当前实现与状态

- 共用结果引用包含 `markdown`、`presentation`、`url` 三种类型。卡片绑定来源对话段、轮次和固定 `result_id:revision`；打开某个修订，不以当前项目同名文件或最新内容代替。持久结果与窗口生命周期分离；完整原生重启恢复仍待验收。
- Markdown 在现有正文区显示；生成交互页由同一窗口内的 `InteractiveResult` 承载；URL 结果显示摘要、受管打开与系统浏览器打开入口，以及链接恢复的边界说明。URL 限 HTTP(S)、不含用户名/密码，系统打开入口在地址无效时禁用。外站不是生成页的权限域，也不承诺历史网页镜像或离线内容。
- 顶部为窗口标题栏：图标、文档标题、版本/保存状态和右侧操作菜单。来源对话、复制 Markdown、导出、切换结果、删除收在菜单里；点击外部或 Esc 可关闭。菜单按钮、链接等控件不触发窗口拖动。拖动和双击放大沿用 Host 窗口 API，浏览器截图不验证原生行为。
- 复制取存储的 Markdown；原生导出按结果类型分支：Markdown 为 `.md`，presentation 为展示包归档 ZIP，URL 仍沿用既有文本导出。展示包归档需要宿主运行时，不等于可独立托管的网站。Markdown 只有正文首个标题与窗口标题相同时才省略该行显示；存储、复制与导出原文保持不变。
- 来源视图只读历史，明确提示“不会开麦或恢复执行”；正文与来源分别读取，来源失败保留已读正文和可辨认提示。历史打开不应启动麦克风、播放声音或重新执行原任务。
- 手动选择旧结果后停止自动跟随；后来的自动结果显示“新的文档已就绪”提示，用户点击后再切换。提示位于标题栏下，不是底部恢复栏。
- 删除在菜单中单独确认，作用于该文档全部版本；删除中禁用相应操作，已删除结果仍有可辨认状态。正文加载、读取失败/重试、来源暂不可读、复制与导出反馈分别呈现。
- 第一阶段 Markdown 与第二阶段完整结果能力仍为 experimental；本轮 P01 通用契约/模板为 implemented，P02–P07 为 experimental，相关 `passes` 仍为 false，不能从新增源码或本简报推断完整验收通过。第三阶段 Excalidraw 白板与同步讲解仍为 planned。

## 视觉与布局

沿用 `--ink-background`、`--ink-on-surface`、`--ink-on-surface-variant`、`--ink-outline-variant`、`--ink-outline`、`--ink-surface`、`--ink-surface-container`、`--ink-surface-container-low`、`--ink-primary` 与 `--ink-error`。继承应用字体与浅色/深色主题，不新增字体、调色板或随产品交付的栅格资产。

窗口主体靠留白、字重和细分隔线组织；弹出菜单单独使用边框与阴影，正文不再包进标题面板、整排工具栏和底栏。标题栏高 44px，macOS 左侧留 84px 给系统交通灯；标题为 13px/600，版本元信息为 11.5px。标题过长时省略，操作菜单始终独立保留。

正文独立滚动。Markdown 最大宽度 70ch，字号 14.5px、行高 1.75，桌面内边距 24px 32px 64px；标题按层级和段间距组织长文。表格以横向分隔线扫读，表格和代码块可横向滚动，长文字可换行。链接使用主题主色与下划线，键盘焦点为主题主色轮廓；减少动态效果偏好下关闭平滑滚动。

结果数量大于一条才显示侧栏（212px）；800px 以下收窄为 168px，并缩减正文内边距；660px 以下隐藏侧栏与标题栏版本元信息，结果切换仍在菜单中。当前没有窄窗原生选择器。已检查 1280×850 与 640×700 的交互页；这属于桌面窗口适配，不代表移动端交付。

结果卡片保留细边框、轻微圆角、标题/版本与两行摘要；本轮交互页没有另造卡片体系。

## 生成页面的通用规范

页面采用随运行时提供的通用模板、样式和 SDK，领域内容由结果包中的 adapter 生成。新展示包不内置或隐式共享数学、3D、CAD 等领域库或应用中的 Three 实例；任务需要时按需获取依赖并适配，不把本次抛物线示例变成产品内置模板或视觉规范。应用既有机器人继续使用 Three.js/R3F，本轮未删除该依赖。

| 模板 | 已有结构与适用方式 |
| --- | --- |
| `document` | 70ch 居中长文，标题、摘要与内容区。 |
| `explain` | 问题说明后并排展示舞台与控件；控件列 180–240px，列间距 24px。720px 以下改为单列、间距 16px，控件在舞台之后随正文滚动。 |
| `explore` | 纵向组织标题、操作区、舞台与反馈，间距 16px；舞台最小高度 320px。 |

页面基础文字为 system-ui（14.5px/1.75），桌面页面内边距 24px，720px 以下为 16px。按钮与输入沿用轻边框、7px 圆角、主题色焦点与禁用反馈；控件应有标签，可变数值采用等宽数字。图片、SVG、canvas 有宽度约束，表格/代码可滚动，减少动态效果偏好会关闭模板动画与过渡。

Host 将现有主题映射到 `--presentation-background/foreground/muted/surface/border/primary/error`，并监听主题变化。页面控件和外围背景应使用这些语义变量；领域画布可保留表达内容所需的颜色。此次深色截图中的白色坐标平面是内容区域，外围标题、参数与恢复按钮保持可读，不据此要求把所有领域图形反色。

**固定版本规则：** 历史入口始终指向当时保存的修订，初始结果与后续探索状态分别表达。

**阅读位置规则：** 用户主动查看旧结果后，新结果先提示再切换。

**继承主题规则：** 模板映射应用主题，局部文档与领域舞台的排版不升级为全局设计规范。

## 交互状态与失败恢复

- 展示区有加载、就绪、失败三种可读状态。就绪后显示回到初始状态；有已存 checkpoint 时另外显示恢复探索状态。两者通过 adapter 的显式 restore 契约执行，不能把恢复历史描述为重跑原任务。
- 用户改动通过状态消息上报，界面说明探索状态自动保存；状态与动作有序列和回执。SDK 提供注册、ready、serialize、restore、changed 及取消/销毁等生命周期入口，具体领域动作由包定义。
- iframe 采用 `sandbox="allow-scripts"` 与 Blob 文档，禁止相机、麦克风、定位、支付及剪贴板访问。实例使用消息通道，关闭/切换时清理计时器、通道、Blob 与 lease；隐藏后暂停并释放当前实例，再次显示时重新取得实例。隐藏时如有 200ms 防抖尚未发送的 checkpoint，先尝试上报最后状态，再关闭 lease，避免最后一次拖动因清理计时器而丢失。此处记录代码结构，完整平台隔离结论受下方证据范围限制。
- 失败保留简短状态、错误说明和重试入口；超时也有明确反馈。重试创建新实例，旧实例清理，不以“已保存”代替“可交互”的就绪回执。正文读取失败与生成页初始化失败各自有重试入口。
- Markdown 支持 GFM 标题、列表、表格与代码，跳过原始 HTML。远程图片显示为需要点击的链接，未附资源显示说明，重开旧结果不静默加载远程图片；普通外链也经明确点击打开。

## 证据与边界

本次核对了结果窗口、交互组件、共享类型及上述 CSS、模板与 runtime 源码，并逐张查看以下五张截图和 `output/playwright/presentation-ui/receipt.json`。该浏览器夹具使用实际 React 组件和真实内容服务，原生 IPC 为模拟；交互内容为验收示例，不是真实语音 Agent 自主生成的证据。

- `output/playwright/presentation-ui/desktop.png`：1280×850，当前标题栏、恢复状态行、领域舞台与右侧控件。
- `output/playwright/presentation-ui/compact.png`：640×700，标题栏保留、版本元信息隐藏，模板单列布局；控件在舞台后，通过纵向滚动访问。receipt 记录无横向溢出。
- `output/playwright/presentation-ui/restored.png`：恢复后参数和曲线对应；receipt 记录用户输入已保存与显式恢复成功。截图本身不证明完整应用重启恢复。
- `output/playwright/presentation-ui/dark.png`：深色主题的标题、状态、按钮与参数可读，坐标平面保留白底。
- `output/playwright/presentation-ui/failure.png`：交互内容暂不可用、错误说明和重试。该图未包含标题栏，不能用它断言完整失败窗口的标题栏观感；当前源码的标题栏在失败分支之外无条件渲染。receipt 记录重试恢复成功及无页面错误。

fresh finish reviewer 的 disposition 为 `SHIP`，仅在上述浏览器范围内没有需要修复的实质问题。另有隔离 macOS Tauri 探针通过父 DOM 访问被阻止、子页无 Tauri、子页自导航仍留在 Blob 的检查；该探针不是完整产品窗口、完整安全矩阵或 Windows 验收。本次文档复核不扩大这些结论。

上述视觉检查之后补充了隐藏前发送最后 checkpoint 的非视觉生命周期修复，39 项前端测试通过；该补充不改变既有截图和视觉 review 的适用范围，也不增加原生重启验收结论。

第一阶段已有六态 Chromium 证据位于 `output/playwright/voice-results/`，属于此前合成内容/模拟原生 IPC 的检查；本次没有把旧截图当作当前布局截图。真实供应商与麦克风、主 Agent 完整动态选库与第二个领域库、完整原生窗口/导出/受管外站、Windows 和完整应用重启/离线恢复均不能由本次浏览器检查代替，相关 `passes` 保持待独立验收。

旧简报中的工具栏/底栏、76ch 与 15px/1.85 正文、220/172px 侧栏及窄窗选择器已随当前源码更正。全局 `DESIGN.md`、`PRODUCT.md`、设计 sidecar 与既有浏览器 brief 保留；既有浏览器语境漂移不在本次范围内修复，也不作为本结果窗口的视觉规则。
