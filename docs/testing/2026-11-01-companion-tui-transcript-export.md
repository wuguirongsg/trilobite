# 截图 TUI 目标 B 自驱及 A↔B 历史记录导出

2026-11-01 VERIFY。用户要求查看截图对应 B 目标定时唤醒时的提示词和 A/B 交互原始报文。本轮为只读取证与本地导出，未修改运行代码、真实目标/任务、停止状态、权限、额度或 features。

## 定位与导出

- 截图 A run：`b7fc268a-3635-4fde-8025-16b3e69a4955`。
- 目标：`caa02688-f758-4ebb-a9a8-000357133fd8`；对话：`companion:b:goal:21bcfd1e3369a4fd20090611de1d5fe5`。
- 从开发数据根 `trilobite-chat/runs.db` 只读备份到临时 SQLite 快照后分析；不调用模型、不触发调度。
- 覆盖 2026-10-27 21:34:40 至 2026-10-30 12:19:34（Asia/Shanghai）：55 run（48 B / 7 A）、66 条持久消息、63724 条应用事件、675 tool_start / 676 tool_end、43 条 cycle_started。运行数、轮次数、模型调用次数不能互换。
- 560 个 ReAct context_usage 调用起点标记仅为已记录调用入口，不包含 B 结构化复审/决策、后台调用或传输重试，不能当作完整 API 次数。
- 导出原始消息/事件 JSONL、逐 run 可读事件全文、目标/流程/核验/账本/调度回执、当前完整静态提示词及四组历史源码参考。工具输入输出不额外摘要；应用当时已截断的内容不可恢复。
- 输出在 `/Users/wuguirong/.codex/visualizations/2026/10/31/01a19249-4313-79d0-9669-bd091f2a041b/tui-b-transcript-2026-11-01/` 及相邻同名 zip；不将私有运行正文提交 Git。工具结果中疑似认证值替换为明确标记；未打包配置/认证文件或完整数据库。

## 覆盖限制（confirmed）

数据库只有运行元数据和应用事件，没有保存每次完整模型请求 messages/tools/参数、provider 原始 SSE 或完整模型响应。现存 sidecar 日志只有 HTTP URL/状态等，未找到 body 日志；process.log 未找到 llm-debug 输出。历史 request body 不能由当前状态精确还原，当前源码/历史提交只能作为机制参考，不能证明当时进程已加载该版本。此缺口已记录 backlog，未自动增加持久化追踪。

当前机制：`CompanionGoalRuntime.cycle` 将 goal、node、账本、流程、权限/决定、plan/evidence、resume_brief 和目标消息组为 JSON user 消息；以固定 GOAL_GUIDE 和行动指南等组装 plugin_prompts。监督/派发复审可能直接调用 `_structured`，不进入完整 ReAct，因而“无工具调用”不等于无模型请求。调查轮复用普通 research_agent 多步工具上下文，结束可再调用结构化流程/决策。

A 收到的 B 持久消息在模型历史中映射为 user，A 回信映射为 assistant；还会添加任务、授权、流程和恢复提示。已导出数据可恢复这部分映射，但缺其他历史动态上下文，不标为完整模型请求。

截图 run 最后 error=goal_phase_inactive，随后 A→B blocked。其数据库 run status=completed/cancel_requested=1 是调度记录，不代表业务目标成功。

## 验证

导出文件 SHA-256 清单、zip CRC、所有事件 JSON、55 run 的连续 seq 和 last_event_seq、基础及角色静态提示词提取均做一致性校验。无运行时改动，未运行项目测试或真实模型。
