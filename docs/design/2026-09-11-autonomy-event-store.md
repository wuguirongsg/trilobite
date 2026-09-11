# 自主事件存储与观察详情页

- **状态**：planned（2026-09-11 用户确认，登记为 Phase 5）
- **日期**：2026-09-11
- **关联**：`feat-autonomy-situation`、`feat-autonomy-web-world`、`feat-chat-world-grounding`、`feat-autonomy-long-run-hardening`
- **原则**：原始观察是可追溯的审计资产，保留策略是产品能力，不是实现细节。

## 背景与问题

当前自主层的事件存储是扁平 append-only 文件：

- 事件：`<TLB_APP_DATA_DIR>/trilobite-autonomy/events.jsonl`
- 运行态：`<...>/reflex-state.json`（整个 JSON 全量重写）
- 测试失败日志：`<...>/test-logs/*.log`

限制来自实现而非需求：

1. `_compact_history` 每次 `tick()` 读取整个 `events.jsonl`，超过 200 行就整体重写（`sidecar/tlb_agent/autonomy/runtime.py:897-900`）。
2. `_load_recent_events` 每次取快照逐行扫全文件（`runtime.py:616-632`），UI 每 15 秒轮询一次 `/autonomy/state`。

因此 `feat-autonomy-long-run-hardening` 把事件保留上限定在 200 条，仅为兜住"扁平文件 + 全量重写"的资源成本。这带来两个后果：

- 早期观察被物理覆盖，无法回看，违背设计文档"原始事件保留为可下钻的审计记录"（`docs/superpowers/specs/2026-09-05-autonomy-control-center-design.md:9`）。
- 自主面板的"观察"区只能展示最近 12 条、且只显示两行摘要（`ui/src/components/agent/AutonomyDashboard.tsx:157-213`），无法查看具体详情。
- `consult_world` 读取 24h `snapshot.situation`（`sidecar/tlb_agent/tools/world_tools.py:23`），历史观察一多就查不到。

## 目标

1. 事件写入 sidecar 自有的 SQLite，移除全量重写与 200 条上限。
2. 保留策略：保留最近 2 年，且总量不超过 10 万条。
3. 提供分页、可筛选的观察详情页，作为一级应用视图。
4. `consult_world` 支持按时间范围查询历史观察。

## 非目标

- 不迁移 Rust 的 `trilobite.db`（项目/工作区元数据），不破坏"Rust 单写入"边界。
- 不把 `reflex-state.json`（drives/candidates/cooldown 运行态）迁入 SQLite，本次只改事件流。
- 不引入向量检索；关键词检索用 SQLite FTS5。
- 不做观察的编辑或删除（只读审计）。

## 存储设计

数据库位置：`<TLB_APP_DATA_DIR>/trilobite-autonomy/events.db`，由 sidecar 单进程独占，WAL 模式。

```sql
CREATE TABLE IF NOT EXISTS percept_events (
  id                 TEXT PRIMARY KEY,
  source             TEXT NOT NULL,
  kind               TEXT NOT NULL,
  summary            TEXT NOT NULL DEFAULT '',
  salience           REAL NOT NULL DEFAULT 0,
  novelty            REAL NOT NULL DEFAULT 0,
  confidence         REAL NOT NULL DEFAULT 0,
  cost               REAL NOT NULL DEFAULT 0,
  risk               REAL NOT NULL DEFAULT 0,
  dedupe_key         TEXT NOT NULL DEFAULT '',
  payload_ref        TEXT NOT NULL DEFAULT '',
  related_goal_ids   TEXT NOT NULL DEFAULT '[]',   -- JSON 数组
  observed_at        REAL NOT NULL,
  ingested_at        REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_observed
  ON percept_events(observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_source_observed
  ON percept_events(source, observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_dedupe
  ON percept_events(dedupe_key, observed_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS percept_events_fts
  USING fts5(summary, content='percept_events', content_rowid='rowid',
             tokenize='trigram');
```

- 写入：`ingest()` 一条 `INSERT`，不再整文件重写。
- `trigram` 分词支持中文子串匹配（SQLite ≥ 3.34）。若运行环境缺少 FTS5/trigram，回退到 `summary LIKE '%query%'` 并记录一次能力告警。
- FTS 与主表用触发器同步（insert/delete）。

## 保留策略

常量：`RETENTION_DAYS = 730`、`MAX_EVENTS = 100_000`。

- 语义：**任一上限超出即裁剪**，即最终规模 = `min(最近 2 年, 最近 10 万条)`。
- 裁剪时机：由 `tick()` 触发但**节流为最多每小时一次**（记录 `last_prune_at`），避免每次写入做全表计数。
- 裁剪语句：
  ```sql
  DELETE FROM percept_events WHERE observed_at < :cutoff;      -- 2 年
  DELETE FROM percept_events WHERE id IN (                       -- 超量最旧
    SELECT id FROM percept_events ORDER BY observed_at ASC
    LIMIT :excess
  );
  ```
- `test-logs/*.log` 同步裁剪：删除 `observed_at` 已超 2 年、且 `<events.db>` 中不再有引用的事件对应日志文件。

> 待确认：`2 年` 是否应可配置（设置页）或先硬编码。

## 读写路径改造

`sidecar/tlb_agent/autonomy/`：

- 新增 `event_store.py`：`EventStore` 封装连接、schema、`insert()`、`recent(limit)`、`query(from,to,source,kind,q,cursor,limit)`、`prune()`、`migrate_jsonl()`。
- `runtime.py`：
  - `ingest()` 改为 `EventStore.insert()`，删除 `events_path` 的 append/重写逻辑。
  - `_load_recent_events(limit)` 改为 `EventStore.recent(limit)`，签名不变，`compile_situation` 无需改动。
  - `_compact_history` 移除 JSONL 重写，改为调用节流后的 `EventStore.prune()`；`seen_counts`/`cooldown`/goals 的裁剪保留。
- `situation.py` 不变（仍编译最近窗口内的事实，用于主视图与自动注入的低延迟路径）。

## API

新增在 `sidecar/tlb_agent/server.py`：

```
GET /autonomy/events
  ?from=<epoch>&to=<epoch>
  &source=web,tool,...
  &kind=new_evidence,...
  &disposition=recorded|investigable
  &q=<keyword>
  &limit=<1..200, default 50>
  &cursor=<opaque>            # keyset 游标
→ { items: PerceptEvent[], next_cursor: string | null, total_estimate?: number }
```

- 鉴权从简：
  - `source/kind` 多值。
  - `disposition` 由 `dedupe_key` 前缀推导（`test-run:` → `investigable`），在 SQL 层的 `WHERE dedupe_key LIKE 'test-run:%'`。
- 分页用 **keyset（`observed_at DESC, id DESC`）**，游标编码 `base64(observed_at|id)`；不使用 `OFFSET`。
- `total_estimate` 仅在无关键词/无游标时返回，避免每次全表计数。

## consult_world 改造

`sidecar/tlb_agent/tools/world_tools.py` 与 `world_context.py`：

- 工具签名扩为：`consult_world(query: str, days: int = 7, k: int = 5)`。
  - `days`：查询时间范围，最近 N 天，默认 7，上限例如 730。
  - `k`：返回条数，默认 5，最多 8（保持现状）。
- `consult_facts` 改为从 `EventStore` 取 `source='web'`、时间范围内的候选，再做现有的 topic/token 打分排序（无需一次性把全部观察读进内存）。
- **自动注入 `select_for_chat` 不变**：仍只用最近窗口（`snapshot.situation`），保证对话低延迟与新鲜度。仅显式 `consult_world` 下钻历史。
- 更新系统提示中关于 `consult_world` 的说明，加入"可选时间范围/不指定默认最近 7 天"。

## UI：观察详情页（面板入口 + 全屏 overlay）

不改左侧一级导航、不新增 `AppView`。观察是 Runtime 的从属视图，只从自主面板进入，用应用级全屏 overlay 打开，关闭后回到原来的面板/视图。

**入口**：`AutonomyDashboard.tsx` 观察区头部把右侧"最近 24 小时"文字改为可点击「最近 24 小时 · 查看全部 →」，调用 `uiStore.openObservations()`。

**全屏 overlay**：与 `SearchPanel` 同级的应用级浮层模式（`fixed inset-0`），状态放 `uiStore`。

- `ui/src/stores/uiStore.ts`：新增 `observationsOpen: boolean` 与 `openObservations()` / `closeObservations()`。
- `ui/src/App.tsx`：在全局弹窗区渲染 `<ObservationsOverlay />`（受 `observationsOpen` 控制）。
- `ui/src/i18n/locales/*.json`：新增观察页文案（不新增 `nav.observations`）。
- Esc 关闭 + 点遮罩关闭，与现有 overlay 一致。

`ObservationsOverlay` 结构：

```
观察                                   [刷新]
[最近 24h | 7d | 30d | 自定义 ▾] [通道 ▾] [类型 ▾] [搜索…]
今天
├ 网络 · new_evidence        22:01  新鲜
│ [ai/Hacker News AI] For safety: Keep AI lonely
│ 已记录 · 出现 3 次 · confidence 85%
│ ↗ 打开来源
昨天
├ ...
                            [加载更多 / 无限滚动]
```

- 列表项展示全部可用字段；点开可展开完整 `summary` 与信号值（salience/novelty/confidence/risk）。
- `evidence_ref` 按类型给动作：`http(s)` → 系统浏览器；文件路径 → 工作区打开；`test-log:` → 打开日志。
- 游标分页，滚动到底自动取下一页；筛选/搜索变化时重置游标。
- 空态/加载态/`sidecar` 离线态与现有自主面板保持一致。

## 迁移

- `EventStore` 初始化时，若存在 `events.jsonl`：
  1. 逐行解析并按 `id` 去重（`INSERT OR IGNORE`）导入；
  2. 完成后把文件重命名为 `events.jsonl.migrated-<timestamp>`（保留审计，不删除）。
- 迁移幂等：重复启动不会重复导入；成功后主流程只读 DB。
- 既有测试 `sidecar/tests/test_autonomy_hardening.py:61-64` 断言 `events.jsonl` 行数，需改为断言 DB 行数/裁剪行为。

## 影响面（预计改动文件）

Sidecar：
- 新增 `sidecar/tlb_agent/autonomy/event_store.py`
- 改 `sidecar/tlb_agent/autonomy/runtime.py`、`situation.py`（如需 fact 补字段）、`world_context.py`
- 改 `sidecar/tlb_agent/tools/world_tools.py`、`tools/registry.py`（如签名影响 catalog）
- 改 `sidecar/tlb_agent/server.py`
- 测试：`tests/test_autonomy_event_store.py`（新）、`test_autonomy_hardening.py`、`test_autonomy_situation.py`、`test_autonomy_world_context.py`

UI：
- 新增 `ui/src/components/observations/ObservationsOverlay.tsx`
- 新增 `ui/src/lib/observations.ts`（API + 游标封装）
- 改 `ui/src/components/agent/AutonomyDashboard.tsx`、`ui/src/App.tsx`、`ui/src/stores/uiStore.ts`、i18n
- 测试：观察页/筛选/分页/证据跳转

## 验收标准

1. 事件写入 SQLite；删除 `events.jsonl` 全量重写逻辑；`ingest`/`snapshot` 不随历史增长变慢。
2. 裁剪满足 `min(2 年, 10 万条)`；`tick` 不再每次读整文件。
3. 观察页可按时间范围/通道/关键词筛选，游标分页稳定，能打开百万条量级中的任意页（受 10 万上限约束）。
4. `consult_world(query, days, k)` 能取回指定时间范围的历史网络观察；不指定时默认最近 7 天。
5. 旧 `events.jsonl` 自动迁移且幂等；迁移失败不丢数据（原文件保留）。
6. 现有自主主流程、对话自动注入行为和性能不回归。

## 已确认决策（2026-09-11）

1. **页面归属**：仅从自主面板入口进入的**全屏 overlay**，不进左侧一级导航。
2. **保留可配置**：2 年 / 10 万条先**硬编码常量**，后续需要再抽设置页。
3. **consult_world 参数**：用 `days` 天数（默认 7），对 LLM 更友好。
4. **排期**：新建独立阶段 **Phase 5 · 自主事件存储与观察详情** 并登记到 `features.json`；Phase 4 未完成项作为外部环境阻塞保留。

## 功能拆分（登记到 features.json）

| id | 说明 | 依赖 |
|----|------|------|
| `feat-autonomy-event-store` | 事件迁入 sidecar 自有 SQLite（schema/索引/FTS）；替换 JSONL 全量重写；旧 `events.jsonl` 幂等迁移 | — |
| `feat-autonomy-event-retention` | `min(2 年, 10 万条)` 节流裁剪；test-logs 同步清理 | `feat-autonomy-event-store` |
| `feat-autonomy-events-api` | `GET /autonomy/events` 游标分页 + 时间/通道/类型/关键词筛选 | `feat-autonomy-event-store` |
| `feat-autonomy-observations-page` | 面板「查看全部」入口 + 全屏观察详情页（筛选/搜索/证据跳转） | `feat-autonomy-events-api` |
| `feat-world-consult-time-range` | `consult_world(query, days, k)` 改查 DB 历史；自动注入仍走最近窗口 | `feat-autonomy-event-store` |
