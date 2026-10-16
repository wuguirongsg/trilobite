# ADR：多会话同步阻塞与模型分池修复

日期：2026-10-16。状态：第一步 implemented / experimental，第二步 planned。第一步以窄范围 to_thread 复用既有 Host 契约与超时；代码与回归见 `docs/testing/2026-10-16-chat-concurrency-fix.md`，实机窗口仍待重启验收。

## 背景

已隔离复现 run_chat 启动链的同步 Host 请求阻塞共享 asyncio 事件循环；准入却使用全局模型配置，与会话实际推理目标可能不同。

## 决策

先为异步主链引入异步 Host 请求，窄范围卸载同步 Git/文件读取；工作区及模型 ContextVar 继续在 run Task 内绑定/恢复。准入与推理消费同一份已解析的本轮模型快照，普通聊天、伙伴及内部 Agent 启动均覆盖。

首个增量保留整轮 3/1 限额和 loopback 保守分类；后续独立拆分会话执行占位与实际 LLM 请求名额，覆盖嵌套调用、取消和资源上限。暂不重构 SQLite 或新增每会话进程。

## 影响与验收

避免通过提高并发数掩盖事件循环阻塞；线程取消和 ContextVar 传播必须专项验证。详细修改范围、执行顺序、分池规则和验收见 `docs/design/2026-10-16-chat-concurrency-fix.md`。最初设计轮之后已交付第一步，features 不变。
