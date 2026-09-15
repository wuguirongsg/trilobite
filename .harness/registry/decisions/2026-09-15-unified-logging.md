# 统一日志与可观测性契约

- 日期：2026-09-15
- 状态：Accepted（配合 Sprint「可观测性与统一日志」）
- 范围：定义 Host(Rust) / Sidecar(Python) / UI(WebView) 三层日志的落盘目录、JSONL schema、关联字段、脱敏与轮转保留规则。具体接线见 `feat-host-logging` / `feat-sidecar-logging` / `feat-ui-logging`。

## 目录布局

```
<数据根>/logs/
  host/trilobite.jsonl
  sidecar/trilobite.jsonl
  ui/trilobite.jsonl
```

- 数据根解析沿用 `tlb_agent.core.paths.data_root()`（`TRILOBITE_DATA_DIR` → `TLB_APP_DATA_DIR` → `~/.trilobite`）。
- 每层各自目录，互不写对方文件；UI 通过 Host command 转发后由 Host 写入 `ui/`。

## JSONL Schema（schema_version = 1）

每行一个 JSON 对象，字段：

| 字段 | 必填 | 说明 |
|------|------|------|
| `schema_version` | 是 | 整数，当前为 1；不兼容变更时递增 |
| `ts` | 是 | ISO-8601 本地时间（含时区） |
| `level` | 是 | `DEBUG`/`INFO`/`WARNING`/`ERROR`/`CRITICAL` |
| `source` | 是 | `host` / `sidecar` / `ui` |
| `logger` | 是 | 模块或组件名 |
| `message` | 是 | 已脱敏的文本 |
| `session_id` | 否 | 应用会话 / conversation id |
| `run_id` | 否 | chat run / 子进程运行的取消句柄 |
| `conversation_id` | 否 | 对话 id |
| `project_id` | 否 | 项目 id |
| `generation_id` | 否 | 当前 active UI 代际 |
| `event` | 否 | 结构化事件名（如 `sidecar.startup`） |
| `data` | 否 | 结构化附加信息（须已脱敏） |
| `exc` | 否 | 异常堆栈（已脱敏） |

未知字段允许追加，但不得删除或改名既有必填字段。

## 脱敏规则

以下内容在任何字段（含 message/data/exc）落盘前必须替换为 `[REDACTED]`：

- `api_key` / `apikey` / `api-key`、`authorization`、`bearer <...>`、`token`、`password` / `passwd`、`secret` 等键值对。
- 形如 `sk-...` 的密钥字面量。
- Keychain/凭据值、请求头中的 Authorization。

规则同样适用于 Host 与 UI 转发内容。

## 轮转与保留

- 单文件按大小轮转：`MAX_BYTES = 5 MiB`，`BACKUP_COUNT = 5`（即每层最多保留 6 个文件，约 30 MiB）。
- Host 与 Python 使用同一组常量；UI 不自行落盘。

## 关联

- UI 发起的 chat 请求携带 `session_id`(conversation) / `run_id` / `turn_id`；Host 启动子进程时注入 `generation_id` / 数据根。
- 三层日志行尽量带上各自可得的关联 id；缺失时省略该字段而不是写空串或报错。
- 关联 id 不得包含凭据；不得把 API key 当作 id 传递。

## Agent 访问

- Host 提供只读查询（`feat-log-reader-api`）：`source` / `level` / `since` / `pattern` / `limit`，keyset 分页，禁止全量加载。
- Sidecar 暴露 `read_logs` 工具供 Agent 按需读取；结果标注数据源与时间范围。
- `feat-log-error-sensor` 将 error/critical 日志（有界、去重）接入自主事件，仅形成观察/议程候选，不触发外部副作用。

## 明确不做

- 不记录用户消息全文、文件内容、凭据明文。
- 不把日志写进用户工作区（Vault），只写数据根。
- 不以日志替代已有 SQLite 运行账本（`trilobite-chat/runs.db`）与自主事件库。
