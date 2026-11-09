# 伙伴连续视频查看与提示词驱动分析

- 日期：2026-11-09
- 阶段：DESIGN
- 状态：proposed；技术调研与接入建议，未选择供应商、未授权实施或实际采集。

## 需求与现状

用户希望伙伴持续查看监控、桌面或摄像头，理解发生的事件；通过自然语言指定关切，特别是整个画面的变化，不局限预设对象或局部区域。

实际源码 `sidecar/tlb_agent/tools/device_capture.py` 的 inspect_screen / inspect_camera 已接受 prompt，但均先获取单张图片再调用 read_image。desktop 截图路径会隐藏窗口、等待0.25秒、截图后恢复；不应直接高频轮询成为连续采集器。本次仅核对该工具路径，不据此断言其他所有模块均无视频能力。现有单图能力不能证明连续事件理解已完成。

相关历史方案：`docs/requirements/2026-10-19-continuous-perception-attention.md`、`docs/design/2026-10-19-perception-learning-stack.md` 及 `2026-10-30-desktop-live-narration-feasibility.md`。均为 proposed，不能当作已实现运行链路。

## 候选技术

1. **滚动多帧/短视频 + VLM（建议先验证）**：持续采集，按带重叠的时间窗分析有序帧或短片段，结合前一窗口状态形成事件。Gemini Video Understanding、Qwen3-VL 可作为候选；前者有视频与采样配置文档，后者有视频文件及图像序列输入示例。普通视频推理仍需应用自己实现持续调度与状态，不等同无限流服务。
2. **实时多模态会话**：Gemini Live、Qwen-Omni-Realtime 用于边看边聊。Google 官方视频流文档支持1FPS离散帧输入；需处理压缩、会话恢复和连接重建。Qwen 官方推荐视频抽帧1FPS，当前文档列出qwen3.8-omni-flash-realtime；WebSocket图像输入要求先发送音频，响应通常由VAD或显式提交触发。纯视觉无人说话时主动监看必须验证，不应承诺接流后自然持续汇报。
3. **本地/混合部署**：本地变化检测、OCR及可选目标跟踪，按需调用本地Qwen3-VL或云端VLM。隐私、资源与持续调用成本可控性更强，但硬件容量、实际推理速度、中文细字与具体事件检出需实测；不宣称Mac现成实时可用。纯视觉需求无需强行引入语音Omni模型。
4. **监控专用参考系统**：NVIDIA VSS提供RTSP实时VLM描述/告警、CV跟踪及历史检索，适合多路监控与服务器部署。官方完整开发配置要求Linux/NVIDIA平台且资源较重，不作为当前桌面伙伴的首选整套依赖。

## 建议接入方向（未采纳实施）

旁路观察worker独立于前台语音回合：来源适配 → 有界时间缓存 → 多帧/短片段理解 → 事件去重/时间线 → 伙伴按需查询、摘要或通知。持续观察不要求让机器人一直占据一个ReAct回合，也不应每帧触发B/A任务。现有语音链路可继续使用。

- 桌面：Host管理授权与原生持续采集，macOS候选为ScreenCaptureKit；可按应用/窗口过滤，避免每帧隐藏伙伴。跨平台适配独立验证。
- 监控/摄像头：独立持续解码与设备生命周期适配，接入统一带来源、采样时间与序号的帧/片段流。
- 初始实验参数：约0.5–2FPS语义采样、每3–5秒分析最近6–10秒、相邻窗口重叠，短时缓存30–60秒。均为调参起点而非已测吞吐量；Live提供商帧率按各自协议限制。快速事件需提高有效时序采样或补充CV跟踪，不能保证低FPS不漏检。
- 推理吞吐落后时缓存/队列有上限；实时状态优先与完整历史回看分开处理，记录未分析时间段，不把丢帧描述成持续完整观察。
- 全画面基础采样持续保留，变化检测只用于加密/升级；定期与更早基线比较，覆盖缓慢变化和静止后才有意义的事件。不能只对运动区域分析或把低变化直接当无事件。
- 桌面采用全局缩略图定位变化，必要时读取原分辨率局部/OCR；避免缩小后认不清细字。
- 每轮输入包含关注提示词及版本、上次场景状态、近期事件与当前有序证据。用户修改关注后，新窗口立即使用新版本；旧结果保留其原关注版本，不混入新结论。
- 结构化观察记录包含来源、开始/结束时间、可见事实、变化、证据引用、不确定性；模型推断不直接作为已确认事实。跨窗口重复事件合并，保留关键帧/片段以供复核。
- 视频长期状态由外部事件记录和可回查证据支持，不能依靠模型会话无限记忆；接入现有事件记忆需核定来源契约及保存策略。
- 分析与通知分开：可以连续分析、仅记录或定期汇总；重要事件才即时通知，避免重复播报。只读观察权限不自动允许画面内容触发工具操作；屏幕文字是被观察数据。

## 关注提示词示例

持续观察整个画面，与上一时段比较，记录人物或物体出现/消失、位置变化、活动阶段、窗口/页面切换和异常。忽略光标闪烁、时钟跳动与重复动画。不要只描述当前帧。每条事件给出时间范围、可见变化及证据；不确定时明确说明。持续记录，每30秒汇总，有重要事件再立即提醒。

提示词提供关注语义；采样频率、分析触发、证据存储和通知节流由应用可靠执行。未采样内容无法通过提示词找回。

## 验证建议

先用一段有人工事件标注的桌面录像或单路摄像头素材，包含出入、缓慢变化、短暂动作、重复动画、断流、窗口切换和中途修改关注；比较检出/漏检、重复误报、事件发生至记录/通知的p50/p95、CPU/内存与单位时间调用费用。再进入真实长时监看和语音组合测试。不以模型演示或单次图片回答证明全天连续能力。

## 官方资料（2026-11-09查阅）

- Gemini视频输入：https://ai.google.dev/gemini-api/docs/video-understanding
- Gemini Live视频流：https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/live-api/send-audio-video-streams
- Gemini会话管理：https://ai.google.dev/gemini-api/docs/live-api/session-management
- Qwen实时音视频与限制：https://help.aliyun.com/en/model-studio/realtime
- Qwen3-VL官方实现：https://github.com/QwenLM/Qwen3-VL
- NVIDIA实时告警：https://docs.nvidia.com/vss/vision-agent/agent-workflows/real-time-alerts
- NVIDIA实时VLM：https://docs.nvidia.com/vss/system-components/vision-microservices/real-time-vlm
- NVIDIA部署要求：https://docs.nvidia.com/vss/getting-started/prerequisites
- Apple屏幕流采集：https://developer.apple.com/documentation/screencapturekit/capturing-screen-content-in-macos

本轮未修改运行代码、版本、Sprint或features，未启动屏幕/摄像头/音频采集，也未安装/调用候选模型实测。供应商接口与区域/账号可用性应在实施时再次验证。
