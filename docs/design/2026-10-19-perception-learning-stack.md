# 持续感知、在线注意力与长期记忆：组件及使用方案

状态：Proposed / DESIGN，2026-10-19。仅资料核查与接入建议，未安装模型、未启动屏幕/麦克风采集、未训练或修改运行实现，features/Sprint 不变。

## 推荐组件

| 层 | 首选候选 | 如何使用与边界 |
| --- | --- | --- |
| 桌面文本 | 应用可访问性文本；macOS Apple Vision `VNRecognizeTextRequest` 作为 OCR 候选 | 从授权来源取得窗口文字；缺少结构化文本时对变化区域 OCR，保留证据位置。跨平台替代需单独验证 |
| 视觉表征 | `apple/MobileCLIP2-S0`，OpenCLIP | 变化区域编码为图像向量，与候选场景的文本向量比较；固定场景文本向量缓存。不是 OCR 或任意图像问答，桌面错误和中文场景须实测；可用英文视觉描述，不假定中文图文对齐可靠 |
| 人声检测 | Silero VAD，ONNX Runtime | 只判断是否有人声，切出有声片段供后续识别；不能识别讲话内容/讲话者或所有环境声 |
| 语音转写 | whisper.cpp，Whisper `base` 多语言模型起步，质量不足比较 `small` | 支持本地原生推理和 Apple Silicon 加速选项；中文不用 `.en` 权重。由有声片段触发，不重复加载模型。性能以本机为准 |
| 环境声音（后续） | LAION CLAP | 音频编码并与闹铃/敲门等文本描述匹配；不是转写器，不默认属于轻量常驻组件 |
| 在线注意力 | River `StandardScaler` + `LogisticRegression` | 事件特征预测关注概率；收到可靠标签后调用 `learn_one` 真正更新参数。首版输入低维上下文/相似度/时间统计；非线性需求出现再比较树模型 |
| 文本语义 | `BAAI/bge-small-zh-v1.5` | 中文事件描述、当前关切和记忆编码后检索。切分长文本，保留实体；主要中英混合场景另作基准。表征模型先冻结 |
| 长期记忆 | SQLite 普通表 + FTS5；向量检索可选 sqlite-vec | 存事件、来源、反馈、关切与结果链；无需独立向量数据库服务。sqlite-vec 接口仍在发展，固定版本并测试加载/升级；不能把 BGE、MobileCLIP、CLAP 向量混在同一距离空间 |

首版可只实现桌面文本 → BGE → River → SQLite 的闭环，视觉/音频按需增加，避免一次安装所有组件。Python 是最小在线学习路径；原生感知由 Tauri/Rust 宿主适配，经类型化事件送往后台 worker。模型推理/训练不可阻塞现有 chat 事件循环。此为拟议接入位置，未核定具体代码接口。

## 一次事件怎样流动

1. 宿主在用户启用的范围内取得应用事件/变化区域；去重、限流、保留短时缓存，而非每帧都识别。摄像头属于另一个可选来源。
2. 取可访问性文本，必要时 OCR；视觉编码补充场景，语音由 VAD 切段后转写。形成 event_id、时间、来源、证据引用、文本、模态向量及模型版本。
3. 用 BGE 检索当前关切和类似经历，计算任务相似度、重复次数、持续时间、距上次处理时间、相似事件过去用途等特征。原始证据与模型推测分开记录。
4. River 评分；分别决策是否记录和是否唤醒认知。通知用户是独立决策。未校准概率不可当作可靠置信度；阈值通过验证选择。不确定或无先例时限额送审/暂存。
5. 首先冷启动教学，再在线反馈：教师依据事件证据、当前关切和后续用途给有引用的评价，允许不确定。用户纠正及真实结果补充/覆盖早期评价；没有回应不等于负样本。
6. 抽查低分事件，减少只学习已唤醒样本的偏差。不同标签维度独立存储，如值得保存、值得认知、值得通知，不用一个有用标签替代全部目标。
7. 反馈按 event_id 找到当时决策前特征再训练，不能把未来结果当输入；被推翻的标签通过有效数据重放修正，不能假定相反更新就能完全撤销。

## 在线学习核心（示意，未运行）

```python
from river import linear_model, preprocessing

model = (
    preprocessing.StandardScaler()
    | linear_model.LogisticRegression()
)

# x 是当时可见的数值特征，不是原始截图或音频。
x = {"goal_similarity": 0.8, "repeat_5min": 3.0,
     "age_since_handled": 120.0, "past_usefulness": 0.6}
p = model.predict_proba_one(x).get(True, 0.5)

# 反馈可能晚到；应用层先记录 event_id -> x。
# 明确为“值得提交认知”的审核标签到达后：
model.learn_one(x, True)
```

以上仅展示一个目标的预测与参数更新，不含采集、教师、持久化、队列、检查点及校验，空模型不具有个人价值判断能力。正式实现以代表性有用/无关/重复事件教学，留出按时间划分的数据验证；标签稀缺时先影子评分。

## 持久化与不断改进

拟议逻辑表：events（证据）、concerns（关切/过期时间）、decisions（特征快照/版本/动作）、feedback（来源/标签/理由/修订）、outcomes（后续用途）、model_versions（父版本/训练范围/指标/检查点）。SQLite 负责事实与可重放日志；应用另保存学习器完整检查点，包括归一化统计与权重、特征定义、库版本和最后训练游标，使用与 cwd 无关的应用数据根。

训练常驻小模型，感知编码器初期冻结，教师按预算参与初始化、不确定事件和抽查。训练数据混合新旧经验并防止重复消费；候选在旧场景和时间留出集比较重要事件漏检、无效唤醒、资源成本与退化后才启用，可回退。长期记忆检索不能替代上述参数更新与评测。

最小验证场景：当前项目出现编译错误；已经处理的相同报错再次出现；无关应用出现相似文字。验证能识别、去重、结合项目关切，并能因明确纠正而改变后续评分，重启后保持；不预先承诺准确率或节能。

## 官方/作者资料

- MobileCLIP 官方实现：https://github.com/apple-aiml-research/ml-mobileclip
- MobileCLIP2-S0 权重：https://huggingface.co/apple/MobileCLIP2-S0
- Apple Vision OCR：https://developer.apple.com/documentation/vision/vnrecognizetextrequest
- Silero VAD：https://github.com/snakers4/silero-vad
- whisper.cpp：https://github.com/ggml-org/whisper.cpp
- CLAP：https://github.com/LAION-AI/CLAP
- River 在线逻辑回归：https://riverml.xyz/dev/api/linear-model/LogisticRegression/
- BGE 中文模型：https://huggingface.co/BAAI/bge-small-zh-v1.5
- sqlite-vec：https://github.com/asg017/sqlite-vec
