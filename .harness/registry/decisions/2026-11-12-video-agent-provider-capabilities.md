# 连续视频智能体的模型与接口能力边界

- 日期：2026-11-12 16:08
- 阶段：DESIGN
- 状态：proposed；官方资料核对与选型范围修正，未实施/调用模型/采集或执行真实任务。

## 用户问题与结论

用户指出Qwen3.8-Flash、GLM-5.3-Flash、MiMo-V2.6、MiniMax-M3.1等也支持视频输入，询问是否都能对接连续视频智能体。将此前主要围绕Omni的讨论扩展为供应商无关的感知—工具循环：支持视觉输入和工具调用的模型均可作为候选；是否能在一个持续会话中不断追加音视频并交互，需要独立验证具体API，不由video支持推导。

术语区分：连续采集由应用完成；分段视频/有序帧触发模型并接续工具结果可形成持续智能体；Realtime双向媒体会话是另一种输入协议；stream=true通常指输出流，并非无限视频输入。图片模型也可结合有序帧和时间上下文实现观察/行动循环，但并不保证与视频时序模型同等效果。

## 官方依据核对

| 型号/系列 | 已核对能力 | 音频和接口边界 |
| --- | --- | --- |
| qwen3.8-flash | 千问普通Flash支持图像/视频与Function Calling | 视觉文档明确视频文件音轨不作理解；用户语音可另行ASR，联合原始音视频需求另比较Omni等接口 |
| GLM-5.3-Flash | Z.ai官方列Video/Image/Text/File输入及Function Calling | 模态列表未列音频；Agent场景中提及理解speech不足以证明API原生接收音轨，须核对实际接口。NVIDIA托管页列Text/Image，而vLLM部署示例支持video_url，说明不能将一种部署能力套至所有端点 |
| mimo-v2.6-flash/pro/pro-ultraspeed | 官方视频文档列视频URL/Base64；Responses文档列文本/图像/音频/视频及自定义函数 | 原生音频输入已列出；视频文件音轨是否自动解析及联合输入限制仍需核对/实测，不从单独audio支持推断视频音轨路径 |
| MiniMax-M3.1-Flash | 官方兼容API文档列video、tool_use、tool_result并支持tools定义 | 该文档未列音频输入，不能据video支持宣称原生音视频联合；精确版本和具体托管端点需核对 |

仅文档核对，不证明四者视频+工具的实际组合质量、连续长跑、地域/账号权限或本项目provider适配已通过。

## 建议方向

1. 保持本地采集、声音/变化触发和前后缓存独立于供应商。向模型提供相关画面/片段、当前用户目标和工具结果，接续现有执行/反馈循环。
2. 模型适配分别声明视频输入、图片输入、原始音频输入、工具调用、原生Realtime输入及限制，按实际端点测试组合，不能仅设置“支持视频”布尔值或更换model名称。
3. 现有ASR+文本指令+视频可满足许多桌面协作场景；原始音频对语气/环境声/音画关系有额外信息，转写不能保持全部音频证据。要求边看边听时选择已确认联合音视频接口。
4. 连续采集不代表每帧模型调用。仍按事件/变化合并取样，工具执行期间继续本地采集，后续决定取相关新观察；有界缓存和输入时效，保留停止与幂等，不将无限历史累加入每次请求。
5. 首轮选两个实际可用端点，用同素材测视频+tools请求、工具结果下一轮、语音与画面对齐、延迟/Token/误操作/停止。没有实际验证前不宣称通用适配完成。

## 来源（2026-11-12查阅）

- 千问型号/视频/工具能力：https://help.aliyun.cn/zh/model-studio/text-generation-model
- 千问视频音轨限制：https://help.aliyun.com/zh/model-studio/vision
- GLM官方：https://docs.z.ai/guides/vlm/glm-5.3-flash
- NVIDIA托管端点：https://build.nvidia.com/z-ai/glm-5-3-flash/build
- vLLM部署示例：https://github.com/vllm-project/recipes/blob/main/models/zai-org/GLM-5.3-Flash.yaml
- MiMo视频：https://mimo.mi.com/docs/usage-guide/multimodal-understanding/video-understanding
- MiMo Responses：https://mimo.mi.com/docs/en-US/api/chat/responses
- MiniMax兼容接口：https://platform.minimax.io/docs/api-reference/text-anthropic-api

## 追问：Omni是否必要（16:13，proposed）

对桌面观察、明确口头指令、数据分析及工具执行，建议先复用ASR文字+视觉模型+工具循环+TTS，不将Omni作为连续视频Agent的必要前置。以Qwen普通视觉接口和Qwen3.8-Omni-Flash比较，主要新增价值在原始音频与音视频联合理解，非工具调用特权或持续视频的自动能力。

ASR文本保留说话内容但默认不保留完整声学证据，例如语气、声音事件、重叠说话和精细音画时间关系。时间戳与说话人标签等可辅助传统链路，不代表所有指代解析都必须Omni。需要环境声判断、依赖语音表现或复杂音画关系时，可增加Omni候选并同素材比较收益；不承诺更低成本/更低延迟/更强代码或工具质量。

模型名不决定能力：MiMo等未命名Omni的模型也可能提供原生音频；按实际输入/输出/工具/Realtime协议选型。Qwen3.8-Omni-Flash普通版仅输出文本，仍需TTS发声；Realtime另行评估会话、播放和打断，不因接Omni文件接口自动替代现有语音栈。只配置视觉输入不会凭模型名恢复未提交的声音信息。

能力依据：https://help.aliyun.com/zh/model-studio/qwen3-8-omni-flash 及 https://help.aliyun.com/zh/model-studio/qwen-omni （官方音视频推荐提示与文本输出说明）。未新增provider或实测A/B，建议先确认有哪项依赖原始声音的真实任务再决定接入优先级。

既有设计：`2026-11-09-continuous-video-understanding.md`及`2026-11-10-audiovisual-driven-agent.md`。本轮未改运行代码、版本、Sprint、features或真实目标状态。
