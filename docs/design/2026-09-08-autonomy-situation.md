# 自主情境图（World Now）

- **状态**：experimental（第一版已实现）
- **日期**：2026-09-08
- **原则**：自主层的第一产物是可追溯的当下世界快照，不是待办清单。

## 目标

防止智能体只靠预训练知识问答。收集到的对话、工具、测试、以及以后的网络/工作区/物理传感，默认写成**观察**；只有需要再取证的条目才进入议程。行动是次要下游。

## 这版做了什么

1. 所有 `PerceptEvent` 仍写入事件日志并更新驱动。
2. 只有 `dedupe_key` 以 `test-run:` 开头的事件会形成候选并晋升为 `GoalSeed`。聊天工具报错/搜索命中不再变成「待处理」。
3. `/autonomy/state` 增加 `situation`：最近 24 小时去重事实、通道覆盖（有观察 / 安静 / 未接入）、记录数与缺口数。编译是机械的，不调用 LLM。
4. 自主面板主视图改为情境图；底部状态不再把聊天噪声计为 `CANDIDATES`。

## 未做（有意）

- 网络订阅、工作区文件变更、摄像头/麦克风传感器（通道显示为「未接入」缺口）。
- 用 LLM 写情境摘要。
- 兴趣门控 / 动态系统提示词。
- 自动清理已经持久化的历史议程条目（UI 会把非 `test-run:` 目标隐藏）。

## 数据

```text
situation
- window_seconds
- facts[]: channel, kind, summary, evidence_ref, occurrences, freshness, disposition
- channels[]: source, coverage (active|quiet|unplugged), last_observed_at
- recorded_count / stale_count / gap_count
```

`disposition=recorded` 表示只记住；`investigable` 表示当前允许进入有界观察。
