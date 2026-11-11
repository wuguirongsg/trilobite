# 语音伙伴边讲边画：方案评估

- 日期：2026-11-11
- 阶段：DESIGN
- 状态：proposed；仅调研和源码核查，未安装、接入或实机验证

## 背景与需求

用户希望语音机器人伙伴一边讲解，一边在白板上画示意图；比较 choonkeat/agent-whiteboard、Excalidraw 流式方案和 Lousa。此次是选型咨询，不代表已授权实施或接受最终选型。

用户纠正（22:10）：此前误按 bobpuley/agent-whiteboard 评估；此前关于其公式/图表定位和非商业许可证的描述不适用于用户指向的项目。本记录已据此修订。

## 建议

修订建议：针对当前“语音伙伴逐步画示意图”的范围，优先用 choonkeat/agent-whiteboard 验证首版，并适配语音播放和绘图节奏。若范围包含用户直接拖拽修改、复杂节点/连线编辑与长期保存工作区，再优先评估内嵌 `@excalidraw/excalidraw` React 组件。Lousa 仍是声明式图形动画的备选。以上是研究建议，尚未选定或实机对比。

### 候选能力与边界

- Excalidraw：React API 提供 updateScene、读取场景、视口控制等；官方 MCP App 提供流式手绘、镜头及全屏编辑。SDK 的场景更新本身不能等同于逐笔动画，也不能等同于语音同步。SDK 与官方 MCP App 仓库标示 MIT。
- 官方 MCP App 源码通过 `ontoolinputpartial`/`ontoolinput` 接收生成中的参数，解析部分元素并更新展示。需要宿主实现 MCP Apps 资源与界面桥及参数事件转发，普通 MCP 工具结果接入不能保证复现效果。本仓相关字面量检索未发现宿主实现，尚未全面证明缺失，实施前需专项确认。
- Lousa：MCP + 本地网页；场景含框、箭头、文字等，Rough.js 逐笔绘制；update_board 替换场景并只动画变化元素；get_selection 支持读取用户选择。它是场景更新后的动画，不应直接声称与 TTS 同步或逐 token 绘图。默认白板 12 小时滑动过期，需显式持久策略。仓库标示 AGPL-3.0，正式集成前应核对分发方式和许可证要求。
- choonkeat/agent-whiteboard：README 描述为 Turtle graphics 启发的动画白板，Rough.js 手绘风格与按路径长度渐进动画；公开指令包含 moveTo/lineTo、画矩形/圆/椭圆、文字、颜色和 wait。Go 服务提供 stdio/HTTP MCP 与 WebSocket 浏览器界面，工具主要为 draw 与 clear，仓库标示 MIT。
- 其 draw 默认阻塞到观看者通过聊天回复/继续，或五分钟超时。这是等待用户的节奏，不能直接当成动画完成或语音播完回执；直接串行接入 speak_text 会有停顿风险。应拆开绘图提交/绘图完成、播放完成、显式等待用户三种语义，并补取消和轮次失效保护。
- 公开 API 以绘图指令序列为主；复杂图形布局、节点关联编辑、用户拖拽、中文字体、内嵌方式与动画控制接口尚未验证，不能由 README 推断完整支持。除 README 外的源码页面本次抓取失败；未安装/运行，不声称已经验证动画回执或语音同步能力。

## 图形丰富度追问（22:20）

用户指出 agent-whiteboard 图形样式可能偏少。核对 README：公开 16 种指令中有移动、笔状态和控制指令，不能理解为 16 种图形；专用形状仅矩形、圆、椭圆，加线段和文字。可组合折线画菱形、箭头、坐标轴等，但布局、箭头端点和重复对象的维护需模型/适配层承担；这属于基于接口的工程推断，未做成本或成功率实测。公开指令未列出独立箭头/节点绑定、图片、SVG路径或公式渲染，不据此宣称仓库内部绝无扩展能力。

上一版“优先验证choonkeat”建议仅适用于简单图形、快速检验渐进讲解节奏。若以长期通用示意图能力和丰富素材为优先，建议正式画布优先Excalidraw，参考choonkeat的渐进绘制/讲解节奏；无需为了动画从零补齐图形编辑器。Excalidraw官方列出菱形/箭头/自由绘制、箭头绑定、图片与图形库；集成后这些能力暴露给Agent的工具仍需适配。Lousa直接提供菱形、圆柱、连接ID的箭头，流程/架构图表达较高层，但不是通用图形库。语音同步三者均需独立验证。

来源补充：https://github.com/excalidraw/excalidraw#features

## 拟议最小架构

1. 同一前台语音伙伴生成短讲解段与相应图形增量；不为每一笔调用模型或工具。
2. 对模型提供框、箭头、文字、高亮等语义动作，由本地适配层批量展开为候选白板指令，避免模型逐笔调用工具。若选择 Excalidraw，使用稳定元素 ID 保留已修改内容、避免全图替换与布局跳动。
3. 每段先准备布局和音频；播放实际开始时启动对应元素揭示/动画，高亮当前对象。下一段须等当前音频与绘图均完成；语音播完依赖真实播放回执，不能用合成结束或估算定时器代替。
4. 首版做按短句/语义段同步；有供应商时间戳证据后再评估词级同步。若选 Excalidraw，SDK 逐笔效果需要专门实现或在核对许可后适配官方 MCP App 的 SVG 动画逻辑；choonkeat 方案已有渐进动画，但仍须验证暂停/取消和实际绘图完成事件。
5. 用户插话同时取消未来音频与未执行绘图队列，保留已显示内容；继续时从当前场景与轮次重新决定，不能自动重放旧队列。

当前 `sidecar/tlb_agent/voice/routes.py:168` 已有播放确认入口，`voice/speech.py:85` 校验会话、窗口、请求、轮次与音频就绪；仅说明可复用回执与过期轮次保护，不代表已有上述并行播放器或白板工具。

## 后续验证建议（尚未执行）

中文标签与字体、简单流程图/架构图/几何图、10 段讲解、插话、用户修改图形后继续、隐藏重开与保存恢复；分别观察首段延迟、绘图可读性、语音与画面偏移。公式排版单独评估 KaTeX/SVG，不假定普通文本已覆盖。

## 来源

- https://github.com/excalidraw/excalidraw-mcp
- https://raw.githubusercontent.com/excalidraw/excalidraw-mcp/main/src/mcp-app.tsx
- https://plus.excalidraw.com/docs/sdk/excalidraw/api/props/excalidraw-api
- https://github.com/excalidraw/excalidraw/blob/master/LICENSE
- https://github.com/henriquepe/lousa
- https://github.com/choonkeat/agent-whiteboard

## 本次变更范围

仅此评估、backlog 与决策索引；运行代码、版本、Sprint 和 features 状态不变。推荐不是已落实决策，后续按用户选择进入实施规划。
