# 语音机器人接入 Agent 日程工具（REQ-296）

- 日期：2026-11-25
- 范围：`sidecar/tlb_agent/voice/**`（只读工具通道、工具包、提示词），复用 `sidecar/tlb_agent/tools/schedule.py`
- 状态：**experimental**。自动化证据通过，真实麦克风 + 真实模型的原生语音链路未验。

## 改动

| 位置 | 改动 |
| --- | --- |
| `voice/read_tools.py` | 新增 `ScheduleArgs`（继承主 Agent 的 `ManageScheduleArgs`，仅收紧未知字段）；注册 `manage_schedule` 到 `ARGUMENTS` / `DESCRIPTIONS`；`LoadVoiceToolPack` 与 `VOICE_TOOL_PACKS` 新增 `schedule` 包；`invoke` 的 `operation()` 内分派到 `manage_schedule.func` |
| `voice/react.py` | `_PACK_HINTS` 新增 `schedule` 关键词（提醒/日程/每天/每周/schedule/remind 等）；`TOOL_PROMPT` 补一句日程用法 |
| `tests/test_voice_schedule.py` | 新增 11 项用例：schema 同源、包预加载正反例、授权口径、preview→create→list→pause/resume→delete 真实落库、错误如实回传 |

## 关键决策

1. **schema 复用而非复制**：`ScheduleArgs` 继承 `ManageScheduleArgs`，字段集合断言相等。日程是同一张表同一语义，两套定义迟早漂移。
2. **按需加载，不进常驻核心工具**：日程 schema 字段多，常驻会挤占每轮 prefill；改为独立 `schedule` 包 + 关键词预加载，用户说“明天九点提醒我”时自动命中。
3. **不新增强制审批弹窗**：`approval_rules.assess("manage_schedule", ...)` 返回 `None`（未覆盖），主 Agent 侧也不在 `AUTH_REQUIRED_TOOLS`。语音侧若单独加弹窗，两条通道对同一动作会给出相反结论。测试锁定这一口径；若日后要收紧（例如 `action_kind="script"` 必须点按），只需改 `_VOICE_AUTH_REQUIRED` 或审批表，测试会提示口径变化。
4. **不走 worker 子进程**：`run_now` 需要在运行中的事件循环里派发执行任务，`asyncio.to_thread` 会失败；本地 SQLite 写入是毫秒级，直接在 `operation()` 内同步调用。
5. **自然语言时间不由工具兜底**：`parse_ts` 不接受“下周三 09:00”，工具描述明确要求模型自己换算成带偏移的 ISO8601，解析不出来就问，不猜。这条是在实测中发现并写进描述的（首次 preview 用例即因此返回 `schedule_time_invalid`）。

## 验证

```
cd sidecar
.venv/bin/python -m pytest tests/test_voice_schedule.py -q          → 11 passed
.venv/bin/python -m pytest tests/test_voice_*.py -q                 → 462 passed
.venv/bin/python -m pytest tests/test_voice_read_tools.py tests/test_voice_react.py \
    tests/test_agent_schedule.py tests/test_voice_dialogue.py \
    tests/test_voice_tool_context.py -q                             → 92 passed
```

## 未验（不影响上述结论，但不能当成已通过）

- 真实麦克风 + 真实模型的端到端语音：模型是否会在“提醒我”这类话上选择加载 `schedule` 包、是否会正确换算相对时间，只能实机观察。
- 语音创建的日程到点触发后的语音播报链路（`voice.announce`，0.4.122 已单独交付）与本次接入的组合行为。
- Windows / 非 macOS 平台。

## 已知既有局限（本次未改）

主 Agent 的 `manage_schedule` 函数签名有 `retryable` / `retry_reason` / `retry_max`，但 `ManageScheduleArgs`（args_schema）里没有这三个字段。经 `@tool(args_schema=...)` 校验后这些参数拿不到模型给的值，等于恒为默认（`retryable=False`）。语音侧继承同一 schema，因此行为一致、不加剧问题；修它属于主 Agent 范围，未在本轮擅自改动。
