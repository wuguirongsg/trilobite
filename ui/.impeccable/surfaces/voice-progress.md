---
version: 1
slug: "voice-progress"
primary_target: "ui/src/components/companion/CompanionRobot.tsx"
related_targets: ["ui/src/components/companion/companionVoiceScreen.ts", "ui/src/components/companion/useCompanionVoiceSession.ts", "ui/src/CompanionWindow.tsx", "ui/src/lib/voice/dialogue.ts", "sidecar/tlb_agent/voice/progress.py"]
---

# 机器人工具进度

面向正在与机器人交谈、等待工具执行或交互页面构建的桌面用户：机器人屏幕显示当前真实步骤，较长等待期间定期简短口述进展。它是既有机器人的普通增量，沿用当前源码的造型、颜色和屏幕材质；没有新视觉世界、概念种子或独立效果图。`ui/PRODUCT.md` 的旧浏览器语境不作为此表面的布局依据。全局 PRODUCT/DESIGN、设计 sidecar 与既有 `voice-results` 简报保持原状。

## 当前实现与状态

- 工具进度事件提供步骤编号、公开阶段标签、状态与已用时间。标签来自执行阶段映射，不包含工具参数、源内容、预计完成百分比或虚构剩余时间。
- 机器人通过真实 CanvasTexture 绘制三行：步骤编号、当前阶段、已用秒数；本步失败或完成时，第三行改为明确文字。阶段标签使用既有 LED 强调色，其余文字使用浅色，长标签在屏内收小并限制绘制宽度。
- 通常在语音处于 thinking 且存在进度时替换原思考图形。0.4.89增加明确等待用户的例外：listening且有wait_for_user_response倒计时显示“轮到你了/等待你的回应/还等N秒”，接收回应时显示“正在听你说”；普通聆听、播报、菜单与媒体既有优先级保留，未改机器人几何、配色或外围操作布局。
- 工作台标题下镜像当前阶段标签，并保留机器人入口的 tooltip/aria 文字。源码中的镜像为 10px、最大宽度 160px、单行省略；它补充微型头部屏幕的可读信息，不把小屏幕变成长文本容器。
- Runtime 在已有工具步骤且仍执行、生成或等待时，每隔至少 20 秒无播报间隔提供公开阶段说明；已有语音忙碌时让出播报。生成代码、开始校验和完成分别表达，不能把仍在生成描述为已经校验。
- 等待用户回应时暂停进度播报，10/20秒为真实静默等待时限，不是任务完成时间估算；倒计时由侧车事件更新，用户开始说话后有界等待最终识别结果。
- 播报使用播放完成回执；失败、中断或未知播放结果不叠加重试。轮次失效/取消后的旧进度与播报应被清理，不泄漏到新轮次。

上述显示、节奏与回执路径已有源码和针对性自动检查，新增 runtime/progress 与错误处理仍为 experimental。真实麦克风、供应商和扬声器链路尚待复测；本简报不将其提升为完整语音或展示运行时第二阶段验收通过。功能完成状态唯一权威仍是 `.harness/state/features.json`。

## 视觉与布局

保留浅色机器人外壳、青色侧缘、暗色屏幕与既有高亮阶段文字；继续使用 Canvas 屏幕中的 system-ui 字体，不引入新调色板、字体、图标或产品栅格资产。步骤与时间是辅助信息，当前阶段是视觉重点；失败以文字表达，不只依赖颜色。

本次夹具并列展示实际挂件尺寸（118×144 CSS px）和放大检查尺寸（354×432 CSS px）；窄视口时顺序排列。放大图用于检查屏内排版，不是新增产品窗口尺寸。原尺寸屏中文字仍小，标题下的 DOM 镜像有助于阅读；不得据放大图宣称微型头部文字已经充分可读。

## 证据与边界

逐张检查了以下截图与 `output/playwright/voice-progress/receipt.json`。夹具使用真实 `CompanionRobot` React/WebGL 组件，原生 IPC 和输入进度为模拟；标题区域仅为工作台外观示意，没有加载实际 `CompanionWindow` 的完整标题栏 CSS。

| 证据 | 检查范围 |
| --- | --- |
| `output/playwright/voice-progress/desktop.png` | 900×620 CSS px、2× 输出；步骤、中文阶段、已用时间及实际/放大机器人。 |
| `output/playwright/voice-progress/compact.png` | 440×850 CSS px、2× 输出；两个检查尺寸顺序排列，阶段标签保持在屏内。 |
| `output/playwright/voice-progress/failure.png` | 第三行明确显示“本步失败”，保留当前步骤与阶段。 |
| `output/playwright/voice-progress/english.png` | 较长英文阶段标签的屏内适配；其余中文标签来自该次夹具语言环境，不是完整英文界面验收。 |
| `output/playwright/voice-progress/reduced-motion.png` | 减少动态效果偏好下的截帧外观；静态图不证明动画停止或整个机器人符合该偏好。 |

Receipt 记录无页面错误；一次 detector 检查返回 `[]`。视觉 reviewer 给出 `SHIP`，只表示这组截图范围内未发现需要修复的实质视觉问题。未测量数值对比度，也未验证实际标题栏 10px 文字、160px 截断、完整原生窗口、所有状态切换或真实连续语音。上述限制不能由浏览器截图、模拟输入或自动测试替代。

## 局部维护约束

2026-11-17 0.4.89补充证据：`output/playwright/voice-wait/`内desktop/compact/last-second/receiving/english五态截图，真实组件/模拟输入与IPC，无页面错误；文字屏内适配，保留微型头部需DOM镜像辅助的限制。未把该截图检查当作原生麦克风或供应商验收，设计工具旧路径索引提示已按实际源码核对，未扩大修改全局设计配置。

- 保持机器人现有几何、颜色、聆听/播报图形、菜单和媒体行为；进度仅占用已定义的思考分支。
- 显示真实公开阶段；失败写明失败，未完成写明尚未完成，不绘制估算百分比。
- 更新显示或播报路径时，分别验证屏幕可读性、轮次清理和播放回执；不要把视觉 review 作为真实麦克风/供应商验收。
