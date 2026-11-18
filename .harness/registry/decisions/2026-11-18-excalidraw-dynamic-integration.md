# Excalidraw 动态接入与语音白板

2026-11-18 · DESIGN · proposed。沿用[统一结果运行时](2026-11-16-unified-presentation-runtime.md)的第三阶段。

## 接入方式

在现有 `presentation` 结果窗口里加载一个版本化的 Excalidraw 适配模板。产品维护模板、数据格式和验证样例。Excalidraw、匹配的 React 与 React DOM、CSS、字体和许可证由受管构建器首次按需解析、构建并归档到数据目录。Agent 选择模板和提交场景数据，随后发送场景动作。其他专业库仍可走通用 HTML 展示流程。

Excalidraw 是浏览器内嵌 React 组件。官方安装文档要求挂载容器有实际尺寸，字体默认可能请求 CDN，可设 `EXCALIDRAW_ASSET_PATH` 指向自托管资源。选择并测试一个精确的已发布版本，使用该版本声明的 React peer 依赖。[安装与字体](https://plus.excalidraw.com/docs/sdk/excalidraw/installation) · [React 集成](https://plus.excalidraw.com/docs/sdk/excalidraw/integration)

## 现有能力与改造点

| 层 | 现有实现 | 建议改造 |
| --- | --- | --- |
| 受管构建 | `presentations/builder.py` 以 esbuild 打包脚本，保留依赖锁和许可。`service.py` 仅在 `static-assets` 分支复制声明的包资源 | 让 `browser-bundle` 收集 CSS 输出并写入 HTML，处理 CSS `url()` 及代码读取的包内字体等资源。将 `EXCALIDRAW_ASSET_PATH` 在组件加载前设为当前资源租约下的路径，按锁定版本核对实际目录和字体请求。沿用 opaque Blob iframe 与租约 CSP。先验证 CJK、深浅色、可编辑性、无外网请求和 WebKit |
| 模板和缓存 | 通用 `presentation draft/prepare/validate/commit/show`，产物按内容散列存储 | 增加按需发现的画板模板，由 `load_presentation` 暴露。验证后的 renderer 按模板版本、运行时 ABI、锁定依赖和构建产物散列复用。同一 renderer 可承载多份场景。冷启动准备时沿用语音进度，热启动只加载已有产物和场景 |
| 场景动作 | `presentation act` 检查参数、`expected_state_seq`、操作 ID 和页面回执，SDK 提供 `serialize/restore/changed` | 适配器注册 `apply_scene_patch`、`focus_elements` 等有界 JSON 动作。新增时用固定对象 ID，适配器将简化元素转换并合入现有场景，再调用 `updateScene`。区分持久修改与高亮/取景，区分程序更新和 `onChange` 用户编辑，避免重复写入与回声。依赖版本锁定后再选用当前 beta 的 skeleton API。[场景 API](https://plus.excalidraw.com/docs/sdk/excalidraw/api/props/excalidraw-api) · [元素转换](https://plus.excalidraw.com/docs/sdk/excalidraw/api/excalidraw-element-skeleton) |
| 保存与历史 | 固定 `result_id/revision` 挂在原 `thread_id/turn_id` 上。初始状态来自包 manifest，`state` 事件保存 checkpoint。成功 `act` 回执目前更新内存，未自动写入 checkpoint | 工作态按已确认步骤落盘。结束或中断时将最后已确认场景提交为固定修订，历史指向这份快照。显式继续编辑后另存新修订。先保存元素和必要视口，图片加入后用内容寻址资源引用。通过受限 bootstrap 或租约白名单读取，保持宿主路径不可见 |
| 语音 | `speak_text` 有真实播放器 ACK，展示动作有独立画面回执。`InteractiveResult.tsx` 每 500 ms 拉取命令 | 在语音运行时串起同一步的动作和短语音，绑定当前轮次与活动画板实例。首版按对象或步骤更新，测量每段画面到首音的间隔。更细粒度的笔划动画可放在面板本地，若需要配合词级时间轴，再验证事件通道和播放器是否支持 |

React 和依赖在画板包中加载。留在普通结果窗口中的 Markdown 与互动 HTML 仍经现有入口。画板可使用相同的 `kind=presentation` 加模板元数据，历史卡片显示「白板」，由结果版本锁定 renderer 与场景。无须把 npm 依赖写入产品清单，也无须单独安装 MCP。浏览器帧的剪贴板和外链限制沿用，导出经桌面保存对话框。可在后续增加原生 `.excalidraw` 或 SVG 导出，首次验收可以复用已有结果 ZIP。[导出接口](https://plus.excalidraw.com/docs/sdk/excalidraw/api/utils/export)

## 首版数据与步骤

- `BoardSnapshot` 保存 `schema_version`、`elements`、保留字段的 `app_state` 和可选 `asset_refs`。先支持文本、矩形、圆、线、箭头和可编辑绑定，文件与大型贴图单独接入。现有消息 JSON 有约 128 KiB 限额。小场景先使用现有通道，大场景走独立限额的快照/资源存储，只在消息中回传引用、对象摘要及状态序号。
- `BoardStep` 由稳定 `step_id`、目标 `result_id/revision`、`expected_state_seq`、对象级 `patch` 或 `focus_ids`、短口播组成。工具回执按活动实例和轮次核对。每步先应用动作并确认目标已渲染且状态已保存，再播放对应短句，播放器返回播完后推进。一个步骤可以批量新增若干对象，不按图元或帧反复调用模型。应用异常退出后，原对话应能从已落盘的最后一步收尾，避免历史只剩空场景。
- 用户拖动或编辑时，停止可能覆盖该对象的旧步骤。冲突时读取当前状态再计划。插话、关窗或切换时取消仍在队列的动作和旧语音。已经画到屏幕的步骤保留，回执未知时先核对状态。连续讲解默认自动推进，只有用户明确要求逐步回应才用等待工具。

## 实施切片和验收

1. **动态加载与回看。** 从空缓存用受管构建器生成一个有汉字、节点和带绑定箭头的可编辑样例。原生窗口可拖动节点，退出后断网从原历史打开原版，再继续编辑并保存为新版。记录冷/热启动耗时、包体、字体请求、WebKit 控制台和隔离状态。工程样例与真实 Agent 选择模板分别验证。
2. **步骤同步。** 用一张图完成 10 个动作与短口播，核对渲染、持久化和播放回执。中途插话、关窗和拖动后验证迟到动作不会覆盖当前状态，重启恢复最后已保存的画面，历史固定版仍在。
3. **增强。** 根据第二步测到的时延再做段内笔画动画、贴图素材和原生场景导出。若要重放原讲解，需另存步骤和时间线，原声音频另行决定。

本次以仓库代码和官方接口作设计核对。Excalidraw 没有实际通过受管构建或原生 WebView 验收。运行代码、依赖、功能状态和版本号保持原样。
