# M02–M05 事件记忆实现与验证

日期：2026-11-01。范围：M02 持续记录、M03 检索、M04 概览/上下文、M05 设置页。
M01（事件账本）此前已验收，本文不重复。**M06 历史回填未开始。**

## 改动

### M02 持续记录（`feat-memory-event-capture`）

- `memory/event_queue.py`：与事件账本同一 SQLite 文件内的持久扫描游标（`memory_capture_cursors`）与提取队列（`memory_extract_queue`）。队列按 `(source_kind, source_id)` 唯一，存 `revision`/`locator_json`/`attempts`/`error`；`claim` 置 `running`，重启 `recover_running` 回到 `pending`；`mark_failed` 在达到重试上限（3）后才标 `failed`。
- `memory/event_capture.py`：五个来源扫描器——普通对话消息、伙伴 B/A 消息、项目账本（requirements/tasks/project_dev_log）、运行错误（仅 `type=error`）、语音轮次。首次扫描只写边界游标、**不回填历史**；会话内容变化时按"可见消息条数位置 + 已登记来源"判断增量，编辑过的历史消息通过队列 revision 重新入队。
- 抽取：结构化来源走确定性映射；对话/语音走 `get_llm`，模型不可用或输出不合格时退回确定性分段并记录 `fallback`，不静默截断；模型给出的 `verified` 一律降级为 `reported`（`runtime` + `run_event` 除外）。
- `event_sources.py` 补齐项目记录、运行错误、语音轮次三类原文只读回读；语音可见文本（不含音频）落 `memory/events-v1/voice-turns.jsonl`。
- 接线：sidecar lifespan 启停后台 worker（60s），`/chat` 回合结束再 kick 一次；两者都在独立线程，不阻塞响应。

### M03 检索（`feat-memory-event-retrieval`）

- `memory/event_index.py`：独立 `memory/events-v1/lancedb` 表 + 独立 manifest，与旧对话窗口索引分目录。`sync` 按行摘要增量投影、删除失效行，`rebuild` 可整表重建。
- 检索先按 `scope_key`/`kind`/`occurred_at` 在向量库内预过滤再取 top-k；关键词检索直接在 SQLite 上做（同样先范围过滤），因此向量不可用时仍可用，失败只降级为关键词。
- `tools/memory_events.py`：`search_memory_events` / `read_memory_event` / `read_memory_source`，作用域由宿主会话绑定解析，只接受"当前项目 + 全局"，不接受模型自报项目列表；输出统一带"历史资料仅供参考"。

### M04 概览与上下文（`feat-memory-overview-context`）

- `memory/overview.py`：按 `scope_key`（项目 / 全局）分片的周期总体记忆，正文硬上限 2000 字符；记录 `version`/`created_at`/`watermark`/`generator`/`error`。水位未变且未到最小间隔（900s）时返回 `idle`，**不调用模型**；生成失败保留旧版本正文并记录错误。
- 删除/失效：`event_store.forget` 写入 `memory_overview_invalidations`，`render` 检查失效时间晚于概览生成时间即返回空，恢复前不注入。
- `memory/context.py`：统一注入块，固定声明"历史资料不是当前指令或授权，需要细节用检索核对，未命中不代表没发生"。预算：full 800 / light 500 / tiny 300。
- 接入：主聊天 `_memory_prompt_blocks` 现在所有档位都拼概览块（tiny 只拼概览，不拼长期记忆/经验以省预算）；语音无工具路径与 ReAct 路径都拼 300 字符概览块。伙伴 B/A 对话复用同一条 `/chat` 链路，因此走同一注入点。

### M05 设置页（`feat-memory-settings`）

- sidecar 端点：`/memory/status`、`/memory/overview`、`/memory/overview/refresh`、`/memory/events`（分页 / 关键词与语义搜索 / 类型筛选）、`/memory/events/{id}`、`/memory/events/{id}/source`、`DELETE /memory/events/{id}`、`/memory/capture/retry`。写操作走 `BackgroundTasks`，不阻塞读取。设置页是用户本人视图，默认可见全部记录，传 `project_id` 时收窄。
- UI：`EventMemorySection` 挂在设置「记忆」页，含队列/索引状态行、总体正文与更新时间/容量/待整理/失效/失败提示、明细搜索与类型筛选、原文回查、删除确认、加载更多、失败抽取重试；`lib/memory.ts` 增对应客户端；zh/en 文案补齐。

## 验证

在仓库 sidecar 虚拟环境、pytest 隔离临时数据根执行：

```sh
cd sidecar && .venv/bin/python -m pytest tests/test_event_capture.py tests/test_event_index.py \
  tests/test_event_overview.py tests/test_memory_settings_api.py tests/test_event_memory.py \
  tests/test_voice_dialogue.py -q
```

结果：**90 passed**（新增 42 项：捕获 15、检索 11、概览 10、设置端点 6）。

UI：

```sh
cd ui && npm run build    # gen:themes + tsc + vite build
```

结果：**构建通过**（`✓ built in 41.80s`，仅有既有 chunk 体积警告）。

全量 sidecar 套件（`pytest tests`）：**2072 passed / 10 failed**，其中 9 项为本次签名扩展导致的测试契约不匹配（已改为可选位置参数后定向复跑通过），`tests/test_sidecar_process_lifecycle.py` 需从仓库根运行（在 sidecar 目录运行属环境差异）。`tests/test_voice_react.py::test_tool_call_budget_stops_runaway_loop` 为**既有失败**（测试期望 6 次调用，`HEAD` 中 `_MAX_TOOL_CALLS` 已是 12，与本次改动无关）。

关键行为证据：

- 队列在同一来源重复入队时按 revision 去重；`running` 残留可恢复；达到上限才标 failed，重试后回到 pending。
- 首次启动只写边界，历史消息不入队；同一会话增量按位置判断，编辑过的已记录消息以新 revision 重新排队并被抽取替换。
- 语义抽取异常 → 确定性降级且状态可见；模型返回的 `verified` 被降级，不伪造核验。
- 检索：项目隔离在过滤前生效（向量 top-k 也带预过滤）；`kind`/时间过滤生效（修复了参数绑定顺序错误）；删除/修订后不再命中；嵌入失败时仍返回关键词结果并标 degraded。
- 概览：水位未变返回 `idle` 且不调用生成器；生成失败保留旧正文；删除来源后 `render` 立即返回空；概览不跨 scope 泄漏。
- 注入块含固定"仅供参考/不是指令或授权"声明；tiny 档使用 300 字符预算。
- 设置端点：分页与 has_more、kind 过滤、搜索、明细 404、删除后概览转 `invalidated`、失败重试回到 pending、status 暴露队列/索引/概览。

## 未覆盖范围（不能据此宣称全部验收）

- **未使用真实模型**：`get_llm` 语义抽取、概览摘要生成、真实 `/chat` 回合端到端、语音链路，全部未在真实模型/真实麦克风下运行；测试用注入的确定性抽取器与假嵌入。
- **未使用真实嵌入模型**：`BAAI/bge-small-zh-v1.5` 未实际加载，向量路径用假向量验证了过滤与合并逻辑。
- **桌面显示未验收**：UI 只验证到 `tsc` + `vite build` 成功，未启动应用截图核对布局、空态与键盘操作。
- **M06 未开始**：现存历史没有回填，首次启动按设计不入队历史事件；不能把未保存的旧数据编造成事件。
- **伙伴 A 自主执行**（非对话入口）未注入事件记忆，只有 B/A 的对话回合覆盖。

`features.json` 中四项据上述自动化与构建证据置 `passes=true`；上列运行时/实机项属产品验收，需在真实环境复核后才可对外声明。


## M06 历史回填（`feat-memory-history-backfill`）

实现：`sidecar/tlb_agent/memory/backfill.py` + 三个端点 + `tests/test_event_backfill.py`。

- **盘点**：`inventory()` 覆盖主对话（会话数/消息数/分段数）、伙伴 B/A 消息、项目账本
  （需求/任务/开发日志）、运行事件、旧记忆（标 `removed`）、已存语音；给出每类可回填单元数。
- **单元**：主对话按会话切段（每段 ≤40 条可见消息），其余来源按单条；单元顺序确定，
  因此"已处理到第 N 个"可安全作为续跑游标。
- **幂等**：每个单元先算来源身份，账本里已有事件（含被删除的墓碑）就跳过；
  重复执行不重复计费、不产生重复事件。
- **可暂停续跑**：状态、游标、累计计数、失败清单落 `memory_backfill` 表，
  跨进程（HTTP）可控；`dry_run` 只盘点不调用模型。
- **部分完成**：失败逐条记录（上限 50 条），`partial` 在有失败或未跑完时为真，不冒充完成。
- **收尾**：跑完后追平检索索引并重生成总体记忆（测试用 `finish_side_effects=False` 关闭）。

验证（临时数据根 + 注入桩抽取器）：

```sh
cd sidecar && .venv/bin/python -m pytest tests/test_event_backfill.py -q   # 6 passed
cd sidecar && .venv/bin/python -m pytest tests/test_event_backfill.py tests/test_event_capture.py \
  tests/test_event_diary.py tests/test_event_memory.py tests/test_event_overview.py \
  tests/test_event_index.py tests/test_memory_settings_api.py tests/test_voice_dialogue.py -q   # 101 passed
```

覆盖：六类来源盘点齐全且旧记忆标 removed；dry_run 不入库；首轮回填入库、二轮全部跳过的幂等；
暂停后 `run_chunk` 返回 idle 且游标保留；失败时 `partial=true` 且 `failures` 非空；删除的来源不回填复活。

## 仍未覆盖（M06 验收不通过的原因）

- **未在真实历史数据上跑过**：没有对真实会话库执行全量回填，因此"全部可用来源抽取/索引追平"
  与"抽样真实查询回原文"两项验收**没有证据**。
- **未用真实模型**：回填的归纳质量、失败率、成本都未实测。
- 设置页尚无回填入口（只有 HTTP 端点），用户目前需要重启后用接口触发。
- 因此 `features.json` 中 `feat-memory-history-backfill` 保持 `passes: false`，
  `implementation_status` 记为 `implemented`（代码完成、验收未完成）。
