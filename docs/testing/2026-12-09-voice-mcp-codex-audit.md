# 语音与主智能体操作 Codex 的 MCP 差异

日期：2026-12-09。阶段：VERIFY → 用户授权 BUILD/FIX。初轮完成现场日志与源码核对；随后修复已实施，版本 0.4.144 → 0.4.145。自动化回归及本机只读应用识别见文末；真实麦克风/模型/连续桌面操作组合待加载验收，features 状态保持。初轮诊断没有重新操作桌面或请求模型。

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

## 修复前的实现差异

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

## 初轮建议修复（后续已授权，实施范围见下文）

- 复用主智能体的 MCP schema 绑定与服务说明，按需加载后让语音直接调用具体服务工具；保留现有范围、授权、取消和未知结果保护。
- 保留有作用域版本的工具契约与桌面证据，允许在相同有效范围安全回读；跨轮不复用失效引用，重新绑定真实工具。
- 从实际应用清单、路径或 bundle ID 取得真实 PID，先刷新辅助功能树再定位；避免占位 PID、猜应用名和截图估算坐标。不为 Codex 写专用分支。
- 重复检测按服务/原始工具/规范化参数及观察进展计算，忽略随机引用；覆盖无进展目录搜索，同时不把合法的重复刷新机械禁止。
- 错误说明保留足够的脱敏诊断字段，区分未发送、服务拒绝、结果未知及已完成。
- 验收使用同一任务“新聊天→提问→读到回答”，分别验证语音/主智能体、插话接续、错误参数修复和结果未知不重放；未验前保持相关 features=false。


## 用户授权修复（implemented，0.4.145）

用户要求修复上述问题，特别是取消三批后折叠、保持语音上下文及优化 MCP；随后明确：接近模型窗口应压缩上下文，不能直接停止。

- **正常执行保留全部原文**：移除 3 批/18000 字符折叠与 96 条/768000 字符淘汰。工具调用/结果保持真实配对、顺序和原始参数，放入同一语音会话所有后续模型轮次；不再每次发言新建。用户要求也在会话内保留，后续纠正优先。当前查询句柄或 120 秒缓存过期不覆盖已有完整回执。每个完成步骤立即记入，避免后一步被打断时丢掉前一步。
- **按实际窗口压缩**：复用主 Agent 的模型窗口解析及完整 prompt token 估算（含当前工具 schema、系统/对话/工具消息）。约 70% 窗口、并预留 4096 输出 tokens 时才摘要较早历史，保护最近完整批次、MCP 参数契约、running/queued 和结果未知回执。摘要作为历史资料，不提升为系统权限。原文继续保存在会话内，可分页回读，不依赖已经过期的 query job。
- **失败安全**：摘要为空、包含工具调用、返回截断、执行超时、用户插话或源回执发生变化，均不替换原上下文；摘要必须缩小模型输入才应用。压缩调用不执行工具，25 秒总上限、最多两次瞬时失败尝试，并避免每小步立即重试压缩。只有压缩仍不能满足硬窗口时才明确说明容量不足。压缩次数和 token 只记安全计数，不落原文日志。
- **范围与生命周期**：恢复文件证据前核对现有项目/根；项目变更或范围失效清理相关证据和摘要。分页回读继承来源的 scope_revision，不能通过回读副本把旧项目正文带进新项目。切换语音线程隔离工具引用与上下文；关闭会话释放内存。当前改动没有新增重启后的持久恢复或自动重放任务。
- **原生 MCP 工具绑定**：发现具体工具后，将主适配器同名、同 schema 和来源描述直接绑定模型，下一轮无需嵌套通用 arguments。已确认服务说明预算与主 Agent 一致（8000 字符）。兼容入口仍可用，工具引用在同一有效会话稳定复用；重新发言会核验服务/指纹/项目，失效工具不能继续派发。维持按需加载及 40 个可见工具上限，未把所有服务全部常驻。
- **真实目标与参数修正**：新增只读 list_desktop_apps，以 NSWorkspace 返回运行应用真实 name/PID/bundle_id/path，查询也匹配 bundle ID。进程 PID 占位 0、负数、非整数和点击缺少 element 或 x/y 在派发前明确拒绝；JSON Schema 错误返回缺少/无效的字段，不泄露入参值。实际操作仍根据已确认服务说明和 AX 树推进，不加 Codex 专用分支、不猜截图坐标。
- **恢复与重复检测**：按服务/原始工具/参数归一化，兼容调用与原生调用使用同一动作身份；空目录换关键词不再当作进展。重复失败/目录三次停止，有成功操作则清理旧失败计数。识别应用不存在、PID 无效和控件未匹配的安全诊断分类；保持未发送/收到错误/结果未知的区别。MCP 失败后仍阻止同批后续预生成动作。
- **插话回执**：已派发 MCP 动作被语音打断后，晚到回执仍写入原会话上下文；保留未知派发保护，不默认重新提交。原生调用仍走原授权、服务身份检查、审计和 shield 工作线程，无权限放宽。

## 验证与限制

- 已完成定向测试：跨多批/跨发言原生 schema 与结果保留、写权限仍审批、非法 PID/缺参数、归一化重复检测、长正文保留、范围变化及回读副本清理、窗口触发/充裕不压缩、压缩失败/空摘要/摘要工具调用/取消保原文、晚到回执不重发。
- 真实只读应用发现：在桌面会话中调用 list_desktop_apps(query="codex")，取得 PID 83690、name=ChatGPT、bundle_id=com.openai.codex、path=/Applications/ChatGPT.app。普通命令沙箱无法枚举 GUI 应用，提升只读执行权限后核对成功；没有点击、输入、发消息或修改外部应用。
- 未进行真实语音模型 A/B，不承诺具体延迟降幅。正常窗口没有新增摘要请求；按需绑定减少查引用的往返，完整输入随任务增长，真实供应商 prefill/cache 与原生听感仍需测量。
- 未修改主 Agent、MCP 服务程序、凭据或监督边界。保留工作树中既有 inbox/schedule 四个文件的未提交改动。

构建说明：默认 PATH 的 pnpm 指向 Corepack，先遇 npm registry 不可达及缓存目录不可写；确认 version.json 仍是 0.4.144 后，执行同一入口脚本 `node scripts/version.mjs bump`，派生文件统一更新为 0.4.145。使用本机已有 `/opt/homebrew/bin/pnpm --config.verify-deps-before-run=false version:check` 校验通过，未安装依赖或手改派生版本。

最终验证：`sidecar/.venv/bin/python -m pytest -q tests/test_voice*.py` **622 passed**（121.33 秒；仅既有 Starlette/httpx 弃用提示）；`compileall`、`pnpm version:check`（0.4.145）及 `git diff --check` 通过。未执行未变更的前端/Rust全量构建，不以自动化测试替代真实语音组合验收。
