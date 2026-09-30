# “帮我审批”实施计划

日期：2026-09-30。状态：**planned / 待排期**。用户要求制定实现计划；本文件不代表代码已实现，也不将旧功能验收置为通过。产品边界与风险语义见 [设计提案](2026-09-29-agent-approval-reviewer.md)；开关位置、反馈和切换语义见 [UI 设计](2026-09-30-agent-approval-mode-ui.md)。

## 目标和首版范围

普通 Agent 对话和伙伴 A/B 自驱循环共用“人工审批 / 帮我审批”两种模式。首版默认人工审批，用户可在会话中选择帮我审批；A/B 启动页显示当前模式并允许用户切换。模式随会话保存，续跑继承。先不做全局默认模式、独立审批模型设置或新的审批管理中心，以控制改动范围。

无人值守要求是“遇到需审批操作时不等人”，不是“一切操作都自动获批”。模型能批准的候选操作必须先通过运行时硬边界；拒绝/超时/服务不可用要回到 A/B，最终能明确报告阻塞。普通对话仍可使用原人工审批路径。

## 已核对的实现基线

- `sidecar/tlb_agent/agents/research_agent.py` 的 `_tool_needs_auth` 分类后，主工具循环在 `auth_calls` 分支发送 `auth_required` 并等待 `request_auth`；嵌套 `_invoke_tool_with_parent_policy` 另有同类逻辑。两处必须共用一次调用的决策和审计语义，不能只改其中一处。
- `sidecar/tlb_agent/core/auth_gate.py` 目前只返回布尔值，默认等人 120 秒。`sidecar/tlb_agent/server.py` 提供 `/auth/{request_id}/decision` 人工端点；`ui/src/components/agent/AuthAttentionQueue.tsx` 负责按钮。需要保留这一兼容路径。
- `sidecar/tlb_agent/core/inner_agent.py:run_a` 看到 `auth_required` 就退出事件循环，`run_loop` 随即暂停。自动审批应在执行工具前完成，成功时不产生人工等待事件；失败时仍产生工具失败结果并交给 A/B，不以 `auth_required` 暂停。
- `src-tauri/src/commands/conv_history.rs` 已有带 owner 的会话索引与 `set_conv_llm` 模式，适合增加带默认值的会话审批模式字段；`src-tauri/src/host_api.rs` → `sidecar/tlb_agent/core/host_client.py` 已有读取项目绑定和 LLM 绑定的可信通道。`ChatRequest.origin` / 客户端 `projectId` 均不能充当审批权限凭据。
- `sidecar/tlb_agent/core/llm.py:get_llm()` 是统一模型入口。首版审批使用独立、无工具上下文，复用当前有效模型配置；若该模型不可用，按不可用拒绝。后续再决定是否加专用 Profile。
- `sidecar/tlb_agent/core/shell_policy.py` 的可信根/命令解析是启发式，不是 OS 沙箱；现有 Windows Job/进程终止防误操作也不能阻止任意脚本访问宿主同权限资源。
- Host 保存会话模式只能防止模型借普通工具参数直接改模式；在当前同一操作系统用户权限下，任意代码执行仍可能改写持久状态或调用 Host API。保护审批配置和监督层最终依赖第 5 项的进程/文件权限隔离，不能只靠 Host 字段或提示词。

## 切片顺序与完成标准

| 顺序 / 候选 ID | 增量 | 核心改动 | 单项验收 |
|---|---|---|---|
| 1 · `feat-approval-mode-scope` | 可信模式来源 | Host 会话索引新增 `manual/auto_review`，老会话缺省 `manual`；Tauri 只向真实用户界面暴露写入口，Host 向 sidecar 提供只读有效模式；启动/续跑固定会话和项目绑定，外部 ChatRequest 不能自行指定模式 | 重启/重连仍取同一模式；主/伙伴 owner 隔离；伪造 `origin`、内部 B 指令、请求 body 均不能开启自动审批 |
| 2 · `feat-approval-gate` | 统一工具门控 | 定义 `ApprovalRequest`、`ApprovalDecision`（allow/deny/timeout/unavailable/invalid）和执行前复核；人工请求沿用旧接口；主工具与嵌套工具走同一决策入口；不可变硬拒绝规则先于模型 | 人工路径无回归；同一工具/参数在主/嵌套路径一致；拒绝不执行、失败卡片不报成功；取消/模式撤销/参数变化/重放不能旧批准执行 |
| 3 · `feat-approval-reviewer` | 独立审批模型 | 用 `get_llm()` + 有界只读上下文生成结构化决定；输入仅取可信用户意图、项目绑定、准确工具/参数、必要证据和策略版本；不提供写工具、shell 或调用批准端点的能力；超时/解析异常拒绝并记录理由 | 已允许的普通工具不调用审批模型；有效请求获单次批准；网页/仓库/工具输出和 A/B 指令不能冒充用户授权；模型不可用时 fail closed |
| 4 · `feat-approval-unattended-loop` | A/B 继续和阻塞 | A 的自动批准在当前工具轮继续；自动拒绝回传工具失败和审查理由，B 有界选择真正不同的合法路径；相同效果反复拒绝触发熔断；终态记录阻塞原因/恢复条件。普通对话与 A/B 轨迹显示真实审批状态 | A/B 不产生人工弹窗；批准后同轮继续；拒绝/超时不会空转、绕道执行同一副作用或伪报完成；暂停/恢复/重连可回放审批结果 |
| 5 · `feat-approval-execution-boundary` | 自动批准的执行范围 | 逐工具核对有效硬限制；文件/网络/数据库/屏幕等按现有授权和真实目标约束。对任意 shell、Python、安装脚本、构建测试的自动批准，建立独立受限 worker 与受保护 Host/broker 边界，覆盖所有通用代码入口 | 受限 worker 无法读凭据/改监督层/结束宿主或访问作用域外目标；同一危险操作换 shell/Python/嵌套调用仍被拒；Windows/macOS 的实际执行证据通过后才开放该类自动批准 |
| 6 · `feat-approval-real-app-verify` | 收口验证 | 真实 Tauri 普通对话与伙伴 A/B 多轮任务，含重启、拒绝、超时、撤销、项目切换、失败重规划和审计回放；按阶段运行 Python/Rust/UI 相关回归 | 实机证明无人值守继续/有界阻塞、人工路径仍可用、审计脱敏完整；仅 mock 或单元测试不置实机验收为通过 |

候选 ID 是排期草案。本次只建计划，不抢占未完成的 Windows Sprint；明确决定进入哪个 Sprint 后，再将确认的切片写入 `.harness/state/features.json`（`passes=false`）并更新 `current-sprint.md`。既有 Windows、语音和伙伴实机验收保持原状态。

## 关键实现决策

1. **先收紧可信来源。** UI 选择模式只向 Host 发用户操作；sidecar 从 Host 读取有效模式，运行开始时记录模式/策略版本并在真正执行前复核撤销。A/B 派生请求沿用父会话的可信 ID。若要防止其他本机进程直接伪造 Tauri 用户操作，必须核对 Tauri 命令来源与 Host API 鉴权；首版不能只传 `approval_mode` 字段给 `/chat/runs`。
2. **统一“审批”与“工具执行”的身份。** `ApprovalRequest` 包含 run/call ID、工具名、规范化参数摘要、目标、会话/项目、策略版本；执行前验证参数未变、run 未取消、scope 未撤销。审批事件写现有 `ChatRunSupervisor` 账本和脱敏 JSONL，不另建审批账本。
3. **区分不予执行的原因。** `deny` 是明确拒绝；`timeout/unavailable/invalid` 是审查没有给出有效允许。用户看到真实原因。A/B 可以重新规划，但不能把同一被拒效果换工具重试；为同一效果建立有界去重和次数/时间预算。
4. **先做受限覆盖，再扩大自动批准集合。** `_tool_needs_auth` 只决定“需不需要审批”，并不覆盖所有高权限工具。必须先做执行入口清单；在 OS 权限隔离通过前，任意脚本执行类操作在自动模式下保守拒绝或只使用现有真实受限执行能力，不能宣称“自动审查后可安全无人值守运行任意命令”。这意味着第一版能解决部分审批中断，完整的无人值守代码任务依赖第 5 项。
5. **模式生命周期。** 普通 Agent 与 A/B 使用同一会话模式；切换为人工只影响尚未执行的调用，当前运行中的审批必须经执行前复核。A/B 在启动时要求已绑定项目；恢复不从历史模型输出恢复权限。旧索引无字段时严格走人工模式。

自动审批开放矩阵按“实际执行边界”验收：已有硬限制下的常规操作保持现状；目标与副作用可独立验证的请求可进入审批模型；任意 shell/Python/安装脚本/构建测试在受限 worker 验收前不得自动批准；凭据与不可变监督层操作始终硬拒绝。用户已明示授权的不可逆外部操作仍需独立核对具体目标、额度和授权范围，不能由审批模型替用户创造委托。

## 文件与验证落点

- Host/协议：`src-tauri/src/commands/conv_history.rs`、`src-tauri/src/host_api.rs`、`src-tauri/src/host_projects.rs`、`src-tauri/src/lib.rs`、`sidecar/tlb_agent/core/host_client.py`。
- 审批与工具：`sidecar/tlb_agent/core/auth_gate.py`、新审批服务模块、`sidecar/tlb_agent/agents/research_agent.py`、`sidecar/tlb_agent/tools/registry.py`，以及现有 shell/worker 边界。`server.py` 人工端点继续可用。
- 循环/UI：`sidecar/tlb_agent/core/inner_agent.py`、`ui/src/components/agent/chatRunClient.ts`、`ui/src/components/agent/AuthAttentionQueue.tsx`、`ui/src/components/companion/InnerAbView.tsx`、会话状态/类型和必要翻译。
- 验证：`sidecar/tests/test_inner_agent.py`、`sidecar/tests/test_shell_policy.py`、新增审批服务/主嵌套路径测试，`ui/src/components/agent/chatRunClient.test.ts`、`AuthAttentionQueue.test.tsx`、`ui/src/components/companion/InnerAbView.test.tsx`、Host 会话索引和 API 相关测试。第 5 项须有真实权限隔离和平台测试。

## 交付顺序

切片 1–3 先把模式、统一门控和独立审查跑通，同时确保旧人工审批不回归；切片 4 让 A/B 在拒绝时仍能推进或如实阻塞；切片 5 扩大可自动批准的代码执行范围；切片 6 完成真实应用验收。若资源有限，可先交付 1–4 的**受限预览版**，UI 必须明确显示“任意脚本自动审批不可用”，不能把截图所示的通用代码任务标记为已解决。
