# 本地模型修复对云端模型的影响审查

日期：2026-11-22。阶段：VERIFY。状态：reviewed / 问题已复现，未修复。

审查提交：`abd2d1e6`（本地模型链路）；检查当前 HEAD `5b2b6c61`，后续仅涉及本地服务启动参数、端口和版本，未修复下述问题。

## 结论

70% 自适应阈值保留原 120,000 字符上限，不会使大窗口云端模型比此前更晚摘要压缩。主要风险来自新加入、对所有 provider 生效的发送前硬裁剪，以及全局项目地图返回行为变化。

未修改运行时代码；未调用真实云端或本地模型，不把离线 payload/辅助函数验证视作供应商验收。

## 阈值前后

- 旧版：超过 40 条历史消息，或 `_total_chars(messages)` 超过 120,000，尝试摘要。
- 新版：消息条数条件不变；字符阈值变为 `max(4000, min(120000, int(window_tokens * 2.2 * 0.70)))`。
- `_total_chars` 实际统计所有消息的 content，包括 system（函数注释声称不含 system，与实现不一致，既有情况）。
- 超阈值不代表一定压缩：仍需存在中间历史且摘要调用成功；tiny/light 仍不走摘要压缩。
- 摘要方式未变：首两条、最近八条保留，中间消息每条最多取 400 字符生成不超过 300 字的摘要。

| 有效窗口 tokens | 新字符阈值 | 旧字符阈值 |
| --- | ---: | ---: |
| 8,192 | 12,615 | 120,000 |
| 32,768 | 50,462 | 120,000 |
| 65,536 | 100,925 | 120,000 |
| 128,000 | 120,000 | 120,000 |
| 200,000 | 120,000 | 120,000 |
| 1,000,000 | 120,000 | 120,000 |

约 78k tokens 以上就达到原字符上限。70% 是按 2.2 字符/token 换算的触发目标，不是压缩率，也不是真实 token 占用硬上限；中文、代码和工具 schema 会影响实际占用。

## 发现

### P1：硬裁剪按消息位置切割，会丢当前问题并拆散工具调用/结果

位置：`sidecar/tlb_agent/agents/research_agent.py:2403–2415`。该函数在工具选择轮及部分最终输出前无 provider 区分地执行。

保留最早两条和最近八条后，再逐条删除 tail 首条，未保护本轮最后一个真实用户问题，也没有按 assistant.tool_calls 与对应 ToolMessage 组成完整单元。fallback 进一步只保留 system 和最后一条消息。

离线复现（128,000 窗口、108,800 输入预算）：

1. system 为 25,000 个中文字符；最早 user/assistant 各一条；当前用户问题一条。
2. 后接四组完整工具交换，各工具结果 20,000 个中文字符；第一组 assistant 正文 8,000 个中文字符，其他 assistant 正文为空。
3. 裁剪前估算 113,069 tokens，总 content 113,037 字符，低于 120,000 摘要字符阈值。
4. 裁剪后估算 105,057 tokens；当前用户问题消失，`c0` 的 ToolMessage 仍在，但对应 assistant.tool_calls 消失。

影响：云端长工具任务可能忘记当前要求，工具消息协议也可能被供应商拒绝。这里证明的是本地构造出了缺失配对的消息，未声称真实供应商已返回某个错误码。

建议：保护当前用户请求及本轮有效执行上下文；以完整工具交换单元裁剪旧历史，优先摘要，发送前校验配对；不要直接按单条消息切片。

### P2：新的发送前兜底仍可能发送超窗请求

位置：`sidecar/tlb_agent/agents/research_agent.py:2413–2428`；估算函数 `sidecar/tlb_agent/core/context_usage.py:133–144`。

- 对 150,000 中文字符的单条用户消息，128,000 窗口下返回 changed=True，最终估算仍为 150,018 tokens，超过 108,800 预算，甚至超过整个窗口。函数只进一步截 system，没有处理仍过长的当前输入，也未在结束处强制检查。
- 既有估算器只计消息 content 和工具名称/参数 schema，遗漏 assistant.tool_calls 参数、工具 description；本次将它用于强制预算后，仍不能依靠它保证可发送。复现 150,000 中文字符的工具参数时，估算仅 30 tokens，裁剪返回 changed=False。
- 固定 85% 预留未结合实际 max_output_tokens；大输出配置仍需要独立验证输入与输出合计。

建议：对实际序列化请求完整估算，结合输出预算计算输入空间；裁剪结束验证仍超预算时明确返回输入过大或缩减非必要内容，不带着超窗 payload 继续。

### P2：项目地图全局固定限额及原始 JSON 截断丢失分页元数据

位置：`sidecar/tlb_agent/tools/project_tools.py:1303–1317`。

不限 provider/window：默认过滤已完成需求/任务，按状态排序，各返回最多 30 条；includeDone=true 和 cursor 可以恢复筛选/分页读取，但大窗口云端也需要更多工具轮次。

超过 40,000 字符时直接截 JSON 字符串。复现 30 条任务、每条 description 为 2,000 个 ASCII 字符：返回 40,081 字符，不是合法 JSON，而且后附的 tasksMeta 被截掉。模型能看到泛化截断提示，但拿不到可靠的完整计数与 nextOffset。此问题不是 HTTP 消息格式错误，而是工具数据完整性/可恢复性问题。

建议：在对象/条目层收敛，保持有效结构和计数/游标；按模型实际预算限制返回量。sections 分支当前直接返回 JSON，不经过总字符上限，不能把这条上限视作全部入口的保证。

## 其他改动

| 改动 | 对云端的判断 |
| --- | --- |
| UI 凭据门控 | 本地白名单跳过 Key，常见云端仍要求 Key；改为检查对话实际绑定 provider，可修复全局 provider 与绑定 provider 不一致时的门控错误。 |
| Host/Python 地址覆盖 | 仅本地 provider 采用最新 profile 地址；云端绑定地址保持快照。云端保护用例通过。 |
| 模板思考参数 | 新 param_style 仅 llamacpp/llama_cpp/local；OpenAI、Anthropic、DeepSeek 等既有参数路径未改；Ollama 机制保持。 |
| /props 窗口探测 | 仅本地 provider；云端手动值、原网关探测、目录和 fallback 顺序没有新增本地探测。 |
| 本地启动窗口 | runtime_hardware 仅调整本地启动 context，对云端无直接作用。 |
| 合并 system | 主 Agent/语音共有格式变化；内容原则上保留，序列化回归通过，但不能由此证明全部供应商模型行为、缓存命中和回答质量完全相同。 |
| 后续 5b2b6c61 | KV 量化、flash attention、缓存内存预算和稳定端口均为本地服务路径；上述共享裁剪问题仍在。 |

## 验证

运行：

```sh
cd sidecar
rtk proxy .venv/bin/python -m pytest -q tests/test_context_window_budget.py tests/test_history_compression.py tests/test_context_probe.py tests/test_context_usage.py tests/test_llm_local_override.py tests/test_local_template_thinking.py tests/test_system_message_position.py tests/test_inference_options.py tests/test_conversation_llm_override.py tests/test_project_tools_builder.py
```

结果：123 passed，4.45s。上述边界用独立只读 Python 调用复现，没有加入镜像实现式测试，也未修改这些既有测试。`pnpm version:check` 通过，版本仍 0.4.115。

优先修复 P1，再完善预算兜底和地图返回结构。阈值公式本身可以保留；无需因 70% 恢复固定阈值，也不建议整体回退本地修复。
