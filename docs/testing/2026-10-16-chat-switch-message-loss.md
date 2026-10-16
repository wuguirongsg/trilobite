# 并行会话切换后回复消失

状态：implemented / experimental。用户明确反馈“切换会话后，回复消失或变少”；已复现并修复对应前端覆盖路径，真实应用重载后的用户验收待做。

## 原因

`HistoryPanel.handleSelect` 每次点击都 `loadConvMessages`，随后 `openConversation` 把磁盘数组传给 `agentStore.selectConversation`。旧版 selectConversation 会直接替换已有消息数组。

后台 Agent 的回复仍在内存持续更新，磁盘只在部分时机保存。因此切回时可能读到更短的回复，甚至读到不含本轮助手占位消息的旧历史。占位消息的 messageId 被移除后，`chatRunClient.patchTarget` 无法再匹配消息，后续 token 虽被消费也不再追加，终态保存又可能把这个不完整数组写回历史。

这是已证实的前端数据覆盖，不是此次检查中发现的 SQLite seq 冲突。没有据此宣称用户此前所有缺失回复都仍在后端账本中，也未改写用户现有对话数据。

## 修改

- store 的 selectConversation 只选择缓存消息；传入快照仅用于初始化空且未运行的会话。已经加载的内容和活动 run 不允许被导航动作替换，明确内容修改仍走 setMessages。
- 历史列表统一通过 openConversation 打开；已有内存内容不重复读盘。冷加载期间若后台流先创建/更新了会话，store 在最终选择时仍保留最新内容。
- 项目会话入口同样优先内存，并返回选择后 store 的真实消息，避免把异步读取的旧数组重新交给调用方。
- 不仅保护 running 状态：磁盘读取返回时 run 可能已经完成，因此已完成的内存回复也受保护。

## 验证

先补两项回归运行旧实现：两者均失败——双会话交错输出/切回后，助手 target messageId 为 undefined；已完成回复也被旧 user-only 数组替换。应用修复后通过。

新增共 6 项测试覆盖：双会话真实 stream 消费、切换时保留 target id/前后文本与终态保存、完成后的旧快照、缓存会话无需读盘、冷加载与后台输出交错、首次加载、项目入口返回最新内存消息。

- 四个相关测试文件：33 passed。
- 全量前端：54 files / 439 tests passed。
- `tsc --noEmit`：通过。
- `npm run build`：通过（Vite 45.07s；保留既有 bundle 大小/动态导入等 advisory）。
- `git diff --check`：通过。

前端测试使用隔离 store 和可控制 SSE/磁盘延迟，不调用真实模型或写入用户历史。

## 生效与范围

旧运行实例需要重新加载前端代码；本仓 `no-watch` 模式关闭 HMR/文件监听，仅刷新页面可能仍使用 Vite 转换缓存，应在现有运行结束后重启前端服务/主应用。不主动中断用户正在进行的会话。

本次防止继续覆盖，未自动恢复此前已被覆盖的历史；需要恢复时应先只读核对对应 run 账本，不能盲目用旧快照覆盖当前对话。未修改后端并发修复、features 状态或无关侧栏/CEF 工作区改动。
