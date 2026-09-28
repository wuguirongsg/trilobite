# 语音输入与智能体口语解说方案评估

- 日期：2026-09-28
- 阶段：DESIGN
- 状态：**历史评估 / 供应商与顺序已被后续决策取代；尚未实现**
- 来源：用户希望通过按钮或“小 T”唤醒输入，并用自然、简短的语音解释智能体正在做什么，而不是朗读完整输出。

> 后续用户已确认：豆包云端 MVP → SenseVoice + Kokoro 本地化。当前有效路线见 [新决策](2026-09-28-voice-cloud-local.md) 与 [实施文档](../../../docs/design/2026-09-28-voice-cloud-mvp-and-local.md)。以下保留当时的候选评估，不作为当前供应商或阶段排序。

## 背景与当前事实（implemented）

当前桌面为 Tauri + React，智能体运行在 Python sidecar，文本 LLM 统一通过 `get_llm()`。本次代码检查未发现已接入的录音、ASR 或 TTS 链路。

已有可复用入口：

- `sidecar/tlb_agent/core/chat_run_supervisor.py`：运行准入、取消、事件存储和订阅，事件带 `run_id / seq`。
- `ui/src/components/agent/chatRunClient.ts`：接收 token、thought、tool_start/tool_end 等事件并更新消息。
- `sidecar/tlb_agent/analysis/checkpoint.py`：分析大纲、步骤摘要和分析检查点。

图索引仅返回 26 个节点，相关符号搜索无结果，因此本次按项目规则回退源码搜索。未执行语音模型、设备录音或音质测试；以下自然度、延迟和“小 T”检测效果均须实际验证。

## 建议架构（planned）

输入：按钮或本地唤醒检测 → 录音与语音结束检测 → ASR 最终转写 → 现有会话与 ChatRun。

输出：真实运行事件与公开结论 → 解说选择策略 → 简短口语表达 → 流式 TTS → 播放。

首版建议使用可分别替换的 ASR / 解说 / TTS 链路。智能体继续负责工具、事实和完整文字产物；语音层负责理解用户输入及解释已知进展。语音失败不能阻塞文字运行。

## 输入与唤醒

1. 先实现按钮输入：点击开始、再次点击结束；转写可见、可编辑，首版由用户发送。随后增加可配置的语音结束自动发送模式。
2. 唤醒检测本地执行；用户主动开启后才保持监听，界面持续显示麦克风状态。待机仅保留短时内存音频缓冲，不持续发送云端 ASR。
3. 唤醒成功后提示音与可见状态反馈，再把后续语音交给同一录音/ASR 链路。保留短时缓冲，避免丢失紧接唤醒词的命令开头。
4. “小 T”是短中英混合词，须验证不同发音、噪声、同音词及扬声器播放条件下的误触发/漏检。可一并评估“你好小 T”“小 T 小 T”；增加候选不等于擅自替换用户词。
5. 推荐验证 sherpa-onnx 的中文/中英 KWS；备选 Porcupine，后者有中文与自定义唤醒词能力，须另核实目标平台与许可条件。
6. VAD 只判断说话开始/结束，不能替代唤醒词检测，也不能用它确认说话人的身份。
7. 音频由应用级单一控制器管理，锁定输入目标 conversation，防止主窗口与伙伴窗口重复录音或把转写提交到另一会话。同会话忙碌时沿用运行准入规则，提供明确的排队、停止或纠正入口。

## 解说内容与触发

解说输入使用当前任务、实际运行阶段、工具确认结果、公开分析检查点、最终结论摘要和最近已播报内容。不要逐 token 改写正文，不依赖原始 reasoning/thought 流，也不把内部推理当成用户沟通内容。

| 触发 | 示例（仅示意） |
| --- | --- |
| 接受任务/开始 | “我先看看现有实现，再比较几种接法。” |
| 有意义的发现 | “发现一个关键点：问题在连接层。我会继续确认。” |
| 需要用户决定 | “这里有两种选择，需要你决定更看重速度还是音质。” |
| 结束 | “主要结论已经整理好了，详细比较在文字里。” |
| 失败或阻塞 | “这一步没有完成，原因和可继续的办法放在文字里了。” |

候选策略：每次一两句话，以 5–12 秒为初始试听目标；按意义合并相邻工具动作，静默等待期间不周期性说“还在分析”。简单确认可用模板，关键发现与完成时通过 `get_llm()` 做有界的口语表达；模型可返回不需要播报。

将“打算做”“正在做”“已经验证”作为不同状态。计划不能播报成已完成，普通工具返回成功不能宣称整个任务验收通过。

## 播放与可恢复性

- 首版支持点击语音按钮立即停播、清空待播队列并开始输入；停播不自动取消正在执行的 Agent。
- 用户说话时暂停新解说；较旧的进展解说在恢复播放前丢弃，避免播报已经过时的步骤。
- 播放本身具有不可回放的体验副作用：按 conversation/run/来源 seq 与解说标识去重；历史事件重放、HMR 或窗口重开不能触发旧解说再次播放。
- 不将解说当作新的 Agent 对话回合，也不创建第二套 Agent 运行数据库。
- 真正的开放扬声器全双工须验证回声消除与误触发；MVP 可先采用按键打断和耳机场景，播放期暂停普通录音识别。此模式不能宣传为全双工。
- Tauri Host 管麦克风生命周期、系统权限与凭据；Python sidecar 管供应商协议、转写和解说；React 管可见状态、字幕与控制。采音具体实现需在真实 Tauri WebView/原生设备上试验后确定。
- ASR/TTS 使用独立音频接口，不强塞进文本 `BaseChatModel` 契约；口语文本生成仍遵守 `get_llm()`。

## 供应商候选与取舍

| 层 | 候选 | 取舍 |
| --- | --- | --- |
| 本地唤醒 | sherpa-onnx KWS；Porcupine 备选 | 验证“小 T”实际效果、CPU 与许可；不用常驻云端转写做唤醒 |
| 云端转写 | 豆包流式语音识别 2.0 | 中文首版候选；支持整句稳定结果与实时增量两类接口 |
| 云端转写备选 | OpenAI `gpt-live-transcribe`；录音文件用 `gpt-transcribe` | 当前官方文档区分实时与已完成录音；实际账号/地区与网络可用性需验证 |
| 云端合成 | 豆包语音合成 2.0；MiniMax `speech-2.8-turbo` / `speech-2.8-hd` | 同一组日常中文短句盲听，比较音色、首音延迟、发音、费用；尚无本项目排名 |
| 云端合成备选 | OpenAI `gpt-4o-mini-tts` | 支持流式与语气指令，支持中文；官方说明音色针对英语优化，中文须试听 |
| 本地合成后续 | CosyVoice 等神经 TTS | 本地不必机械化；支持中文与流式，但 Mac 上的延迟、资源和打包尚未验证 |

推荐首个可评估组合：按钮输入 + 豆包 ASR 2.0 + 事件驱动解说 + 豆包/MiniMax TTS 试听。确认体验后再加本地“小 T”唤醒。

## 更自然的实时语音前台（后续候选，planned）

OpenAI 当前官方文档提供 GPT-Live：语音前台可以持续交谈，后端智能体独立推理/执行；client delegation 可接自有模型、Agent 或服务，不要求替换现有 Python 智能体。

其 `session.commentary.append` 接收适合说出的结果并口语转述；`session.thinking.append` 接收背景/进展，在到达时不立即说出。这与本需求接近。后端只提供可信的短事实与状态，保留长工具输出和完整文字产物。

这是第二阶段值得试验的路线，需要实际验证账号访问、网络、成本、中文沟通质量，以及语音会话与现有 conversation/单活动 Run 的同步。当前未建立连接，不宣称已可在项目使用。

## 建议交付顺序（未排 Sprint）

1. 按钮录音、转写预览、云端 TTS 与播放控制，完成真实桌面麦克风/编码/凭据验证。
2. 事件驱动的短解说、限频、事实接地、停播和历史重放去重。
3. 本地“小 T”唤醒、结束检测、噪声与功耗验证。
4. 视体验需要试验全双工语音前台与本地语音模型。

验收需分别观察：中文/中英术语转写错误；无语音与停顿处理；每小时误唤醒与唤醒漏检；首音与打断延迟；解说是否忠于真实状态；重连不重播；云端失败时文字工作流继续正常。

## 调研来源（2026-09-28）

- [sherpa-onnx KWS 中英模型](https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html)
- [Porcupine 中文与自定义唤醒词](https://picovoice.ai/docs/faq/porcupine/)
- [豆包流式语音识别 2.0 接入](https://docs.volcengine.com/docs/DoubaoVoice/Accessmust-read_1?lang=zh)
- [豆包语音合成产品说明](https://docs.volcengine.com/docs/DoubaoVoice/ProductOverview-7?lang=zh)
- [MiniMax TTS HTTP API](https://platform.minimax.io/docs/api-reference/speech-t2a-http)
- [OpenAI 实时转写](https://developers.openai.com/api/docs/guides/realtime-transcription)
- [OpenAI TTS](https://developers.openai.com/api/docs/guides/text-to-speech)
- [OpenAI 语音架构比较](https://developers.openai.com/api/docs/guides/voice-agents)
- [GPT-Live client delegation 与解说事件](https://developers.openai.com/api/docs/guides/live-delegation)
- [CosyVoice 官方项目](https://github.com/QwenAudio/CosyVoice)

## 本地语音补充评估（2026-09-28 15:29，Proposed）

用户进一步询问是否能同时使用本地识别与本地合成。答案是可以；这不等于已决定替换云端方案，也不等于当前智能体推理已经离线。

两组值得验证的本地组合：

| 组合 | 识别 | 合成 | 使用场景 |
| --- | --- | --- | --- |
| ONNX/CPU 路线 | sherpa-onnx + SenseVoice int8 | sherpa-onnx + Kokoro v1.1 中文模型，提供 int8 版本 | 优先降低依赖复杂度；覆盖 macOS arm64/x64 与其他桌面平台 |
| Apple Silicon 路线 | MLX-Audio + Qwen3-ASR-0.6B 8bit | MLX-Audio + Qwen3-TTS-12Hz-0.6B-CustomVoice 8bit | 利用 Apple MLX；更强语音模型的候选组合，须实测资源与中文效果 |

补充事实与边界：

- SenseVoice 支持中文、英文等语言；用 VAD 切出语音片段再识别，不能将这种分段转写直接等同于原生逐字流式 ASR。
- Kokoro v1.1-zh 是 82M 模型，支持中文/英文并提供多种预置音色，适合作为轻量合成候选。自然度仍须真人试听。
- Qwen3-ASR 有 0.6B 与 1.7B；官方流式示例依赖 vLLM，不能据此宣称 MLX 路径的流式行为完全一致。先验证整句识别。
- Qwen3-TTS 有 0.6B 与 1.7B，支持中文与预置音色；MLX-Audio 项目提供 0.6B CustomVoice 的 8bit 运行与流式音频输出示例。高级语气控制应按具体模型版本验证。
- 模型参数量不等于运行内存占用；权重、运行时、缓存与其他进程共同影响资源需求。本次硬件信息读取受环境限制，未确认本机芯片/内存，未作性能承诺。
- 在预先下载并配置本地模型、词典/音色等资源后，ASR/TTS 推理可以不访问云端。若 Agent 或解说文本生成仍使用云端 LLM，整体产品仍会联网。
- 保持现有输入、事件解说和播放契约，只替换音频 provider。模型放在受管绝对数据路径，不依赖 cwd；先通过可关闭的旁路模块试验，不直接给现有 sidecar 引入整套重依赖。

补充来源：

- [SenseVoice 在 sherpa-onnx 中的部署](https://k2-fsa.github.io/sherpa/onnx/sense-voice/index.html)
- [Kokoro 中文模型与量化版本](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/kokoro.html)
- [MLX-Audio：Apple Silicon 本地 ASR/TTS](https://github.com/Blaizzy/mlx-audio)
- [Qwen3-ASR 官方项目](https://github.com/QwenLM/Qwen3-ASR)
- [Qwen3-TTS 官方项目](https://github.com/QwenLM/Qwen3-TTS)

## 实施状态

前序会话只完成只读架构检查、官方资料调研与方案记录。后续用户已确定豆包云端 → SenseVoice/Kokoro 本地路线，详见顶部后续决策；实现仍为 planned，未新增 Sprint/feature、未修改 passes。
