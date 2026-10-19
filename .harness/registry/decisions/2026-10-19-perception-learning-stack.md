# 持续感知组件与接入路线

状态：Proposed / DESIGN，2026-10-19。

建议从应用文本/OCR + BGE + River + SQLite 建立反馈闭环，再按需加入 MobileCLIP2-S0、Silero VAD + whisper.cpp，环境声音 CLAP 后置。编码器先冻结，在线学习注意力；保存/认知/通知分开反馈，记录决策时特征与延迟用途，保留检查点及新旧评测。

详见 [组件及使用方案](../../../docs/design/2026-10-19-perception-learning-stack.md)。本次仅资料核查，未安装/采集/训练/改运行实现，features/Sprint 不变。
