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

## 用户追补：静态画面不调用云模型（11:07，proposed）

用户明确关注长期观察中绝大部分画面静止，希望仅检测到画面变化时提交模型。建议将默认路线进一步收敛为本地变化检测门控 + qwen3.8-omni-flash按事件分析；此前滚动分析仅在活动时启用，不要求静态时固定周期上传。

1. 本地常驻采集/解码，在降采样图上分块比较相邻帧与较长期基线；绝大多数静态时间只消耗本地采集/检测资源，不产生视频模型请求。首次建立语义基线可调用一次；用户修改关注、定时检查等也可能构成独立触发，不应强行要求像素变化才能重新判断。
2. 桌面优先用ScreenCaptureKit dirtyRects作为重绘线索，再以像素差/区域面积/持续性过滤；dirtyRects不是语义事件。全局面积阈值不能忽略小区域关键变化，例如一行报错。光标、时钟等只对明确非关注区域排除，不自动把所有周期性活动当无意义。
3. 固定机位摄像头采用OpenCV MOG2/KNN背景建模候选，结合降噪、阴影/曝光变化处理、连通区域与短时一致性；移动相机需额外考虑全局运动补偿。FFmpeg scdet适合场景切换辅助，不替代小目标/一般活动检测。
4. 变化触发后提交变化前状态和发生后关键帧，或有前后文的短片段，并附用户关注提示词和最近事件。只上传一张变化后图片不足以稳定解释过程。先给快速观察，再按需要补事件结束摘要，长活动用有界滚动窗口，不能只等画面完全静止。
5. 重复变化在本地合并，去抖/双阈值/活动结束延迟避免逐帧调用；短暂强变化保留候选，不能一概要求连续多帧才认可。单源推理并发和待处理证据有界，合并不能吞掉新事件；明确记录因预算或过载未分析的区间。
6. 定期本地与长期锚点比较以检测缓慢积累，长期基线不能被快速更新吞掉。云端周期抽查作为可选漏检审计，严格变化触发模式可以关闭；不存在同时保证零静态调用与零事件漏检的门控方案。声音、持续时间条件等非视觉事件需要独立触发，不由画面静止推定无事。

参数只可作为实验起点，检测采样频率取决于最短关注事件，不能把低采样频率当作高速动作覆盖保证。节省幅度应测实际上传帧/片段、请求数、总Token和费用，不把事件数或帧数减少比例直接当费用比例。未实测准确率、CPU或节费幅度。

本地门控的官方依据：
- OpenCV背景减除：https://docs.opencv.org/4.12.0/d1/dc5/tutorial_background_subtraction.html
- ScreenCaptureKit变化区域：https://developer.apple.com/documentation/screencapturekit/scstreamframeinfo/dirtyrects
- FFmpeg变化/静止检测：https://www.ffmpeg.org/ffmpeg-filters.html

## 用户追补：本地轻量目标检测（12:05，proposed）

建议考虑YOLO小规格检测器作为摄像头/监控的本地语义筛选层，并结合ByteTrack或BoT-SORT等跟踪器与时间状态。检测器产生类别/位置，跟踪器尝试维持跨帧ID；进入/离开、位移、数量变化、区域停留由时序逻辑生成候选，再交Qwen解释。跟踪ID会受遮挡、漏检、低采样与重连影响，不能直接当真实人物身份或精确事件真值。

推荐摄像头路径：廉价变化检测/背景减除 → 按活动自适应运行YOLO及跟踪 → 事件合并与前后缓存 → 云端分析。目标列表相同不代表没有动作/关系变化。用户关注整个视频时，未识别类别、明显场景变化和低置信但持续变化保留独立兜底路径，不以YOLO无检出作为否决所有上传的硬条件。持续时间触发、长期基线比较及必要本地周期复检独立保留。

桌面路径仍以dirtyRects/分块差分及必要OCR为主，通用物体检测不覆盖文字、报错、按钮状态和网页内容。可按来源选择不同本地检测器，不要求桌面与摄像头统一使用YOLO。

用户自然语言关切中可明确映射的对象/区域/时长可生成本地规则，需校验模型可检测类别与规则有效性；抽象行为、未知事件和上下文意义仍由云端判断。不支持的关注条件不能静默裁掉。常见COCO预训练权重覆盖80类，不等于任意对象或行为检测。

首轮以低规格模型候选进行真实来源基准，比较同阈值/预算下背景减除单独使用与加入YOLO后的误触发、漏检、检测延迟、云调用次数/Token和本地资源，不承诺具体FPS、功耗或节费。推理可活动期加密、静态时暂停高频检测；最低复检频率由最短关注事件确定。尚未选定版本/实现或安装下载。若选用Ultralytics，正式接入前核对所选代码与权重的AGPL/商业许可，不能将YOLO名称视为统一许可。

依据：
- 检测与跟踪：https://docs.ultralytics.com/modes/track/
- COCO预训练类别：https://docs.ultralytics.com/datasets/detect/coco/
- Ultralytics许可说明：https://www.ultralytics.com/license

## 用户追补：其他本地小模型（12:24，proposed）

按职责比较候选，不把逐帧模型视为开箱即用的视频事件理解：

- MobileCLIP2-S0：官方图像编码器11.4M、文本编码器63.4M，可测试图像特征差异与有限场景图文匹配；关切文本向量可缓存。不是OCR/任意问答，中文及细粒度桌面变化需验证，相似度不作为可靠概率或无事件证明。
- PP-PicoDet-XS/S：官方0.70M/1.18M参数，有ONNX及端侧部署示例；适合摄像头对象检测+跟踪，类别受训练集约束。小参数不保证本机更快。
- EfficientDet-Lite0 / SSD MobileNetV2：MediaPipe提供视频/直播与量化模型，SSD更轻但通常准确率更低；与PicoDet/YOLO同素材对照。
- PP-OCRv5_mobile_det + mobile_rec：按需识别桌面变化区域文字，再对齐位置比较文本；OCR误差、滚动和非文字状态变化需独立处理。v5仅为已核实候选，不宣称最新版本。
- DINOv2 ViT-S/14：21M参数的图像/patch特征模型，不支持直接文本提示；区域变化的对照候选，需要自设匹配/阈值，不保证细字检出。
- X3D-XS：PyTorchVideo提供Kinetics-400短片段动作分类，特定动作需求出现时再考虑；非任意异常/桌面理解，首版不需常驻。

优先测试桌面差分+OCR、摄像头背景减除+PicoDet-S或EfficientDet-Lite0+跟踪，MobileCLIP2-S0作为可选特征层。分支按候选事件合并，不强制任何单一特征模型否决全部上传。逐帧检测与语义编码仍须应用管理跨帧状态。中文关切可测试先映射简短英文场景描述，但复杂关系留给云端，不能据此保证图文匹配准确。

测实际runtime/预处理/内存/CPU/时延与漏检，厂商手机/Intel速度不当作本机Mac结果；不一次安装全部模型，未选定权重或runtime。

官方依据：
- MobileCLIP2：https://github.com/apple-aiml-research/ml-mobileclip
- PicoDet：https://github.com/PaddlePaddle/PaddleDetection/tree/release/2.8/configs/picodet
- MediaPipe检测器：https://google-ai-edge.github.io/mediapipe/solutions/object_detection
- PaddleOCR：https://paddlepaddle.github.io/PaddleOCR/main/en/quick_start.html
- DINOv2：https://github.com/facebookresearch/dinov2
- X3D：https://pytorch.org/hub/facebookresearch_pytorchvideo_x3d/

本轮未修改运行代码、版本、Sprint或features，未启动屏幕/摄像头/音频采集，也未安装/调用候选模型实测。供应商接口与区域/账号可用性应在实施时再次验证。
