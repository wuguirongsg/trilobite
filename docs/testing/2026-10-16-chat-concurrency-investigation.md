# 多会话并行卡顿排查（2026-10-16）

状态：VERIFY；已确认阻塞机制及准入配置问题，未修改产品实现。尚未对用户实际卡顿时的运行进程采样，不能宣称已确定该次卡顿的唯一根因。

## 结论与证据

1. **支持异步并发，但同步 I/O 会阻塞所有共享事件循环的会话。** `ChatRunSupervisor.start` 为 run 创建独立 `asyncio.Task`；准入的 Condition 只包短时状态更新，并未包住整个 Agent。可是 `run_chat` 直接进入同步 `_run_workspace_scope` → `_resolve_run_workspace` → `resolve_scope_for_session` → Host 客户端 `requests.get`，没有异步等待或线程卸载。`_run_chat_stream` 的模型绑定回查、项目上下文获取也有同步 Host 调用；Host 默认请求超时为 30 秒。这表示一个请求慢时，其他会话的流消费、定时器和取消处理也会延迟。
2. **存在整轮 run 级并发限制。** `core/chat_admission.py` 按 `provider|base_url` 分池，云端默认 3、本地 provider 或 loopback 地址默认 1，可由 `TLB_CHAT_MAX_CONCURRENCY` 覆盖。本地云端代理也会被按本地限额处理。名额从 reserve 到 supervisor `_run` 的 finally 才释放，涵盖工具执行和授权等待，不只是 LLM HTTP 请求。满池后的会话确实排队到先前 run 结束。
3. **会话模型覆盖未进入准入分池。** `server._start_run` 只传全局 `AgentSettings` 的 provider/base_url；实际推理在 `research_agent._resolve_conversation_llm` 中才应用会话绑定。因此不同会话即使用不同模型服务，也可能错误共用全局默认池；若全局为本地，云端覆盖会话也可能排成单路。
4. **启动时 Git 探测也会阻塞。** `_run_chat_stream` 直接调用 `context/repo_probe.py:probe_repo`，内部依次执行四次 `subprocess.run`，每次超时 3 秒。会话缓存只减少注入内容，并未跳过探测。大仓库或慢磁盘可放大启动卡顿；未测用户卡顿时的实际 Git 耗时。
5. **事件账本有同步热路径，暂不能判为主因。** supervisor 每个事件同步 `get_run`、`append_event`；后者每次连接 SQLite、设置 WAL 并提交事务，之后才通知 SSE 订阅者。SQLite 写锁竞争也会在事件循环中等待。临时空库测 300 次 append：平均 0.35ms、P95 0.50ms、总计 106.1ms（不含 supervisor 额外 get_run）。此结果只说明本机空库下的成本，未证明生产库慢。

前端 `ui/src/components/agent/chatRunClient.ts` 为每个 run 独立消费 SSE，并有 50ms token/thought 合并。检查的主链路未见跨会话全局消费锁；尚未做渲染性能采样，也未验证上游模型网关的并发能力。

## 隔离实验

- 使用仓库 `sidecar/.venv/bin/python`，无真实模型调用、无真实 Host 请求或用户数据写入。
- 调用真实 `research_agent.run_chat` 两次（不同 session）；保留真实工作区解析和 Host 客户端调用链，mock `requests.get` 每次同步等待 250ms，返回无项目绑定；将后续 `_run_chat_stream` 替换为只异步等待 10ms 的生成器，排除模型、工具和前端影响。
- 同时运行一个 `asyncio.sleep(0.02)` 探针：实际在 **529.9ms** 后才恢复，两 run 总耗时 **541.0ms**。两个同步请求按顺序占住同一事件循环，复现跨会话互相阻塞。250ms 为人工注入延迟，不是实测 Host 延迟。
- 既有回归：`rtk proxy sidecar/.venv/bin/python -m pytest sidecar/tests/test_chat_admission.py sidecar/tests/test_chat_run_supervisor.py -q` → **13 passed in 0.74s**。既有测试主要覆盖准入和生命周期，不能排除真实 runner 的同步阻塞。

## 建议修复顺序（planned）

1. 把 Agent 异步主链路上的 Host 请求、Git 探测等阻塞 I/O 改为 await 异步客户端或对窄范围纯 I/O 使用线程卸载；保留权威项目校验和 ContextVar 工作区隔离，不把整个 async generator 盲目搬线程。
2. 准入与实际推理使用同一份已解析的会话 provider/base_url；单独验证 loopback 云端代理策略。区分运行资源限额和 LLM 请求限额，避免授权等待长期占住全部服务商名额。
3. 测量真实运行的事件循环延迟、Host/Git 耗时、池等待、LLM 首 token/流间隔、SQLite 提交成本；按证据决定账本后台顺序写入及前端渲染优化。持久化完成后再广播的可重放语义必须保留。
4. 补不同会话在慢 Host/Git 下仍能输出和取消的回归，以及会话模型覆盖分池回归，再做真实 Tauri 多会话验收。

本次 features.json 不变。未修改既有 `docs/testing/2026-10-12-cef-c1-workspace.md` 用户工作区改动。
