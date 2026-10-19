# Claude 历史压缩后 system 消息不连续报错

状态：VERIFY，根因已本地复现；修复 planned，未修改产品实现或 features。

用户截图：custom / claude-haiku-5-5，已压缩会话连续两轮显示 `Received multiple non-consecutive system messages.`。

## 证据

- `sidecar/tlb_agent/agents/research_agent.py:1722` 的 `_maybe_compress` 超过 40 条历史消息或 120000 总字符时尝试压缩；保留 head 与 tail，生成 `SystemMessage` 摘要，返回 `[messages[0], *head, summary_node, *tail]`（1759–1762）。
- 主聊天 2634–2673 先组装首部系统规则/项目上下文和对话，再调用压缩。head 含用户消息时，摘要 system 与首部 system 被用户消息隔开。
- 当前安装的 `langchain_anthropic/chat_models.py:476–487` 的 `_format_messages` 合并连续消息后，遇到第二个分隔的 system 直接抛出截图同文 ValueError，发生在 HTTP 请求前。
- 离线使用真实 `_maybe_compress`、假摘要 LLM、42 条合成问答：压缩前 `_format_messages` 通过；压缩后角色为 system/system/human/system/human/ai/...，精确复现同文错误。未调用外部模型、未读取凭据或用户聊天正文。

## 结论与边界

已确认实现缺陷和精确复现路径，截图“已压缩”与此吻合；未读取该次真实 run 的请求快照，不能声称核对了该次完整输入。连续重试若仍触发压缩便会继续失败；新短对话可暂时绕开这条路径。

修复建议（planned）：将历史摘要作为明确标记的历史数据接入合法消息位置，或归并到首部上下文，避免 system 出现在问答中间；并验证摘要的信任语义、工具调用与结果配对以及有项目上下文/多轮重复压缩场景。不能仅删除摘要而丢失上下文。
