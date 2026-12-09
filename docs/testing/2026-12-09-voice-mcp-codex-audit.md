# 语音与主智能体操作 Codex 的 MCP 差异

日期：2026-12-09。阶段：VERIFY。状态：现场日志与源码核对、离线探针完成；修复为 proposed，未改运行代码、版本或 features 状态。本轮没有重新操作桌面、发送消息或调用模型。

## 已确认结论

两条链路最终使用相同的 `mcp.client.call_tool` 和相同 macos-use 服务。当前失败集中在语音的目标识别/参数生成、通用代理工具契约、上下文恢复及重复检测；没有证据将本次问题归因于 Codex 拒绝控制、MCP 整体不可用或系统权限缺失。

实际安装的 `/Applications/ChatGPT.app/Contents/Info.plist` 显示 `CFBundleName=ChatGPT`、`CFBundleDisplayName=ChatGPT`、`CFBundleIdentifier=com.openai.codex`。界面写 Codex 不代表服务可以按应用名 Codex 找到它。本次主智能体对 PID 83690 的回执也显示 app=ChatGPT。

## 现场证据

只读来源（开发数据根，以下时间均为北京时间）：

- `~/.trilobite-dev/memory/events-v1/voice-turns.jsonl`
- `~/.trilobite-dev/mcp/audit.jsonl`
- `~/.trilobite-dev/logs/sidecar/process.log`
- `~/.trilobite-dev/trilobite-chat/runs.db` 的 `chat_run_events`

语音请求 `37d48d95-fa23-4ed6-86fb-86d48c9409f1`（21:09:58）、`e871cccc-f6fb-4ba2-845a-ed23344d1df2`（21:16:21）、`b1d9bd3e-288f-4d5a-90f4-e66cccd7c546`（21:17:56）合计：

| 操作 | 次数 / 结果 |
| --- | --- |
| list_mcp_tools | 31 次 |
| call_mcp_tool | 9 次，全部失败 |
| inspect_screen | 11 次，工具累计约 391.954 秒 |
| call_mcp_tool 总耗时 | 约 1.069 秒 |
| 失败分类 | mcp_tool_error 5、invalid_mcp_arguments 3、mcp_tool_not_selected 1 |
| 回读上下文 | 1 次，scope_recheck_required |

服务进程日志记录了 5 次到达服务的错误：

1. `pid=0, element=新聊天` 两次，`appNotFound(pid: 0)`。
2. `identifier=Codex` 两次，`Application not found for identifier: 'Codex'`。
3. 点击仅传 `pid=0` 一次，缺少 element 或 x/y，服务返回 Invalid params。

另 3 次语音本地校验失败，历史只保留参数名，分别包含 element/pid、x/y、element/role，不能从脱敏记录恢复全部原始值和精确校验路径。`mcp_tool_not_selected` 表示本轮未持有有效工具引用，不能据此断定模型具体用了哪一个旧引用。

语音助手最后称“调用都没真正发出去”与服务端记录不符：5 次已发送并收到错误回执，4 次在语音侧拒绝。真实故障与助手自行解释必须分开。

主智能体运行 `2beed2c0-97bc-4b54-a2a5-8c25c149fcd5`（21:31:14 起）：

- 从辅助功能树读取元素和坐标，实际调用携带 PID 83690。
- seq 111/112：点击“新聊天”成功。
- seq 128/129：按“和 Codex 一起工作”文本匹配输入区失败。
- seq 137/138：改用坐标与尺寸，合并点击/输入/Return 成功回执。
- seq 175/176：刷新辅助功能树，看到用户“你几岁了？”及助手年龄回答。此记录支持消息实际发送完成，不只工具返回 success。

主流程也会失败，差异在于能依据真实目标、完整工具参数和后续观察修正失败。

## 当前实现差异

1. 主智能体加载 MCP 包后，将各服务工具的原始 schema 直接绑定模型，服务说明最多 8000 字符。语音只绑定 `list_mcp_tools`/`call_mcp_tool`：需要先查目录、再查具体定义、再持 tool_ref 生成嵌套 arguments。外层 arguments 是通用 dict，服务 schema 仅作为工具结果文本提供；服务说明最多 3000 字符。语音每次 `react_text` 新建 `VoiceMcpTools`，引用只在该次执行内有效。这是已确认的契约差异，不等于单独证明每个错误的模型因果。
2. `_SCOPED_EVIDENCE` 将两个 MCP 工具均标为范围性结果。超过最近 3 批后，定义/结果折叠成索引；索引保留 tool_ref，但不保留 input_schema、服务说明、完整桌面观察。`VoiceToolContext.read` 对这类记录一律返回 scope_recheck_required；MCP 调用又不进入普通 query job，缺少可用 tool_task_id。这构成回读断点，现场确有一次被拒。
3. 无进展检测跳过成功的目录查询，所以空结果/反复列目录不会累计；失败调用的签名包含随机 tool_ref，同一个桌面动作换引用后又成为新签名。同批 MCP 失败会阻止后续预生成步骤，但跨批恢复未形成稳定的桌面任务进度。
4. 点击工具第三方 schema 仅 required=[pid]，未声明 element 或 x/y 的组合约束，也未限制 pid 为正整数。语音 JSON Schema 校验可以拒绝缺 pid，却不能拦住 pid=0 或仅 pid 的语义无效操作。不能靠删除校验或笼统放权限修复。
5. 语音 MCP 历史刻意只存参数名及 ok/error/submission_status，不存结果正文，当前用户历史不能展示具体服务错误；这影响诊断和跨轮接续，但不等于当前模型首次收到的结果没有正文。

## 离线核验

使用 sidecar 现有 Python 环境、禁止写 pyc，只读调用当前函数；未启动 MCP、未操作桌面、未请求模型：

- 已确认点击 schema 接受 `{"pid":0}`，即便没有点击目标。
- 真实 schema 放入 VoiceToolContext，再加入 3 个目录批次后，模型消息不含 input_schema；按 record_id 回读得到 scope_recheck_required。
- 成功的空目录返回 `_repeat_signature=None`。
- 同一失败动作，仅 tool_ref 改变后，重复签名不同。

这些探针证明实现缺口；未通过真实语音模型 A/B 测量各因素贡献，不能把差异简单归因于模型强弱。没有执行全量回归，因本轮未改运行代码。

## 建议修复（proposed）

- 复用主智能体的 MCP schema 绑定与服务说明，按需加载后让语音直接调用具体服务工具；保留现有范围、授权、取消和未知结果保护。
- 保留有作用域版本的工具契约与桌面证据，允许在相同有效范围安全回读；跨轮不复用失效引用，重新绑定真实工具。
- 从实际应用清单、路径或 bundle ID 取得真实 PID，先刷新辅助功能树再定位；避免占位 PID、猜应用名和截图估算坐标。不为 Codex 写专用分支。
- 重复检测按服务/原始工具/规范化参数及观察进展计算，忽略随机引用；覆盖无进展目录搜索，同时不把合法的重复刷新机械禁止。
- 错误说明保留足够的脱敏诊断字段，区分未发送、服务拒绝、结果未知及已完成。
- 验收使用同一任务“新聊天→提问→读到回答”，分别验证语音/主智能体、插话接续、错误参数修复和结果未知不重放；未验前保持相关 features=false。
