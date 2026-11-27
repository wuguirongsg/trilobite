//! 应用事件日志（事件发布端的权威存储）。
//!
//! 设计初衷是**发布订阅**：事件是本机真实发生的事实，由订阅者（后期神经中枢 /
//! 智能体）各自决定关注什么、要不要消费。由此推出三条硬约束：
//!
//! 1. **生产端只记录事实，不做语义归纳**。谁都不能替订阅者下结论，所以事件类型是
//!    固定白名单、描述由模板确定性渲染，全程不调用模型。
//! 2. **顺序只看 `seq`**。`occurred_at` 只用于展示与筛选：同秒并发、跨进程写入时
//!    时间戳排不出稳定顺序，而自增 `seq` 是表结构的一部分，事后补要重建表回填。
//! 3. **可重放**。append-only，消费者按 `event_id` 幂等去重，投递语义是
//!    at-least-once；日志保留策略是热日志 + 归档，不做删除（删了就没法回放）。
//!
//! 明确不做：事件语义抽取、跨进程投递、失败重试队列、exactly-once。
//!
//! `description` 是**派生展示字段**（由 `type` + `payload` 渲染，alter 它不影响语义），
//! 订阅者只读 `type` 与 `payload`，不要去解析自然语言。

use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

use chrono::Utc;
use rusqlite::{params, params_from_iter, types::Value as SqlValue, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};

/// 单条事件 payload 的结构版本。订阅者遇到更高的版本应忽略未知字段而非报错。
pub const EVENT_SCHEMA_VERSION: i64 = 1;

/// 事件类型白名单（点分命名空间）。前缀即订阅者使用的过滤粒度。
pub mod kind {
    // 对话生命周期
    pub const CONVERSATION_STARTED: &str = "conversation.started";
    pub const CONVERSATION_FINISHED: &str = "conversation.finished";
    // 日程（定时任务）执行
    pub const SCHEDULE_RUN_STARTED: &str = "schedule.run_started";
    pub const SCHEDULE_RUN_FINISHED: &str = "schedule.run_finished";
    // 设置项
    pub const SETTINGS_CHANGED: &str = "settings.changed";
    // 工作区文件
    pub const WORKSPACE_FILE_CREATED: &str = "workspace.file_created";
    pub const WORKSPACE_FILE_UPDATED: &str = "workspace.file_updated";
    pub const WORKSPACE_FILE_DELETED: &str = "workspace.file_deleted";
    pub const WORKSPACE_FILE_RENAMED: &str = "workspace.file_renamed";
    // 项目实体
    pub const REQUIREMENT_CREATED: &str = "project.requirement_created";
    pub const REQUIREMENT_UPDATED: &str = "project.requirement_updated";
    pub const TASK_CREATED: &str = "project.task_created";
    pub const TASK_UPDATED: &str = "project.task_updated";
}

/// 白名单：不在其中的类型一律拒绝写入，避免契约漂移。
pub const KNOWN_KINDS: &[&str] = &[
    kind::CONVERSATION_STARTED,
    kind::CONVERSATION_FINISHED,
    kind::SCHEDULE_RUN_STARTED,
    kind::SCHEDULE_RUN_FINISHED,
    kind::SETTINGS_CHANGED,
    kind::WORKSPACE_FILE_CREATED,
    kind::WORKSPACE_FILE_UPDATED,
    kind::WORKSPACE_FILE_DELETED,
    kind::WORKSPACE_FILE_RENAMED,
    kind::REQUIREMENT_CREATED,
    kind::REQUIREMENT_UPDATED,
    kind::TASK_CREATED,
    kind::TASK_UPDATED,
];

/// 建表语句。由 `commands::projects::migrate` 在打开 `trilobite.db` 时执行，
/// 保证所有走 `open_trilobite_db` 的路径都拿到同一张表。
pub const DDL: &str = r#"
CREATE TABLE IF NOT EXISTS app_events (
    seq             INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id        TEXT    NOT NULL UNIQUE,
    type            TEXT    NOT NULL,
    description     TEXT    NOT NULL DEFAULT '',
    occurred_at     INTEGER NOT NULL,
    recorded_at     INTEGER NOT NULL,
    actor           TEXT    NOT NULL DEFAULT 'system',
    project_id      TEXT,
    conversation_id TEXT,
    refs_json       TEXT    NOT NULL DEFAULT '{}',
    payload_json    TEXT    NOT NULL DEFAULT '{}',
    schema_version  INTEGER NOT NULL DEFAULT 1,
    causation_id    TEXT,
    correlation_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_app_events_type ON app_events(type, seq);
CREATE INDEX IF NOT EXISTS idx_app_events_project ON app_events(project_id, seq);
CREATE INDEX IF NOT EXISTS idx_app_events_time ON app_events(occurred_at);
"#;

/// 事件的产生者。订阅者常用它过滤掉「自己引起的动作」。
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Actor {
    /// 用户在界面上的操作
    User,
    /// 智能体通过工具/接口产生的写入
    Agent,
    /// 日程定时任务自动触发
    Schedule,
    /// 运行时自身（对话跑完、状态落库等）
    Runtime,
    /// 系统内部维护动作
    System,
}

impl Actor {
    pub fn as_str(self) -> &'static str {
        match self {
            Actor::User => "user",
            Actor::Agent => "agent",
            Actor::Schedule => "schedule",
            Actor::Runtime => "runtime",
            Actor::System => "system",
        }
    }
}

/// 读出的事件。字段名对前端下成 camelCase，`type` 保持关键字原样。
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AppEvent {
    /// 全局单调序号：**唯一的顺序来源**。
    pub seq: i64,
    pub event_id: String,
    #[serde(rename = "type")]
    pub kind: String,
    /// 派生展示字段，由 type + payload 渲染；不参与订阅判断。
    pub description: String,
    /// 事件真实发生的时刻（Unix 秒），仅用于展示与筛选。
    pub occurred_at: i64,
    /// 落库时刻。与 occurred_at 的差值可用来观察写入延迟。
    pub recorded_at: i64,
    pub actor: String,
    pub project_id: Option<String>,
    pub conversation_id: Option<String>,
    /// 可回读的实体句柄（ID / 路径），订阅者拿它去取原始数据。
    pub refs: Value,
    /// 事件自身的属性（outcome、old→new、bytes 等）。
    pub payload: Value,
    pub schema_version: i64,
    pub causation_id: Option<String>,
    pub correlation_id: Option<String>,
}

/// 待写入事件。使用构造器按需补字段，避免调用点写一长串 Option。
pub struct NewEvent<'a> {
    pub kind: &'a str,
    pub actor: Actor,
    /// 幂等来源键：同一动作重放时保持稳定（不能用时间戳）。
    pub key: String,
    pub project_id: Option<String>,
    pub conversation_id: Option<String>,
    pub refs: Value,
    pub payload: Value,
    pub causation_id: Option<String>,
    pub correlation_id: Option<String>,
}

impl<'a> NewEvent<'a> {
    pub fn new(kind: &'a str, actor: Actor, key: impl Into<String>) -> Self {
        Self {
            kind,
            actor,
            key: key.into(),
            project_id: None,
            conversation_id: None,
            refs: Value::Object(Map::new()),
            payload: Value::Object(Map::new()),
            causation_id: None,
            correlation_id: None,
        }
    }

    pub fn project(mut self, id: impl Into<String>) -> Self {
        self.project_id = Some(id.into());
        self
    }

    pub fn conversation(mut self, id: impl Into<String>) -> Self {
        self.conversation_id = Some(id.into());
        self
    }

    pub fn refs(mut self, refs: Value) -> Self {
        self.refs = refs;
        self
    }

    pub fn payload(mut self, payload: Value) -> Self {
        self.payload = payload;
        self
    }

    pub fn correlation(mut self, id: impl Into<String>) -> Self {
        self.correlation_id = Some(id.into());
        self
    }
}

/// 事件查询条件（前端面板与 sidecar 订阅者共用）。
#[derive(Debug, Default, Clone, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct EventFilter {
    /// 只要 seq 大于它的事件（订阅者的位点）。
    pub after_seq: Option<i64>,
    /// 精确类型过滤。
    pub types: Vec<String>,
    /// 前缀过滤，例如 `project.` 或 `workspace.`（订阅者按命名空间关注）。
    pub type_prefix: Option<String>,
    pub project_id: Option<String>,
    pub actor: Option<String>,
    pub since: Option<i64>,
    pub until: Option<i64>,
    /// 上限 500，默认 100。
    pub limit: Option<i64>,
    /// `asc`（默认，按 seq 正序回放）或 `desc`（面板最新在前）。
    pub order: Option<String>,
}

/// 写入一条事件。返回 `Ok(None)` 表示这个 `event_id` 已存在（幂等命中）。
pub fn record(conn: &Connection, ev: NewEvent<'_>) -> Result<Option<AppEvent>, String> {
    if !KNOWN_KINDS.contains(&ev.kind) {
        return Err(format!("未知事件类型: {}", ev.kind));
    }
    let event_id = event_id_for(ev.kind, &ev.key);
    let now = Utc::now().timestamp();
    let description = describe(ev.kind, &ev.payload);
    let refs_json = serde_json::to_string(&ev.refs).unwrap_or_else(|_| "{}".into());
    let payload_json = serde_json::to_string(&ev.payload).unwrap_or_else(|_| "{}".into());
    let inserted = conn
        .execute(
            "INSERT OR IGNORE INTO app_events
               (event_id, type, description, occurred_at, recorded_at, actor,
                project_id, conversation_id, refs_json, payload_json,
                schema_version, causation_id, correlation_id)
             VALUES (?1, ?2, ?3, ?4, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12)",
            params![
                &event_id,
                ev.kind,
                description,
                now,
                ev.actor.as_str(),
                ev.project_id,
                ev.conversation_id,
                refs_json,
                payload_json,
                EVENT_SCHEMA_VERSION,
                ev.causation_id,
                ev.correlation_id,
            ],
        )
        .map_err(|e| format!("写事件失败: {e}"))?;
    if inserted == 0 {
        return Ok(None);
    }
    conn.query_row(
        "SELECT seq, event_id, type, description, occurred_at, recorded_at, actor,
                project_id, conversation_id, refs_json, payload_json,
                schema_version, causation_id, correlation_id
           FROM app_events WHERE event_id = ?1",
        params![event_id],
        row_to_event,
    )
    .optional()
    .map_err(|e| format!("读回事件失败: {e}"))
}

/// 按条件读事件。`after_seq` + 正序就是订阅者的增量拉取。
pub fn list(conn: &Connection, filter: &EventFilter) -> Result<Vec<AppEvent>, String> {
    let mut sql = String::from(
        "SELECT seq, event_id, type, description, occurred_at, recorded_at, actor,
                project_id, conversation_id, refs_json, payload_json,
                schema_version, causation_id, correlation_id
           FROM app_events",
    );
    let mut clauses: Vec<String> = Vec::new();
    let mut args: Vec<SqlValue> = Vec::new();

    if let Some(after) = filter.after_seq {
        clauses.push("seq > ?".to_string());
        args.push(SqlValue::Integer(after));
    }
    if !filter.types.is_empty() {
        let placeholders = vec!["?"; filter.types.len()].join(",");
        clauses.push(format!("type IN ({placeholders})"));
        for t in &filter.types {
            args.push(SqlValue::Text(t.clone()));
        }
    }
    if let Some(prefix) = filter.type_prefix.as_deref().map(str::trim) {
        if !prefix.is_empty() {
            clauses.push("type LIKE ?".to_string());
            args.push(SqlValue::Text(format!("{prefix}%")));
        }
    }
    if let Some(pid) = filter.project_id.as_deref().map(str::trim) {
        if !pid.is_empty() {
            clauses.push("project_id = ?".to_string());
            args.push(SqlValue::Text(pid.to_string()));
        }
    }
    if let Some(actor) = filter.actor.as_deref().map(str::trim) {
        if !actor.is_empty() {
            clauses.push("actor = ?".to_string());
            args.push(SqlValue::Text(actor.to_string()));
        }
    }
    if let Some(since) = filter.since {
        clauses.push("occurred_at >= ?".to_string());
        args.push(SqlValue::Integer(since));
    }
    if let Some(until) = filter.until {
        clauses.push("occurred_at <= ?".to_string());
        args.push(SqlValue::Integer(until));
    }
    if !clauses.is_empty() {
        sql.push_str(" WHERE ");
        sql.push_str(&clauses.join(" AND "));
    }
    let limit = filter.limit.unwrap_or(100).clamp(1, 500);
    let desc = matches!(filter.order.as_deref(), Some("desc"));
    sql.push_str(if desc {
        " ORDER BY seq DESC LIMIT ?"
    } else {
        " ORDER BY seq ASC LIMIT ?"
    });
    args.push(SqlValue::Integer(limit));

    let mut stmt = conn.prepare(&sql).map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params_from_iter(args), row_to_event)
        .map_err(|e| e.to_string())?;
    let mut out = Vec::new();
    for row in rows {
        out.push(row.map_err(|e| e.to_string())?);
    }
    Ok(out)
}

/// 当前日志尾部 seq（订阅者首次接入时的起点）。
pub fn latest_seq(conn: &Connection) -> Result<i64, String> {
    conn.query_row("SELECT COALESCE(MAX(seq), 0) FROM app_events", [], |r| {
        r.get(0)
    })
    .map_err(|e| e.to_string())
}

/// 事件总数与各类型计数，用于面板与自检订阅者观察发布是否真的在通。
pub fn stats(conn: &Connection) -> Result<Value, String> {
    let total: i64 = conn
        .query_row("SELECT COUNT(*) FROM app_events", [], |r| r.get(0))
        .map_err(|e| e.to_string())?;
    let mut stmt = conn
        .prepare("SELECT type, COUNT(*) FROM app_events GROUP BY type ORDER BY type")
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?)))
        .map_err(|e| e.to_string())?;
    let mut by_type = Map::new();
    for row in rows {
        let (k, v) = row.map_err(|e| e.to_string())?;
        by_type.insert(k, Value::from(v));
    }
    Ok(serde_json::json!({
        "total": total,
        "latestSeq": latest_seq(conn)?,
        "byType": by_type,
    }))
}

// ── 设置变更 ────────────────────────────────────────────────────────────────

/// 一条设置项变更。`before` / `after` 已经过脱敏与截断。
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ConfigChange {
    pub path: String,
    pub before: Value,
    pub after: Value,
}

/// 值里出现这些词的字段一律打码：设置里混着 endpoint / token 之类的东西。
const SENSITIVE_HINTS: &[&str] = &[
    "key", "token", "secret", "password", "credential", "auth", "cookie",
];

fn is_sensitive(path: &str) -> bool {
    let lower = path.to_ascii_lowercase();
    SENSITIVE_HINTS.iter().any(|hint| lower.contains(hint))
}

fn scrub(path: &str, value: &Value) -> Value {
    if is_sensitive(path) {
        return Value::String("[changed]".into());
    }
    match value {
        Value::String(s) => {
            if s.chars().count() > 120 {
                Value::String(format!("{}…", s.chars().take(120).collect::<String>()))
            } else {
                Value::String(s.clone())
            }
        }
        Value::Array(items) => {
            if items.len() > 5 {
                return Value::String(format!("[{} items]", items.len()));
            }
            Value::Array(items.iter().map(|item| scrub(path, item)).collect())
        }
        other => other.clone(),
    }
}

fn walk_config(path: &str, before: &Value, after: &Value, depth: usize, out: &mut Vec<ConfigChange>) {
    if before == after {
        return;
    }
    match (before, after) {
        (Value::Object(b), Value::Object(a)) if depth < 3 => {
            let keys: BTreeSet<&String> = b.keys().chain(a.keys()).collect();
            for key in keys {
                let child = if path.is_empty() {
                    key.clone()
                } else {
                    format!("{path}.{key}")
                };
                match (b.get(key), a.get(key)) {
                    (Some(bv), Some(av)) => walk_config(&child, bv, av, depth + 1, out),
                    (Some(bv), None) => out.push(ConfigChange {
                        path: child.clone(),
                        before: scrub(&child, bv),
                        after: Value::Null,
                    }),
                    (None, Some(av)) => out.push(ConfigChange {
                        path: child.clone(),
                        before: Value::Null,
                        after: scrub(&child, av),
                    }),
                    (None, None) => {}
                }
            }
        }
        _ => out.push(ConfigChange {
            path: path.to_string(),
            before: scrub(path, before),
            after: scrub(path, after),
        }),
    }
}

/// 比对配置前后快照，产出扁平化的变更列表（上层结构变化时整体算一条）。
pub fn diff_config(before: &Value, after: &Value) -> Vec<ConfigChange> {
    let mut out = Vec::new();
    walk_config("", before, after, 0, &mut out);
    out
}

/// 设置写入后记一条 `settings.changed`。变更为空时不写。
///
/// 这里的 key 用变更内容指纹：同一次保存重复调用会命中幂等，两次真实修改由于
/// 前后值不同而指纹不同，仍会各记一条。
pub fn record_settings_change(
    conn: &Connection,
    before: &Value,
    after: &Value,
) -> Result<Option<AppEvent>, String> {
    let changes = diff_config(before, after);
    if changes.is_empty() {
        return Ok(None);
    }
    let shown: Vec<ConfigChange> = changes.iter().take(8).cloned().collect();
    let fingerprint = format!(
        "{}:{}",
        changes.len(),
        serde_json::to_string(&shown).unwrap_or_default()
    );
    let payload = serde_json::json!({
        "changes": shown,
        "changedCount": changes.len(),
        "truncated": changes.len() > shown.len(),
        "source": "host.config",
    });
    let refs = serde_json::json!({
        "settingKeys": changes.iter().map(|c| c.path.clone()).take(8).collect::<Vec<_>>(),
    });
    record(
        conn,
        NewEvent::new(kind::SETTINGS_CHANGED, Actor::User, fingerprint)
            .refs(refs)
            .payload(payload),
    )
}

// ── 描述渲染（派生字段，不参与语义） ────────────────────────────────────────

fn text_of(payload: &Value, key: &str) -> String {
    match payload.get(key) {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Null) | None => String::new(),
        Some(other) => other.to_string(),
    }
}

/// 由 type + payload 确定性渲染一行人类可读描述。订阅者不应依赖它的措辞。
pub fn describe(kind: &str, payload: &Value) -> String {
    let path = text_of(payload, "path");
    let title = text_of(payload, "title");
    let outcome = text_of(payload, "outcome");
    match kind {
        kind::CONVERSATION_STARTED => {
            let channel = text_of(payload, "channel");
            if channel.is_empty() {
                "开始对话".to_string()
            } else {
                format!("开始对话（{channel}）")
            }
        }
        kind::CONVERSATION_FINISHED => {
            let secs = payload
                .get("durationSeconds")
                .and_then(Value::as_i64)
                .unwrap_or(0);
            if secs > 0 {
                format!("对话运行结束（{outcome}），用时 {secs}s")
            } else {
                format!("对话运行结束（{outcome}）")
            }
        }
        kind::SCHEDULE_RUN_STARTED => {
            if title.is_empty() {
                "定时任务开始执行".to_string()
            } else {
                format!("定时任务「{title}」开始执行")
            }
        }
        kind::SCHEDULE_RUN_FINISHED => {
            let name = if title.is_empty() { "定时任务" } else { title.as_str() };
            if outcome.is_empty() {
                format!("{name}执行结束")
            } else {
                format!("{name}执行结束（{outcome}）")
            }
        }
        kind::SETTINGS_CHANGED => {
            let changes = payload
                .get("changes")
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default();
            let parts: Vec<String> = changes
                .iter()
                .take(3)
                .map(|c| {
                    let key = c.get("path").and_then(Value::as_str).unwrap_or("?");
                    let before = c.get("before").cloned().unwrap_or(Value::Null);
                    let after = c.get("after").cloned().unwrap_or(Value::Null);
                    format!("{key}: {} → {}", brief(&before), brief(&after))
                })
                .collect();
            if parts.is_empty() {
                "修改设置".to_string()
            } else {
                format!("修改设置 {}", parts.join("，"))
            }
        }
        kind::WORKSPACE_FILE_CREATED => format!("新增文件 {path}"),
        kind::WORKSPACE_FILE_UPDATED => format!("编辑文件 {path}"),
        kind::WORKSPACE_FILE_DELETED => format!("删除文件 {path}"),
        kind::WORKSPACE_FILE_RENAMED => {
            let from = text_of(payload, "from");
            let to = text_of(payload, "to");
            format!("重命名 {from} → {to}")
        }
        kind::REQUIREMENT_CREATED => {
            let req_no = text_of(payload, "reqNo");
            format!("新增需求 {req_no} {title}").replace("  ", " ")
        }
        kind::REQUIREMENT_UPDATED => {
            let req_no = text_of(payload, "reqNo");
            let changed = payload
                .get("changedFields")
                .and_then(Value::as_array)
                .map(|items| {
                    items
                        .iter()
                        .filter_map(Value::as_str)
                        .collect::<Vec<_>>()
                        .join("/")
                })
                .unwrap_or_default();
            if changed.is_empty() {
                format!("需求 {req_no} 更新")
            } else {
                format!("需求 {req_no} 更新（{changed}）")
            }
        }
        kind::TASK_CREATED => format!("新增任务 {title}").trim().to_string(),
        kind::TASK_UPDATED => {
            let status = text_of(payload, "status");
            if status.is_empty() {
                format!("任务 {title} 更新")
            } else {
                format!("任务 {title} → {status}")
            }
        }
        other => other.to_string(),
    }
}

fn brief(value: &Value) -> String {
    match value {
        Value::Null => "空".to_string(),
        Value::String(s) if s.is_empty() => "空".to_string(),
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

/// 事件指纹：`type` + 稳定来源键。来源键必须稳定（不能用时间戳），
/// 否则重放会重复插入。
pub fn event_id_for(kind: &str, key: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(kind.as_bytes());
    hasher.update([0x1f]);
    hasher.update(key.as_bytes());
    format!("{:x}", hasher.finalize())
}

/// 内容指纹，供文件写入等以内容为幂等键的调用点使用。
pub fn content_key(content: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(content.as_bytes());
    format!("{:x}", hasher.finalize())
}

fn row_to_event(row: &rusqlite::Row<'_>) -> rusqlite::Result<AppEvent> {
    let refs_json: String = row.get(9)?;
    let payload_json: String = row.get(10)?;
    Ok(AppEvent {
        seq: row.get(0)?,
        event_id: row.get(1)?,
        kind: row.get(2)?,
        description: row.get(3)?,
        occurred_at: row.get(4)?,
        recorded_at: row.get(5)?,
        actor: row.get(6)?,
        project_id: row.get(7)?,
        conversation_id: row.get(8)?,
        refs: serde_json::from_str(&refs_json).unwrap_or(Value::Null),
        payload: serde_json::from_str(&payload_json).unwrap_or(Value::Null),
        schema_version: row.get(11)?,
        causation_id: row.get(12)?,
        correlation_id: row.get(13)?,
    })
}

/// 记录项目需求事件。界面命令（`Actor::User`）与 Host HTTP（`Actor::Agent`）
/// 共用这一个落点，refs 里带齐 project/requirement/reqNo，便于事后回读实体。
///
/// 新增用实体 id 作幂等键；更新额外带上 `version_marker`（通常是 updated_at），
/// 否则同一需求的多次修改会被幂等键去重成一条。
#[allow(clippy::too_many_arguments)]
pub fn record_requirement_event(
    conn: &Connection,
    actor: Actor,
    created: bool,
    project_id: &str,
    requirement_id: &str,
    req_no: &str,
    title: &str,
    status: &str,
    priority: &str,
    changed_fields: &[&str],
    version_marker: &str,
) -> Result<Option<AppEvent>, String> {
    let kind_str = if created {
        kind::REQUIREMENT_CREATED
    } else {
        kind::REQUIREMENT_UPDATED
    };
    let key = if created {
        format!("req:{requirement_id}")
    } else {
        format!("req:{requirement_id}:{version_marker}")
    };
    record(
        conn,
        NewEvent::new(kind_str, actor, key)
            .project(project_id.to_string())
            .refs(json!({
                "projectId": project_id,
                "requirementId": requirement_id,
                "reqNo": req_no,
            }))
            .payload(json!({
                "title": title,
                "status": status,
                "priority": priority,
                "reqNo": req_no,
                "changedFields": changed_fields,
            })),
    )
}

/// 记录项目任务事件。与需求事件同一套约定：refs 存可回读句柄，payload 存属性。
#[allow(clippy::too_many_arguments)]
pub fn record_task_event(
    conn: &Connection,
    actor: Actor,
    created: bool,
    project_id: &str,
    task_id: &str,
    title: &str,
    status: &str,
    requirement_id: Option<&str>,
    changed_fields: &[&str],
    version_marker: &str,
) -> Result<Option<AppEvent>, String> {
    let kind_str = if created {
        kind::TASK_CREATED
    } else {
        kind::TASK_UPDATED
    };
    let key = if created {
        format!("task:{task_id}")
    } else {
        format!("task:{task_id}:{version_marker}")
    };
    record(
        conn,
        NewEvent::new(kind_str, actor, key)
            .project(project_id.to_string())
            .refs(json!({
                "projectId": project_id,
                "taskId": task_id,
                "requirementId": requirement_id,
            }))
            .payload(json!({
                "title": title,
                "status": status,
                "changedFields": changed_fields,
            })),
    )
}

/// 默认保留期（天）：热日志保留多久，超出的按天归档。
pub const DEFAULT_RETENTION_DAYS: i64 = 180;

const ARCHIVE_PAGE: i64 = 500;
const ARCHIVE_MAX_ROWS: usize = 50_000;
const ARCHIVE_BATCH: usize = 500;

/// 一次归档的结果。
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ArchiveStats {
    pub cutoff: i64,
    pub archived: usize,
    pub days: usize,
    pub files: Vec<String>,
}

/// 把超过保留期的事件按天追加到 NDJSON 归档，然后从热表删除。
///
/// 顺序是「先落盘 → 再校验 → 最后删」：校验不过就停在删除之前，宁可下次重复归档
/// （回放时按 `event_id` 去重），也不能出现「删了但没存下来」。
/// 单次最多处理 [`ARCHIVE_MAX_ROWS`] 条，调用方循环到返回 `archived == 0` 为止。
pub fn archive(
    conn: &Connection,
    archive_dir: &Path,
    retention_days: i64,
) -> Result<ArchiveStats, String> {
    let retention_days = retention_days.max(1);
    let cutoff = Utc::now().timestamp() - retention_days * 86_400;

    let mut events: Vec<AppEvent> = Vec::new();
    loop {
        let page = list(
            conn,
            &EventFilter {
                after_seq: events.last().map(|event| event.seq),
                until: Some(cutoff.saturating_sub(1)),
                order: Some("asc".to_string()),
                limit: Some(ARCHIVE_PAGE),
                ..EventFilter::default()
            },
        )?;
        let fetched = page.len();
        events.extend(page);
        if fetched < ARCHIVE_PAGE as usize || events.len() >= ARCHIVE_MAX_ROWS {
            break;
        }
    }
    if events.is_empty() {
        return Ok(ArchiveStats {
            cutoff,
            archived: 0,
            days: 0,
            files: Vec::new(),
        });
    }

    std::fs::create_dir_all(archive_dir).map_err(|e| format!("创建归档目录失败: {e}"))?;

    let mut by_day: BTreeMap<String, Vec<&AppEvent>> = BTreeMap::new();
    for event in &events {
        by_day
            .entry(day_key(event.occurred_at))
            .or_default()
            .push(event);
    }

    let mut files = Vec::new();
    let mut archived = 0usize;
    for (day, group) in &by_day {
        let path = archive_dir.join(format!("{day}.ndjson"));
        let mut payload = String::new();
        for event in group {
            payload.push_str(
                &serde_json::to_string(event).map_err(|e| format!("序列化事件失败: {e}"))?,
            );
            payload.push('\n');
        }
        let expected = group.len();
        {
            use std::io::Write;
            let mut file = std::fs::OpenOptions::new()
                .create(true)
                .append(true)
                .open(&path)
                .map_err(|e| format!("打开归档文件 {day} 失败: {e}"))?;
            file.write_all(payload.as_bytes())
                .map_err(|e| format!("写归档文件 {day} 失败: {e}"))?;
            file.sync_all()
                .map_err(|e| format!("归档文件 {day} 落盘失败: {e}"))?;
        }
        // 校验：文件现有行数必须至少覆盖本次写入量，否则不允许删热日志。
        let written = std::fs::read_to_string(&path)
            .map(|text| text.lines().filter(|line| !line.trim().is_empty()).count())
            .unwrap_or(0);
        if written < expected {
            return Err(format!(
                "归档校验失败（{day}）：本次应写 {expected} 行，文件现有 {written} 行，已停止删除"
            ));
        }
        archived += expected;
        files.push(path.to_string_lossy().into_owned());
    }

    // 删除只覆盖本次已落盘的范围（seq <= 本批最大 seq），并且仍受保留期约束。
    let max_seq = events.last().map(|event| event.seq).unwrap_or(0);
    let mut deleted = 0usize;
    loop {
        let removed = conn
            .execute(
                "DELETE FROM app_events WHERE seq IN (\
                 SELECT seq FROM app_events WHERE seq <= ?1 AND occurred_at < ?2 \
                 ORDER BY seq ASC LIMIT ?3)",
                params![max_seq, cutoff, ARCHIVE_BATCH as i64],
            )
            .map_err(|e| format!("删除已归档事件失败: {e}"))?;
        if removed == 0 {
            break;
        }
        deleted += removed;
    }
    if deleted < archived {
        return Err(format!(
            "已归档 {archived} 条但只删除 {deleted} 条；下次归档会重复写入（回放按 event_id 去重）"
        ));
    }

    Ok(ArchiveStats {
        cutoff,
        archived,
        days: by_day.len(),
        files,
    })
}

/// 归档文件按事件发生日期切分。用 UTC 保持稳定，不随用户时区漂移。
fn day_key(ts: i64) -> String {
    chrono::DateTime::<chrono::Utc>::from_timestamp(ts, 0)
        .map(|dt| dt.format("%Y-%m-%d").to_string())
        .unwrap_or_else(|| "unknown".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mem_db() -> Connection {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(DDL).unwrap();
        conn
    }

    #[test]
    fn record_is_idempotent_and_seq_increases() {
        let conn = mem_db();
        let ev = || {
            NewEvent::new(kind::WORKSPACE_FILE_UPDATED, Actor::User, "a.md")
                .refs(serde_json::json!({"path": "a.md"}))
                .payload(serde_json::json!({"path": "a.md"}))
        };
        let first = record(&conn, ev()).unwrap().expect("first insert");
        let again = record(&conn, ev()).unwrap();
        assert!(again.is_none(), "same key must be idempotent");
        assert_eq!(first.seq, 1);

        let second = record(
            &conn,
            NewEvent::new(kind::WORKSPACE_FILE_CREATED, Actor::Agent, "b.md")
                .payload(serde_json::json!({"path": "b.md"})),
        )
        .unwrap()
        .expect("second insert");
        assert!(second.seq > first.seq);
    }

    #[test]
    fn unknown_kind_is_rejected() {
        let conn = mem_db();
        let err = record(
            &conn,
            NewEvent::new("made.up", Actor::System, "x").payload(serde_json::json!({})),
        )
        .unwrap_err();
        assert!(err.contains("未知事件类型"));
    }

    #[test]
    fn archive_moves_expired_rows_to_ndjson_and_keeps_recent() {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(DDL).unwrap();
        let now = chrono::Utc::now().timestamp();
        let expired = now - 200 * 86_400;
        for (id, ts) in [("e-old", expired), ("e-new", now)] {
            conn.execute(
                "INSERT INTO app_events (event_id, type, description, occurred_at, recorded_at, actor, refs_json, payload_json, schema_version) \
                 VALUES (?1, 'settings.changed', 'x', ?2, ?2, 'user', '{}', '{}', 1)",
                params![id, ts],
            )
            .unwrap();
        }

        let dir = std::env::temp_dir().join(format!("tlb-archive-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);

        let stats = archive(&conn, &dir, 180).unwrap();
        assert_eq!(stats.archived, 1, "只应归档过期的一条");
        assert_eq!(stats.days, 1);

        let remaining: i64 = conn
            .query_row("SELECT COUNT(*) FROM app_events", [], |row| row.get(0))
            .unwrap();
        assert_eq!(remaining, 1, "保留期内的那条必须留在热表");

        let file = dir.join(format!("{}.ndjson", day_key(expired)));
        assert!(file.exists(), "归档文件应按发生日期命名");
        let text = std::fs::read_to_string(&file).unwrap();
        assert_eq!(text.lines().count(), 1);
        assert!(text.contains("e-old"));

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn archive_noop_when_nothing_expired() {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(DDL).unwrap();
        let dir = std::env::temp_dir().join(format!("tlb-archive-empty-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);

        let stats = archive(&conn, &dir, 180).unwrap();
        assert_eq!(stats.archived, 0);
        assert!(stats.files.is_empty());
        assert!(!dir.exists(), "没有可归档数据时不应创建目录");

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn list_filters_by_prefix_and_actor() {
        let conn = mem_db();
        record(
            &conn,
            NewEvent::new(kind::WORKSPACE_FILE_CREATED, Actor::User, "k1")
                .payload(serde_json::json!({"path": "a.md"})),
        )
        .unwrap();
        record(
            &conn,
            NewEvent::new(kind::REQUIREMENT_CREATED, Actor::Agent, "k2")
                .payload(serde_json::json!({"title": "t"})),
        )
        .unwrap();

        let workspace = list(
            &conn,
            &EventFilter {
                type_prefix: Some("workspace.".into()),
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(workspace.len(), 1);
        assert_eq!(workspace[0].kind, kind::WORKSPACE_FILE_CREATED);

        let by_agent = list(
            &conn,
            &EventFilter {
                actor: Some("agent".into()),
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(by_agent.len(), 1);
        assert_eq!(by_agent[0].kind, kind::REQUIREMENT_CREATED);
    }

    #[test]
    fn config_diff_masks_secrets_and_flattens() {
        let before = serde_json::json!({
            "llm": {"model": "a", "apiKey": "sk-old"},
            "theme": "dark",
            "keep": 1
        });
        let after = serde_json::json!({
            "llm": {"model": "b", "apiKey": "sk-new"},
            "theme": "dark",
            "keep": 1
        });
        let changes = diff_config(&before, &after);
        let model = changes.iter().find(|c| c.path == "llm.model").unwrap();
        assert_eq!(model.before, Value::String("a".into()));
        assert_eq!(model.after, Value::String("b".into()));
        let key = changes.iter().find(|c| c.path == "llm.apiKey").unwrap();
        assert_eq!(key.after, Value::String("[changed]".into()));
        assert!(changes.iter().all(|c| c.path != "keep"));
    }

    #[test]
    fn settings_change_records_one_event_and_skips_noop() {
        let conn = mem_db();
        let before = serde_json::json!({"theme": "dark"});
        let same = serde_json::json!({"theme": "dark"});
        assert!(record_settings_change(&conn, &before, &same).unwrap().is_none());

        let after = serde_json::json!({"theme": "light"});
        let ev = record_settings_change(&conn, &before, &after)
            .unwrap()
            .expect("one event");
        assert!(ev.description.contains("theme"));
    }
}
