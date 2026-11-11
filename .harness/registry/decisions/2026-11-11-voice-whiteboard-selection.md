# 语音伙伴边讲边画：方案评估

- 日期：2026-11-11
- 阶段：DESIGN
- 状态：proposed；仅调研和源码核查，未安装、接入或实机验证

## 背景与需求

用户希望语音机器人伙伴一边讲解，一边在白板上画示意图；比较 agent-whiteboard、Excalidraw 流式方案和 Lousa。此次是选型咨询，不代表已授权实施或接受最终选型。

## 建议

正式产品优先评估内嵌 `@excalidraw/excalidraw` React 组件，并在现有语音执行链旁增加分段讲解与绘图同步控制。Lousa 适合快速验证逐笔绘图体验；agent-whiteboard 适合公式、图表、分步教学展示，暂不推荐作为可编辑白板的默认底座。

### 候选能力与边界

- Excalidraw：React API 提供 updateScene、读取场景、视口控制等；官方 MCP App 提供流式手绘、镜头及全屏编辑。SDK 的场景更新本身不能等同于逐笔动画，也不能等同于语音同步。SDK 与官方 MCP App 仓库标示 MIT。
- 官方 MCP App 源码通过 `ontoolinputpartial`/`ontoolinput` 接收生成中的参数，解析部分元素并更新展示。需要宿主实现 MCP Apps 资源与界面桥及参数事件转发，普通 MCP 工具结果接入不能保证复现效果。本仓相关字面量检索未发现宿主实现，尚未全面证明缺失，实施前需专项确认。
- Lousa：MCP + 本地网页；场景含框、箭头、文字等，Rough.js 逐笔绘制；update_board 替换场景并只动画变化元素；get_selection 支持读取用户选择。它是场景更新后的动画，不应直接声称与 TTS 同步或逐 token 绘图。默认白板 12 小时滑动过期，需显式持久策略。仓库标示 AGPL-3.0，正式集成前应核对分发方式和许可证要求。
- agent-whiteboard（本次按 bobpuley/agent-whiteboard 评估；另有同名项目）：Mermaid/SVG/HTML/KaTeX/Vega-Lite、step-frames、等待与点击、历史快照；README 明确不是供人直接编辑的协作画布。仓库标示 PolyForm Noncommercial，README 说明商业使用另行协商。

## 拟议最小架构

1. 同一前台语音伙伴生成短讲解段与相应图形增量；不为每一笔调用模型或工具。
2. 使用稳定元素 ID 与精简图形描述，由本地适配层展开为 Excalidraw 场景；保留用户已修改内容，避免全图替换与布局跳动。
3. 每段先准备布局和音频；播放实际开始时启动对应元素揭示/动画，高亮当前对象。下一段须等当前音频与绘图均完成；语音播完依赖真实播放回执，不能用合成结束或估算定时器代替。
4. 首版做按短句/语义段同步；有供应商时间戳证据后再评估词级同步。SDK 逐笔效果需要专门实现或在核对许可后适配官方 MCP App 的 SVG 动画逻辑。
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
- https://github.com/bobpuley/agent-whiteboard

## 本次变更范围

仅此评估、backlog 与决策索引；运行代码、版本、Sprint 和 features 状态不变。推荐不是已落实决策，后续按用户选择进入实施规划。
