# 多会话并发修复：第一增量

状态：implemented / experimental。修复代码与自动回归已落地；真实 Tauri 多会话流畅性仍待应用重启后验证。方案见 `docs/design/2026-10-16-chat-concurrency-fix.md`。

## 实现范围

- `run_chat` 在工作线程中完成有界的 Host 项目绑定/工作区查询，随后在原 asyncio Task 内应用结果并绑定工作区 ContextVar；取消后工作线程只持有分离的请求副本，不会向已停止的 run 回写 scope。复用本轮绑定的工作区快照，减少重复 Host 查询。
- 模型绑定解析移到 core，共享 supervisor 在准入前准备本轮配置快照；实际推理使用同一快照。通过 ChatRequest PrivateAttr 保存，客户端不能提交“已解析”配置；即使无绑定/Host 不可达，也不会在排队后重复查询并换目标。普通/伙伴/内部启动经 supervisor 覆盖，直接 run_chat 路径也会准备配置。
- 按规范化 provider + endpoint 分池，常见默认端点与显式同端点归一，保留不同路径和 query 的路由语义。同端点的不同模型共享容量。本地 provider/历史别名与模型工厂共用集合。
- 模型档位、工具选择参数和 Ollama 原生备用思考流也消费本轮配置，避免准入后仍意外走全局默认模型/地址。
- 技能/项目指令文件、Git 探测、记忆与计划读取、@ 引用/图片读取和授权检查等异步主链上的阻塞 I/O 移到线程。内存状态/大纲格式化继续留在 Task，未把整条 Agent 或 async generator 搬到线程。
- observer 的起始摘要查询和收尾审计写入不再阻塞事件循环；授权登记同样移出。写入由 `run_sync_write` 等待完成后传播取消，避免产生无人跟踪的后台写入；因此已有 Host 写入超时仍可能影响该 run 的收尾速度，但不阻塞其他会话。
- 模型 session/override 绑定在 finally 恢复，生成器显式关闭时逐层 aclose，防止嵌套调用/提前关闭留下 ContextVar。

与设计中首选的异步 HTTP 方案不同，本增量使用窄范围 `asyncio.to_thread` 复用现有 Host 请求契约与超时，不新增第二套 Host HTTP 实现。同步 API 和现有同步工具保留兼容。

## 证据

同一隔离实验（两个 session、真实 run_chat 工作区解析和 Host 客户端，mock 每次同步 Host 请求 250ms，后续生成器等待 10ms）：

| 指标 | 修复前 | 修复后 |
|---|---:|---:|
| 20ms 事件循环探针实际恢复 | 529.9ms | 20.5ms |
| 两会话总耗时 | 541.0ms | 273.2ms |

这证明原始阻塞机制已消除；数字不是生产 Host 延迟或真实模型吞吐承诺。实验使用临时数据根，无真实模型请求。

新增 9 项回归涵盖：慢 Host 下另一会话输出/取消、取消后的工作线程不能回写、不同工作区并行及提前关闭的上下文恢复、写入反复取消时等待完成、默认端点/路由分池、本地全局配置下云端 override 的独立准入、排队配置冻结、无绑定只解析一次及私有快照不可伪造、模型档位/原生 Ollama 分支选择与真实发出的模型/URL。

定向回归（并发、准入、supervisor、工作区、observer、会话模型、工具授权、伙伴/内部 Agent、chat API）：**73 passed**。

最终全量 sidecar 回归：**1179 passed / 7 failed / 12 skipped**（68.31s，`rtk proxy sidecar/.venv/bin/python -m pytest sidecar/tests -q --tb=line`）。7 项失败均在改动前的 `884fd834d2090cd97edd27cfe46377db52acd7ce` 的 `git archive` 临时源码中复现（7 failed / 3 passed）：

- `test_async_exec::test_start_z3_job_completes` 与三个 `test_logic_tool` 样例：环境缺少 z3。
- `test_runtime_context::test_native_browser_user_agent_matches_platform`：沙箱拒绝 Chromium MachPortRendezvous。
- `test_shell_exec::test_background_descendants_are_cleaned_on_normal_exit`：沙箱拒绝 killpg。
- `test_vision_tool::test_read_file_redirects_image_to_read_image`：既有解码错误提示不含测试要求的 read_image。

## 限制与剩余 planned 工作

本次保留云端 3/本地或 loopback 1 的整轮 run 限额及环境覆盖；同一池满额后仍会排队。第二增量的“会话运行占位与 LLM 请求名额拆分”、loopback 云端代理显式分类、SQLite 后台顺序落盘尚未实施。它们不能与本次阻塞/错误分池修复混同。

没有重启正在使用的主应用或中断用户会话。源码 sidecar 需重启（或完整退出再打开应用）后加载新代码。未以隔离实验替代真实窗口、模型服务商并发能力和 Windows 验收。features.json 不变；用户既有 CEF 测试文档改动保留。
