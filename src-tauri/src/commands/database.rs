use chrono::Utc;
use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use tauri::State;

use crate::state::AppState;

// ── Serde types ──────────────────────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DatabaseMeta {
    pub id: String,
    pub name: String,
    pub description: String,
    pub created_at: String,
    pub updated_at: String,
    #[serde(default)]
    pub template: bool,
    pub tables: Vec<TableMeta>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TableMeta {
    pub name: String,
    pub description: String,
    pub row_count: u64,
    pub columns: Vec<ColumnDef>,
    /// "user" | "agent" — 表级所有权（Agent 权限）
    #[serde(default = "default_table_owner")]
    pub owner: String,
}

fn default_table_owner() -> String {
    "user".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ColumnDef {
    pub name: String,
    #[serde(rename = "type")]
    pub col_type: String,
    #[serde(default)]
    pub options: Vec<String>,
    #[serde(default)]
    pub comment: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ModifyColumnDef {
    pub name: String,
    #[serde(rename = "type")]
    pub col_type: String,
    #[serde(default)]
    pub options: Vec<String>,
    #[serde(default)]
    pub comment: String,
    pub original_name: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct FilterCondition {
    pub column: String,
    pub operator: String,
    pub value: String,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PaginationParams {
    pub sort_column: Option<String>,
    pub sort_direction: Option<String>,
    pub page: Option<u32>,
    pub page_size: Option<u32>,
    pub filters: Option<Vec<FilterCondition>>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PaginatedRows {
    pub rows: Vec<HashMap<String, serde_json::Value>>,
    pub total: u64,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ImportResult {
    pub table_name: String,
    pub rows_imported: u64,
    pub columns: Vec<ColumnDef>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct QueryResult {
    pub columns: Vec<String>,
    pub rows: Vec<Vec<serde_json::Value>>,
    pub row_count: u64,
    pub elapsed_ms: u64,
}

// ── Internal registry ────────────────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
struct DatabasesRegistry {
    databases: Vec<DatabaseRegistryEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct DatabaseRegistryEntry {
    id: String,
    name: String,
    description: String,
    created_at: String,
    updated_at: String,
    #[serde(default)]
    template: bool,
}

fn registry_path(state: &AppState) -> PathBuf {
    let vault = state.vault.lock().unwrap();
    vault.fs.notes_dir.join(".inknote").join("databases.json")
}

fn databases_dir(state: &AppState) -> PathBuf {
    let vault = state.vault.lock().unwrap();
    vault.fs.notes_dir.join(".inknote").join("databases")
}

fn ensure_databases_dir(state: &AppState) -> PathBuf {
    let dir = databases_dir(state);
    fs::create_dir_all(&dir).ok();
    dir
}

fn load_registry(state: &AppState) -> DatabasesRegistry {
    let path = registry_path(state);
    match fs::read_to_string(&path) {
        Ok(s) => serde_json::from_str(&s).unwrap_or(DatabasesRegistry { databases: vec![] }),
        Err(_) => DatabasesRegistry { databases: vec![] },
    }
}

fn save_registry(state: &AppState, reg: &DatabasesRegistry) {
    let path = registry_path(state);
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).ok();
    }
    fs::write(&path, serde_json::to_string_pretty(reg).unwrap_or_default()).ok();
}

fn db_file_path(state: &AppState, db_id: &str) -> PathBuf {
    databases_dir(state).join(format!("{db_id}.sqlite"))
}

fn open_db(state: &AppState, db_id: &str) -> Result<Connection, String> {
    let path = db_file_path(state, db_id);
    if !path.exists() {
        return Err(format!("数据库 {db_id} 不存在"));
    }
    let conn = Connection::open(&path).map_err(|e| format!("打开数据库失败: {e}"))?;
    conn.busy_timeout(std::time::Duration::from_secs(5)).ok();
    conn.execute_batch("PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;").ok();
    Ok(conn)
}

// ── Column metadata in SQLite ────────────────────────────────────────────────

fn ensure_columns_meta_table(conn: &Connection) -> Result<(), String> {
    conn.execute_batch(
        "CREATE TABLE IF NOT EXISTS _columns (
            table_name TEXT NOT NULL,
            column_name TEXT NOT NULL,
            col_type TEXT NOT NULL DEFAULT '文本',
            col_options TEXT NOT NULL DEFAULT '',
            col_comment TEXT NOT NULL DEFAULT '',
            col_order INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (table_name, column_name)
        );"
    ).map_err(|e| format!("创建元数据表失败: {e}"))?;
    // Migration: add col_comment column for pre-existing databases
    conn.execute("ALTER TABLE _columns ADD COLUMN col_comment TEXT NOT NULL DEFAULT ''", []).ok();
    Ok(())
}

fn ensure_table_meta(conn: &Connection) -> Result<(), String> {
    conn.execute_batch(
        "CREATE TABLE IF NOT EXISTS _table_meta (
            table_name TEXT PRIMARY KEY NOT NULL,
            owner TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL DEFAULT ''
        );"
    ).map_err(|e| format!("创建表所有权元数据失败: {e}"))?;
    Ok(())
}

fn set_table_owner(conn: &Connection, table_name: &str, owner: &str) -> Result<(), String> {
    ensure_table_meta(conn)?;
    let owner = if owner == "agent" { "agent" } else { "user" };
    conn.execute(
        "INSERT INTO _table_meta (table_name, owner, created_at) VALUES (?1, ?2, ?3)
         ON CONFLICT(table_name) DO UPDATE SET owner = excluded.owner",
        params![table_name, owner, now_iso()],
    ).map_err(|e| format!("写入表所有权失败: {e}"))?;
    Ok(())
}

fn get_table_owner(conn: &Connection, table_name: &str) -> Result<String, String> {
    ensure_table_meta(conn)?;
    let owner: Result<String, _> = conn.query_row(
        "SELECT owner FROM _table_meta WHERE table_name = ?1",
        params![table_name],
        |row| row.get(0),
    );
    match owner {
        Ok(o) if o == "agent" => Ok("agent".into()),
        Ok(_) => Ok("user".into()),
        Err(rusqlite::Error::QueryReturnedNoRows) => Ok("user".into()),
        Err(e) => Err(format!("读取表所有权失败: {e}")),
    }
}

fn rename_table_owner(conn: &Connection, old_name: &str, new_name: &str) -> Result<(), String> {
    ensure_table_meta(conn)?;
    conn.execute(
        "UPDATE _table_meta SET table_name = ?2 WHERE table_name = ?1",
        params![old_name, new_name],
    ).map_err(|e| format!("更新表所有权元数据失败: {e}"))?;
    Ok(())
}

fn delete_table_owner(conn: &Connection, table_name: &str) -> Result<(), String> {
    ensure_table_meta(conn)?;
    conn.execute("DELETE FROM _table_meta WHERE table_name = ?1", params![table_name])
        .map_err(|e| format!("删除表所有权元数据失败: {e}"))?;
    Ok(())
}

fn save_column_defs(conn: &Connection, table_name: &str, columns: &[ColumnDef]) -> Result<(), String> {
    ensure_columns_meta_table(conn)?;
    conn.execute("DELETE FROM _columns WHERE table_name = ?1", params![table_name])
        .map_err(|e| format!("清理旧列定义: {e}"))?;
    for (i, col) in columns.iter().enumerate() {
        let opts = col.options.join(",");
        conn.execute(
            "INSERT INTO _columns (table_name, column_name, col_type, col_options, col_comment, col_order) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            params![table_name, col.name, col.col_type, opts, col.comment, i as i32],
        ).map_err(|e| format!("保存列定义失败: {e}"))?;
    }
    Ok(())
}

fn load_column_defs(conn: &Connection, table_name: &str) -> Result<Vec<ColumnDef>, String> {
    ensure_columns_meta_table(conn)?;
    let mut stmt = conn.prepare(
        "SELECT column_name, col_type, col_options, col_comment FROM _columns WHERE table_name = ?1 ORDER BY col_order"
    ).map_err(|e| format!("查询列定义: {e}"))?;
    let cols: Vec<ColumnDef> = stmt.query_map(params![table_name], |row| {
        let opts_str: String = row.get(2)?;
        Ok(ColumnDef {
            name: row.get(0)?,
            col_type: row.get(1)?,
            options: if opts_str.is_empty() { vec![] } else { opts_str.split(',').map(|s| s.to_string()).collect() },
            comment: row.get::<_, String>(3).unwrap_or_default(),
        })
    }).map_err(|e| format!("读取列定义: {e}"))?
    .filter_map(|r| r.ok())
    .collect();
    Ok(cols)
}

fn validate_column_name(table_name: &str, col: &str, conn: &Connection) -> Result<(), String> {
    let cols = load_column_defs(conn, table_name)?;
    if cols.iter().any(|c| c.name == col) {
        Ok(())
    } else {
        Err(format!("列 '{col}' 在表 '{table_name}' 中不存在"))
    }
}

// ── Helpers ──────────────────────────────────────────────────────────────────

fn build_sqlite_type(col_type: &str) -> &str {
    match col_type {
        "数字" | "整数" => "REAL",
        "布尔" => "INTEGER",
        _ => "TEXT",
    }
}

fn now_iso() -> String {
    Utc::now().format("%Y-%m-%dT%H:%M:%S%.3fZ").to_string()
}

/// Scan table for existing _rowid values to avoid collision on template init.
fn existing_row_ids(conn: &Connection, table_name: &str) -> Result<std::collections::HashSet<String>, String> {
    let mut stmt = conn.prepare(&format!("SELECT _rowid FROM \"{table_name}\""))
        .map_err(|e| format!("读取 _rowid: {e}"))?;
    let set: std::collections::HashSet<String> = stmt.query_map([], |row| row.get(0))
        .map_err(|e| format!("读取 _rowid: {e}"))?
        .filter_map(|r| r.ok())
        .collect();
    Ok(set)
}

// ── Database CRUD ────────────────────────────────────────────────────────────

#[tauri::command]
pub fn list_databases(state: State<'_, AppState>) -> Result<Vec<DatabaseMeta>, String> {
    let dir = ensure_databases_dir(&*state);
    let mut reg = load_registry(&*state);
    let mut databases: Vec<DatabaseMeta> = vec![];

    // Lazily create templates on first access.
    if reg.databases.is_empty() {
        create_template_databases(&*state, &dir, &mut reg)?;
    }

    for entry in &reg.databases {
        let db_path = dir.join(format!("{}.sqlite", entry.id));
        let tables = if db_path.exists() {
            read_tables_meta(&db_path).unwrap_or_default()
        } else {
            vec![]
        };

        databases.push(DatabaseMeta {
            id: entry.id.clone(),
            name: entry.name.clone(),
            description: entry.description.clone(),
            created_at: entry.created_at.clone(),
            updated_at: entry.updated_at.clone(),
            template: entry.template,
            tables,
        });
    }

    Ok(databases)
}

#[tauri::command]
pub fn create_database(state: State<'_, AppState>, name: String, description: Option<String>) -> Result<DatabaseMeta, String> {
    if name.trim().is_empty() {
        return Err("数据库名称不能为空".into());
    }
    let dir = ensure_databases_dir(&*state);
    let mut reg = load_registry(&*state);

    let id = uuid::Uuid::new_v4().to_string();
    let now = now_iso();
    let db_path = dir.join(format!("{id}.sqlite"));

    // Create empty SQLite file with WAL mode.
    let conn = Connection::open(&db_path).map_err(|e| format!("创建数据库失败: {e}"))?;
    conn.execute_batch("PRAGMA journal_mode=WAL;").map_err(|e| format!("初始化数据库: {e}"))?;

    let desc = description.unwrap_or_default().trim().to_string();

    reg.databases.push(DatabaseRegistryEntry {
        id: id.clone(),
        name: name.clone(),
        description: desc.clone(),
        created_at: now.clone(),
        updated_at: now.clone(),
        template: false,
    });
    save_registry(&*state, &reg);

    Ok(DatabaseMeta {
        id,
        name,
        description: desc,
        created_at: now.clone(),
        updated_at: now,
        template: false,
        tables: vec![],
    })
}

#[tauri::command]
pub fn delete_database(state: State<'_, AppState>, db_id: String) -> Result<(), String> {
    let db_path = db_file_path(&*state, &db_id);
    if db_path.exists() {
        fs::remove_file(&db_path).map_err(|e| format!("删除数据库文件失败: {e}"))?;
    }
    let mut reg = load_registry(&*state);
    reg.databases.retain(|d| d.id != db_id);
    save_registry(&*state, &reg);
    Ok(())
}

#[tauri::command]
pub fn rename_database(state: State<'_, AppState>, db_id: String, new_name: String) -> Result<(), String> {
    if new_name.trim().is_empty() {
        return Err("数据库名称不能为空".into());
    }
    let mut reg = load_registry(&*state);
    if let Some(entry) = reg.databases.iter_mut().find(|d| d.id == db_id) {
        entry.name = new_name;
        entry.updated_at = now_iso();
    } else {
        return Err("数据库不存在".into());
    }
    save_registry(&*state, &reg);
    Ok(())
}

#[tauri::command]
pub fn rename_table(
    state: State<'_, AppState>,
    db_id: String,
    old_name: String,
    new_name: String,
) -> Result<(), String> {
    if new_name.trim().is_empty() {
        return Err("表名不能为空".into());
    }
    let conn = open_db(&*state, &db_id)?;

    // Alter table name.
    let sql = format!(
        "ALTER TABLE \"{}\" RENAME TO \"{}\"",
        sanitize_column_name(&old_name),
        sanitize_column_name(&new_name)
    );
    conn.execute(&sql, []).map_err(|e| format!("重命名表失败: {e}"))?;

    // Update _columns metadata.
    conn.execute(
        "UPDATE _columns SET table_name = ?2 WHERE table_name = ?1",
        params![old_name, new_name],
    ).map_err(|e| format!("更新列元数据失败: {e}"))?;
    rename_table_owner(&conn, &old_name, &new_name)?;

    update_registry_timestamp(&*state, &db_id);
    Ok(())
}

#[tauri::command]
pub fn modify_table_schema(
    state: State<'_, AppState>,
    db_id: String,
    old_table_name: String,
    new_table_name: String,
    columns: Vec<ModifyColumnDef>,
) -> Result<(), String> {
    if new_table_name.trim().is_empty() {
        return Err("表名不能为空".into());
    }
    if columns.is_empty() {
        return Err("表必须至少包含一个字段".into());
    }

    let conn = open_db(&*state, &db_id)?;
    let mut current_table_name = old_table_name.clone();

    // 1. Rename table if changed
    if old_table_name != new_table_name {
        let sql = format!(
            "ALTER TABLE \"{}\" RENAME TO \"{}\"",
            sanitize_column_name(&old_table_name),
            sanitize_column_name(&new_table_name)
        );
        conn.execute(&sql, []).map_err(|e| format!("重命名表失败: {e}"))?;
        
        conn.execute(
            "UPDATE _columns SET table_name = ?2 WHERE table_name = ?1",
            params![old_table_name, new_table_name],
        ).ok();
        let _ = rename_table_owner(&conn, &old_table_name, &new_table_name);

        current_table_name = new_table_name.clone();
    }

    // 2. Drop columns that are deleted
    let old_cols = load_column_defs(&conn, &current_table_name)?;
    for old_col in &old_cols {
        let still_exists = columns.iter().any(|c| {
            if let Some(ref orig) = c.original_name {
                orig == &old_col.name
            } else {
                false
            }
        });
        if !still_exists {
            let sql = format!(
                "ALTER TABLE \"{}\" DROP COLUMN \"{}\"",
                sanitize_column_name(&current_table_name),
                sanitize_column_name(&old_col.name)
            );
            conn.execute(&sql, []).map_err(|e| format!("删除列 '{}' 失败: {e}", old_col.name))?;
            conn.execute(
                "DELETE FROM _columns WHERE table_name = ?1 AND column_name = ?2",
                params![current_table_name, old_col.name],
            ).ok();
        }
    }

    // 3. Rename columns if changed
    for col in &columns {
        if let Some(ref orig) = col.original_name {
            if orig != &col.name {
                let sql = format!(
                    "ALTER TABLE \"{}\" RENAME COLUMN \"{}\" TO \"{}\"",
                    sanitize_column_name(&current_table_name),
                    sanitize_column_name(orig),
                    sanitize_column_name(&col.name)
                );
                conn.execute(&sql, []).map_err(|e| format!("重命名列从 '{}' 到 '{}' 失败: {e}", orig, col.name))?;
                
                conn.execute(
                    "UPDATE _columns SET column_name = ?3 WHERE table_name = ?1 AND column_name = ?2",
                    params![current_table_name, orig, col.name],
                ).ok();
            }
        }
    }

    // 4. Add new columns
    for col in &columns {
        if col.original_name.is_none() {
            let sql_type = build_sqlite_type(&col.col_type);
            let sql = format!(
                "ALTER TABLE \"{}\" ADD COLUMN \"{}\" {}",
                sanitize_column_name(&current_table_name),
                sanitize_column_name(&col.name),
                sql_type
            );
            conn.execute(&sql, []).map_err(|e| format!("新增列 '{}' 失败: {e}", col.name))?;
        }
    }

    // 5. Update _columns metadata completely
    conn.execute(
        "DELETE FROM _columns WHERE table_name = ?1",
        params![current_table_name],
    ).ok();

    let save_defs: Vec<ColumnDef> = columns.iter().map(|c| ColumnDef {
        name: c.name.clone(),
        col_type: c.col_type.clone(),
        options: c.options.clone(),
        comment: c.comment.clone(),
    }).collect();
    save_column_defs(&conn, &current_table_name, &save_defs)?;

    update_registry_timestamp(&*state, &db_id);
    Ok(())
}

// ── Table CRUD ───────────────────────────────────────────────────────────────

#[tauri::command]
pub fn create_table(
    state: State<'_, AppState>,
    db_id: String,
    table_name: String,
    description: Option<String>,
    columns: Vec<ColumnDef>,
) -> Result<TableMeta, String> {
    if table_name.trim().is_empty() {
        return Err("表名不能为空".into());
    }
    if columns.is_empty() {
        return Err("至少需要一个列".into());
    }

    let conn = open_db(&*state, &db_id)?;

    // Build CREATE TABLE SQL.
    let mut col_defs = vec![
        "_rowid TEXT PRIMARY KEY NOT NULL".to_string(),
        "_created_at TEXT NOT NULL DEFAULT ''".to_string(),
        "_updated_at TEXT NOT NULL DEFAULT ''".to_string(),
    ];
    let mut user_col_names: Vec<String> = vec![];
    for col in &columns {
        let sql_type = build_sqlite_type(&col.col_type);
        let name = sanitize_column_name(&col.name);
        col_defs.push(format!("\"{name}\" {sql_type}"));
        user_col_names.push(name);
    }
    let sql = format!("CREATE TABLE \"{table_name}\" ({})", col_defs.join(", "));
    conn.execute_batch(&sql).map_err(|e| format!("创建表失败: {e}"))?;

    save_column_defs(&conn, &table_name, &columns)?;
    set_table_owner(&conn, &table_name, "user")?;

    // Update registry timestamp.
    update_registry_timestamp(&*state, &db_id);

    Ok(TableMeta {
        name: table_name.clone(),
        description: description.unwrap_or_default(),
        row_count: 0,
        columns,
        owner: "user".into(),
    })
}

#[tauri::command]
pub fn list_tables(state: State<'_, AppState>, db_id: String) -> Result<Vec<TableMeta>, String> {
    let conn = open_db(&*state, &db_id)?;
    read_tables_meta_from_conn(&conn)
}

#[tauri::command]
pub fn drop_table(state: State<'_, AppState>, db_id: String, table_name: String) -> Result<(), String> {
    let conn = open_db(&*state, &db_id)?;
    conn.execute_batch(&format!("DROP TABLE IF EXISTS \"{table_name}\";"))
        .map_err(|e| format!("删除表失败: {e}"))?;
    conn.execute("DELETE FROM _columns WHERE table_name = ?1", params![table_name]).ok();
    let _ = delete_table_owner(&conn, &table_name);
    update_registry_timestamp(&*state, &db_id);
    Ok(())
}

#[tauri::command]
pub fn add_column(
    state: State<'_, AppState>,
    db_id: String,
    table_name: String,
    column: ColumnDef,
) -> Result<(), String> {
    let conn = open_db(&*state, &db_id)?;
    let sql_type = build_sqlite_type(&column.col_type);
    let name = sanitize_column_name(&column.name);
    conn.execute_batch(&format!("ALTER TABLE \"{table_name}\" ADD COLUMN \"{name}\" {sql_type};"))
        .map_err(|e| format!("添加列失败: {e}"))?;

    let mut cols = load_column_defs(&conn, &table_name)?;
    cols.push(column);
    save_column_defs(&conn, &table_name, &cols)?;
    update_registry_timestamp(&*state, &db_id);
    Ok(())
}

#[tauri::command]
pub fn remove_column(
    state: State<'_, AppState>,
    db_id: String,
    table_name: String,
    column_name: String,
) -> Result<(), String> {
    let conn = open_db(&*state, &db_id)?;
    // SQLite >= 3.35 supports DROP COLUMN natively.
    conn.execute_batch(&format!("ALTER TABLE \"{table_name}\" DROP COLUMN \"{column_name}\";"))
        .map_err(|e| format!("删除列失败（需要 SQLite >= 3.35）: {e}"))?;
    conn.execute(
        "DELETE FROM _columns WHERE table_name = ?1 AND column_name = ?2",
        params![table_name, column_name],
    ).ok();
    update_registry_timestamp(&*state, &db_id);
    Ok(())
}

// ── Row CRUD ─────────────────────────────────────────────────────────────────

#[tauri::command]
pub fn insert_rows(
    state: State<'_, AppState>,
    db_id: String,
    table_name: String,
    rows: Vec<HashMap<String, serde_json::Value>>,
) -> Result<Vec<String>, String> {
    if rows.is_empty() {
        return Err("行数据不能为空".into());
    }
    let conn = open_db(&*state, &db_id)?;
    let cols = load_column_defs(&conn, &table_name)?;

    let col_names: Vec<String> = cols.iter().map(|c| sanitize_column_name(&c.name)).collect();
    let placeholders: Vec<String> = (0..col_names.len() + 3).map(|_| "?".to_string()).collect();
    let all_cols: Vec<String> = std::iter::once("_rowid".to_string())
        .chain(std::iter::once("_created_at".to_string()))
        .chain(std::iter::once("_updated_at".to_string()))
        .chain(col_names.iter().map(|n| format!("\"{n}\"")))
        .collect();

    let sql = format!(
        "INSERT INTO \"{table_name}\" ({}) VALUES ({})",
        all_cols.join(", "),
        placeholders.join(", "),
    );

    let now = now_iso();
    let mut row_ids = vec![];

    for row in &rows {
        let row_id = uuid::Uuid::new_v4().to_string();
        let mut values: Vec<Box<dyn rusqlite::types::ToSql>> = vec![
            Box::new(row_id.clone()),
            Box::new(now.clone()),
            Box::new(now.clone()),
        ];
        for col in &cols {
            let val = row.get(&col.name).cloned().unwrap_or(serde_json::Value::Null);
            let mut final_val = val.clone();
            if let serde_json::Value::String(ref s) = val {
                if col.col_type == "整数" {
                    if let Ok(i) = s.parse::<i64>() {
                        final_val = serde_json::Value::Number(serde_json::Number::from(i));
                    } else if s.is_empty() {
                        final_val = serde_json::Value::Null;
                    } else {
                        return Err(format!("字段 '{}' 的值 '{}' 不是有效的整数", col.name, s));
                    }
                } else if col.col_type == "数字" {
                    if let Ok(f) = s.parse::<f64>() {
                        if let Some(n) = serde_json::Number::from_f64(f) {
                            final_val = serde_json::Value::Number(n);
                        }
                    } else if s.is_empty() {
                        final_val = serde_json::Value::Null;
                    } else {
                        return Err(format!("字段 '{}' 的值 '{}' 不是有效的数字", col.name, s));
                    }
                } else if col.col_type == "布尔" {
                    if s.eq_ignore_ascii_case("true") || s == "1" || s.eq_ignore_ascii_case("真") {
                        final_val = serde_json::Value::Bool(true);
                    } else if s.eq_ignore_ascii_case("false") || s == "0" || s.eq_ignore_ascii_case("假") {
                        final_val = serde_json::Value::Bool(false);
                    } else if s.is_empty() {
                        final_val = serde_json::Value::Null;
                    }
                }
            }
            values.push(json_to_sql(final_val));
        }

        let params: Vec<&dyn rusqlite::types::ToSql> = values.iter().map(|v| v.as_ref()).collect();
        conn.execute(&sql, params.as_slice())
            .map_err(|e| format!("插入行失败: {e}"))?;
        row_ids.push(row_id);
    }

    update_registry_timestamp(&*state, &db_id);
    Ok(row_ids)
}

#[tauri::command]
pub fn update_row(
    state: State<'_, AppState>,
    db_id: String,
    table_name: String,
    row_id: String,
    values: HashMap<String, serde_json::Value>,
) -> Result<(), String> {
    let conn = open_db(&*state, &db_id)?;
    let cols = load_column_defs(&conn, &table_name)?;

    let mut setters: Vec<String> = vec!["_updated_at = ?".to_string()];
    let mut params: Vec<Box<dyn rusqlite::types::ToSql>> = vec![Box::new(now_iso())];

    for col in &cols {
        if let Some(val) = values.get(&col.name) {
            setters.push(format!("\"{}\" = ?", sanitize_column_name(&col.name)));
            let mut final_val = val.clone();
            if let serde_json::Value::String(ref s) = val {
                if col.col_type == "整数" {
                    if let Ok(i) = s.parse::<i64>() {
                        final_val = serde_json::Value::Number(serde_json::Number::from(i));
                    } else if s.is_empty() {
                        final_val = serde_json::Value::Null;
                    } else {
                        return Err(format!("字段 '{}' 的值 '{}' 不是有效的整数", col.name, s));
                    }
                } else if col.col_type == "数字" {
                    if let Ok(f) = s.parse::<f64>() {
                        if let Some(n) = serde_json::Number::from_f64(f) {
                            final_val = serde_json::Value::Number(n);
                        }
                    } else if s.is_empty() {
                        final_val = serde_json::Value::Null;
                    } else {
                        return Err(format!("字段 '{}' 的值 '{}' 不是有效的数字", col.name, s));
                    }
                } else if col.col_type == "布尔" {
                    if s.eq_ignore_ascii_case("true") || s == "1" || s.eq_ignore_ascii_case("真") {
                        final_val = serde_json::Value::Bool(true);
                    } else if s.eq_ignore_ascii_case("false") || s == "0" || s.eq_ignore_ascii_case("假") {
                        final_val = serde_json::Value::Bool(false);
                    } else if s.is_empty() {
                        final_val = serde_json::Value::Null;
                    }
                }
            }
            params.push(json_to_sql(final_val));
        }
    }
    params.push(Box::new(row_id.clone()));

    let sql = format!(
        "UPDATE \"{table_name}\" SET {} WHERE _rowid = ?",
        setters.join(", ")
    );
    let param_refs: Vec<&dyn rusqlite::types::ToSql> = params.iter().map(|v| v.as_ref()).collect();
    let affected = conn.execute(&sql, param_refs.as_slice())
        .map_err(|e| format!("更新行失败: {e}"))?;

    if affected == 0 {
        return Err(format!("行 {row_id} 未找到"));
    }
    update_registry_timestamp(&*state, &db_id);
    Ok(())
}

/// 批量更新行。每条 updates 必须包含 `_rowid`，其余字段为要更新的列。
#[tauri::command]
pub fn update_rows(
    state: State<'_, AppState>,
    db_id: String,
    table_name: String,
    updates: Vec<HashMap<String, serde_json::Value>>,
) -> Result<u64, String> {
    update_rows_inner(&*state, &db_id, &table_name, updates)
}

pub(crate) fn update_rows_inner(
    state: &AppState,
    db_id: &str,
    table_name: &str,
    updates: Vec<HashMap<String, serde_json::Value>>,
) -> Result<u64, String> {
    if updates.is_empty() {
        return Err("更新数据不能为空".into());
    }
    let conn = open_db(state, db_id)?;
    let cols = load_column_defs(&conn, table_name)?;
    let mut updated = 0u64;

    for item in &updates {
        let row_id = item
            .get("_rowid")
            .and_then(|v| v.as_str())
            .ok_or_else(|| "每条更新必须包含 _rowid".to_string())?;
        let mut setters: Vec<String> = vec!["_updated_at = ?".to_string()];
        let mut params: Vec<Box<dyn rusqlite::types::ToSql>> = vec![Box::new(now_iso())];
        let mut has_field = false;

        for col in &cols {
            if let Some(val) = item.get(&col.name) {
                has_field = true;
                setters.push(format!("\"{}\" = ?", sanitize_column_name(&col.name)));
                let mut final_val = val.clone();
                if let serde_json::Value::String(ref s) = val {
                    if col.col_type == "整数" {
                        if let Ok(i) = s.parse::<i64>() {
                            final_val = serde_json::Value::Number(serde_json::Number::from(i));
                        } else if s.is_empty() {
                            final_val = serde_json::Value::Null;
                        } else {
                            return Err(format!("字段 '{}' 的值 '{}' 不是有效的整数", col.name, s));
                        }
                    } else if col.col_type == "数字" {
                        if let Ok(f) = s.parse::<f64>() {
                            if let Some(n) = serde_json::Number::from_f64(f) {
                                final_val = serde_json::Value::Number(n);
                            }
                        } else if s.is_empty() {
                            final_val = serde_json::Value::Null;
                        } else {
                            return Err(format!("字段 '{}' 的值 '{}' 不是有效的数字", col.name, s));
                        }
                    } else if col.col_type == "布尔" {
                        if s.eq_ignore_ascii_case("true") || s == "1" || s.eq_ignore_ascii_case("真") {
                            final_val = serde_json::Value::Bool(true);
                        } else if s.eq_ignore_ascii_case("false") || s == "0" || s.eq_ignore_ascii_case("假") {
                            final_val = serde_json::Value::Bool(false);
                        } else if s.is_empty() {
                            final_val = serde_json::Value::Null;
                        }
                    }
                }
                params.push(json_to_sql(final_val));
            }
        }
        if !has_field {
            continue;
        }
        params.push(Box::new(row_id.to_string()));
        let sql = format!(
            "UPDATE \"{table_name}\" SET {} WHERE _rowid = ?",
            setters.join(", ")
        );
        let param_refs: Vec<&dyn rusqlite::types::ToSql> = params.iter().map(|v| v.as_ref()).collect();
        let affected = conn
            .execute(&sql, param_refs.as_slice())
            .map_err(|e| format!("更新行失败: {e}"))?;
        if affected == 0 {
            return Err(format!("行 {row_id} 未找到"));
        }
        updated += 1;
    }

    update_registry_timestamp(state, db_id);
    Ok(updated)
}

#[tauri::command]
pub fn delete_rows(
    state: State<'_, AppState>,
    db_id: String,
    table_name: String,
    row_ids: Vec<String>,
) -> Result<(), String> {
    if row_ids.is_empty() {
        return Ok(());
    }
    let conn = open_db(&*state, &db_id)?;
    let placeholders: Vec<String> = row_ids.iter().enumerate().map(|(i, _)| format!("?{}", i + 1)).collect();
    let sql = format!("DELETE FROM \"{table_name}\" WHERE _rowid IN ({})", placeholders.join(", "));

    let params: Vec<&dyn rusqlite::types::ToSql> = row_ids.iter().map(|s| s as &dyn rusqlite::types::ToSql).collect();
    conn.execute(&sql, params.as_slice())
        .map_err(|e| format!("删除行失败: {e}"))?;
    update_registry_timestamp(&*state, &db_id);
    Ok(())
}

#[tauri::command]
pub fn list_rows(
    state: State<'_, AppState>,
    db_id: String,
    table_name: String,
    pagination: Option<PaginationParams>,
) -> Result<PaginatedRows, String> {
    let conn = open_db(&*state, &db_id)?;
    let cols = load_column_defs(&conn, &table_name)?;
    let p = pagination.unwrap_or(PaginationParams {
        sort_column: None,
        sort_direction: None,
        page: None,
        page_size: None,
        filters: None,
    });

    // Build ORDER BY (validate column name).
    let order_clause = if let Some(ref sort_col) = p.sort_column {
        if let Err(e) = validate_column_name(&table_name, sort_col, &conn) {
            return Err(e);
        }
        let dir = match p.sort_direction.as_deref() {
            Some("desc") => "DESC",
            _ => "ASC",
        };
        format!("ORDER BY \"{}\" {dir}", sanitize_column_name(sort_col))
    } else {
        "ORDER BY _created_at DESC".to_string()
    };

    // Build WHERE clause for filters.
    let mut where_clauses = vec![];
    let mut params: Vec<Box<dyn rusqlite::types::ToSql>> = vec![];

    if let Some(ref filters) = p.filters {
        for f in filters {
            if let Err(e) = validate_column_name(&table_name, &f.column, &conn) {
                return Err(e);
            }
            let col_name = sanitize_column_name(&f.column);
            let op = match f.operator.as_str() {
                "=" => "=",
                "like" => "LIKE",
                ">" => ">",
                "<" => "<",
                "!=" => "!=",
                ">=" => ">=",
                "<=" => "<=",
                _ => "=",
            };
            if op == "LIKE" {
                where_clauses.push(format!("\"{}\" LIKE ?", col_name));
                params.push(Box::new(format!("%{}%", f.value)));
            } else {
                where_clauses.push(format!("\"{}\" {} ?", col_name, op));
                params.push(Box::new(f.value.clone()));
            }
        }
    }

    let where_clause = if where_clauses.is_empty() {
        "".to_string()
    } else {
        format!("WHERE {}", where_clauses.join(" AND "))
    };

    // Count total with WHERE clause.
    let count_sql = format!("SELECT COUNT(*) FROM \"{table_name}\" {where_clause}");
    let count_params: Vec<&dyn rusqlite::types::ToSql> = params.iter().map(|v| v.as_ref()).collect();
    let total: u64 = conn
        .query_row(&count_sql, count_params.as_slice(), |row| row.get(0))
        .unwrap_or(0);

    // Pagination.
    let page = p.page.unwrap_or(1).max(1);
    let page_size = p.page_size.unwrap_or(50).min(1000);
    let offset = (page - 1) * page_size;

    let all_cols: Vec<String> = std::iter::once("_rowid".to_string())
        .chain(std::iter::once("_created_at".to_string()))
        .chain(std::iter::once("_updated_at".to_string()))
        .chain(cols.iter().map(|c| format!("\"{}\"", sanitize_column_name(&c.name))))
        .collect();

    let sql = format!(
        "SELECT {} FROM \"{table_name}\" {where_clause} {order_clause} LIMIT {page_size} OFFSET {offset}",
        all_cols.join(", "),
    );

    let mut stmt = conn.prepare(&sql).map_err(|e| format!("查询数据失败: {e}"))?;
    let col_keys: Vec<String> = std::iter::once("_rowid".to_string())
        .chain(std::iter::once("_created_at".to_string()))
        .chain(std::iter::once("_updated_at".to_string()))
        .chain(cols.iter().map(|c| c.name.clone()))
        .collect();

    let query_params: Vec<&dyn rusqlite::types::ToSql> = params.iter().map(|v| v.as_ref()).collect();
    let rows: Vec<HashMap<String, serde_json::Value>> = stmt
        .query_map(query_params.as_slice(), |row| {
            let mut map = HashMap::new();
            for (i, key) in col_keys.iter().enumerate() {
                let val: rusqlite::types::Value = row.get(i).unwrap_or(rusqlite::types::Value::Null);
                let mut json_val = sql_to_json(val);
                if let Some(col) = cols.iter().find(|c| &c.name == key) {
                    if col.col_type == "布尔" {
                        match json_val {
                            serde_json::Value::Number(ref n) => {
                                if n.as_i64() == Some(1) {
                                    json_val = serde_json::Value::Bool(true);
                                } else if n.as_i64() == Some(0) {
                                    json_val = serde_json::Value::Bool(false);
                                }
                            }
                            serde_json::Value::String(ref s) => {
                                if s == "1" || s.eq_ignore_ascii_case("true") || s.eq_ignore_ascii_case("真") {
                                    json_val = serde_json::Value::Bool(true);
                                } else if s == "0" || s.eq_ignore_ascii_case("false") || s.eq_ignore_ascii_case("假") {
                                    json_val = serde_json::Value::Bool(false);
                                }
                            }
                            _ => {}
                        }
                    }
                }
                map.insert(key.clone(), json_val);
            }
            Ok(map)
        })
        .map_err(|e| format!("读取行数据: {e}"))?
        .filter_map(|r| r.ok())
        .collect();

    Ok(PaginatedRows { rows, total })
}

// ── Import ───────────────────────────────────────────────────────────────────

#[tauri::command]
pub fn import_csv(
    state: State<'_, AppState>,
    db_id: String,
    table_name: String,
    file_path: String,
    create_new: Option<bool>,
) -> Result<ImportResult, String> {
    let path = Path::new(&file_path);
    if !path.exists() {
        return Err(format!("文件不存在: {file_path}"));
    }

    let bytes = std::fs::read(path)
        .map_err(|e| format!("读取 CSV 文件失败: {e}"))?;

    let decoded_content = match std::str::from_utf8(&bytes) {
        Ok(s) => s.to_string(),
        Err(_) => {
            let (res, _, _) = encoding_rs::GBK.decode(&bytes);
            res.into_owned()
        }
    };

    let mut reader = csv::ReaderBuilder::new()
        .has_headers(true)
        .flexible(true)
        .from_reader(decoded_content.as_bytes());

    let headers: Vec<String> = reader.headers()
        .map_err(|e| format!("读取 CSV 表头失败: {e}"))?
        .iter()
        .map(|h| h.to_string())
        .collect();

    if headers.is_empty() {
        return Err("CSV 文件没有列".into());
    }

    // Build column definitions from headers (默认类型: 文本).
    let columns: Vec<ColumnDef> = headers.iter().map(|h| ColumnDef {
        name: h.clone(),
        col_type: "文本".to_string(),
        options: vec![],
        comment: String::new(),
    }).collect();

    let actual_table_name = if create_new.unwrap_or(false) {
        let conn = open_db(&*state, &db_id)?;
        let mut col_defs = vec![
            "_rowid TEXT PRIMARY KEY NOT NULL".to_string(),
            "_created_at TEXT NOT NULL DEFAULT ''".to_string(),
            "_updated_at TEXT NOT NULL DEFAULT ''".to_string(),
        ];
        for col in &columns {
            let sql_type = build_sqlite_type(&col.col_type);
            let name = sanitize_column_name(&col.name);
            col_defs.push(format!("\"{name}\" {sql_type}"));
        }
        let create_sql = format!("CREATE TABLE \"{table_name}\" ({})", col_defs.join(", "));
        conn.execute_batch(&create_sql).map_err(|e| format!("创建表失败: {e}"))?;
        save_column_defs(&conn, &table_name, &columns)?;
        set_table_owner(&conn, &table_name, "user")?;
        update_registry_timestamp(&*state, &db_id);
        table_name.clone()
    } else {
        table_name.clone()
    };

    let conn = open_db(&*state, &db_id)?;
    let existing_cols = load_column_defs(&conn, &actual_table_name)?;
    let col_map: HashMap<String, &ColumnDef> = existing_cols.iter().map(|c| (c.name.clone(), c)).collect();

    // Insert rows.
    let mut count: u64 = 0;
    let now = now_iso();
    for result in reader.records() {
        let record = result.map_err(|e| format!("CSV 解析错误: {e}"))?;
        let row_id = uuid::Uuid::new_v4().to_string();

        let mut col_names = vec!["_rowid", "_created_at", "_updated_at"];
        let mut values: Vec<Box<dyn rusqlite::types::ToSql>> = vec![
            Box::new(row_id.clone()),
            Box::new(now.clone()),
            Box::new(now.clone()),
        ];

        for (i, header) in headers.iter().enumerate() {
            if col_map.contains_key(header) {
                let val = record.get(i).unwrap_or("").to_string();
                col_names.push(header);
                values.push(Box::new(val));
            }
        }

        let placeholders: Vec<&str> = vec!["?"; col_names.len()];
        let quoted_cols: Vec<String> = col_names.iter().map(|n| format!("\"{n}\"")).collect();
        let sql = format!(
            "INSERT INTO \"{actual_table_name}\" ({}) VALUES ({})",
            quoted_cols.join(", "),
            placeholders.join(", "),
        );

        let param_refs: Vec<&dyn rusqlite::types::ToSql> = values.iter().map(|v| v.as_ref()).collect();
        conn.execute(&sql, param_refs.as_slice())
            .map_err(|e| format!("导入行 {count} 失败: {e}"))?;
        count += 1;
    }

    update_registry_timestamp(&*state, &db_id);

    Ok(ImportResult {
        table_name: actual_table_name,
        rows_imported: count,
        columns: existing_cols,
    })
}

// ── Raw Query ────────────────────────────────────────────────────────────────

#[tauri::command]
pub fn query_raw(state: State<'_, AppState>, db_id: String, sql: String) -> Result<QueryResult, String> {
    let trimmed = sql.trim().to_uppercase();
    if !trimmed.starts_with("SELECT") && !trimmed.starts_with("WITH") {
        return Err("仅允许 SELECT 查询".into());
    }
    for keyword in &["INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "ATTACH", "DETACH"] {
        if trimmed.contains(keyword) {
            return Err(format!("不允许使用 {keyword} 语句"));
        }
    }

    let conn = open_db(&*state, &db_id)?;
    let start = std::time::Instant::now();

    // Append LIMIT if not present.
    let final_sql = if trimmed.contains("LIMIT") {
        sql.clone()
    } else {
        format!("{sql} LIMIT 10000")
    };

    let mut stmt = conn.prepare(&final_sql).map_err(|e| format!("SQL 错误: {e}"))?;
    let column_count = stmt.column_count();
    let column_names: Vec<String> = (0..column_count)
        .map(|i| stmt.column_name(i).unwrap_or("?").to_string())
        .collect();

    let rows: Vec<Vec<serde_json::Value>> = stmt
        .query_map([], |row| {
            let mut vals = vec![];
            for i in 0..column_count {
                let val: rusqlite::types::Value = row.get(i).unwrap_or(rusqlite::types::Value::Null);
                vals.push(sql_to_json(val));
            }
            Ok(vals)
        })
        .map_err(|e| format!("查询执行失败: {e}"))?
        .filter_map(|r| r.ok())
        .collect();

    let row_count = rows.len() as u64;
    let elapsed_ms = start.elapsed().as_millis() as u64;

    Ok(QueryResult {
        columns: column_names,
        rows,
        row_count,
        elapsed_ms,
    })
}

// ── Utilities ────────────────────────────────────────────────────────────────

fn sql_to_json(val: rusqlite::types::Value) -> serde_json::Value {
    match val {
        rusqlite::types::Value::Null => serde_json::Value::Null,
        rusqlite::types::Value::Integer(n) => serde_json::Value::Number(serde_json::Number::from(n)),
        rusqlite::types::Value::Real(f) => {
            serde_json::Number::from_f64(f)
                .map(serde_json::Value::Number)
                .unwrap_or(serde_json::Value::Null)
        }
        rusqlite::types::Value::Text(s) => serde_json::Value::String(s),
        rusqlite::types::Value::Blob(b) => {
            serde_json::Value::String(String::from_utf8_lossy(&b).into_owned())
        }
    }
}

fn json_to_sql(val: serde_json::Value) -> Box<dyn rusqlite::types::ToSql> {
    match val {
        serde_json::Value::String(s) => Box::new(s),
        serde_json::Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Box::new(i as f64)
            } else {
                Box::new(n.as_f64().unwrap_or(0.0))
            }
        }
        serde_json::Value::Bool(b) => Box::new(if b { 1i64 } else { 0i64 }),
        serde_json::Value::Null => Box::new("".to_string()),
        _ => Box::new(val.to_string()),
    }
}

fn sanitize_column_name(name: &str) -> String {
    name.replace('"', "").replace('\'', "").trim().to_string()
}

fn update_registry_timestamp(state: &AppState, db_id: &str) {
    let mut reg = load_registry(state);
    if let Some(entry) = reg.databases.iter_mut().find(|d| d.id == db_id) {
        entry.updated_at = now_iso();
        save_registry(state, &reg);
    }
}

fn read_tables_meta(db_path: &Path) -> Result<Vec<TableMeta>, String> {
    let conn = Connection::open(db_path).map_err(|e| format!("打开数据库: {e}"))?;
    read_tables_meta_from_conn(&conn)
}

fn read_tables_meta_from_conn(conn: &Connection) -> Result<Vec<TableMeta>, String> {
    ensure_columns_meta_table(conn)?;

    let mut stmt = conn.prepare(
        "SELECT name FROM sqlite_master WHERE type='table' AND SUBSTR(name, 1, 1) != '_' ORDER BY name"
    ).map_err(|e| format!("列出表失败: {e}"))?;


    let table_names: Vec<String> = stmt
        .query_map([], |row| row.get(0))
        .map_err(|e| format!("读取表名: {e}"))?
        .filter_map(|r| r.ok())
        .collect();

    let mut tables = vec![];
    for name in &table_names {
        let cols = load_column_defs(conn, name).unwrap_or_default();
        let row_count: u64 = conn
            .query_row(&format!("SELECT COUNT(*) FROM \"{name}\""), [], |row| row.get(0))
            .unwrap_or(0);
        let owner = get_table_owner(conn, name).unwrap_or_else(|_| "user".into());
        tables.push(TableMeta {
            name: name.clone(),
            description: String::new(),
            row_count,
            columns: cols,
            owner,
        });
    }
    Ok(tables)
}

// ── Template databases ───────────────────────────────────────────────────────

fn create_template_databases(
    state: &AppState,
    dir: &Path,
    reg: &mut DatabasesRegistry,
) -> Result<(), String> {
    let templates: Vec<(&str, &str, &str, Vec<(&str, Vec<(&str, &str, Vec<&str>)>, Vec<Vec<&str>>)>)> = vec![
        ("读书清单", "书籍、作者、阅读状态、评分和摘录索引。默认模板，可删除。", "books", vec![
            ("books", vec![
                ("书名", "文本", vec![]),
                ("作者", "文本", vec![]),
                ("状态", "单选", vec!["在读", "已读", "待读"]),
                ("评分", "数字", vec![]),
                ("标签", "文本", vec![]),
                ("笔记ID", "文本", vec![]),
            ], vec![
                vec!["深入理解计算机系统", "Randal E. Bryant", "已读", "9.5", "技术经典", ""],
                vec!["思考，快与慢", "Daniel Kahneman", "在读", "8.2", "心理学", ""],
                vec!["1984", "George Orwell", "已读", "9.3", "反乌托邦", ""],
                vec!["设计数据密集型应用", "Martin Kleppmann", "待读", "", "系统设计", ""],
            ]),
            ("quotes", vec![
                ("书籍", "文本", vec![]),
                ("摘录", "文本", vec![]),
                ("页码", "文本", vec![]),
                ("标签", "文本", vec![]),
            ], vec![
                vec!["思考，快与慢", "我们对自己认为知道的往往过于自信。", "p.14", "认知偏见"],
                vec!["1984", "谁控制过去就控制未来，谁控制现在就控制过去。", "p.42", ""],
                vec!["深入理解计算机系统", "计算机系统是一个层次化的抽象集合。", "p.2", "系统"],
            ]),
        ]),
        ("联系人模板", "个人 CRM：联系人、公司和互动记录。默认模板，可删除。", "contacts", vec![
            ("people", vec![
                ("姓名", "文本", vec![]),
                ("公司", "文本", vec![]),
                ("职位", "文本", vec![]),
                ("邮箱", "文本", vec![]),
                ("电话", "文本", vec![]),
                ("备注", "文本", vec![]),
            ], vec![
                vec!["张三", "某科技", "工程师", "zhangsan@example.com", "138xxxx", "技术交流会认识"],
                vec!["李四", "某大学", "教授", "lisi@univ.edu", "", "合作论文"],
                vec!["王五", "某创业公司", "CEO", "wangwu@startup.io", "139xxxx", "计划下月沟通合作"],
            ]),
            ("interactions", vec![
                ("联系人", "文本", vec![]),
                ("日期", "文本", vec![]),
                ("方式", "单选", vec!["见面", "电话", "邮件", "微信"]),
                ("内容", "文本", vec![]),
            ], vec![
                vec!["张三", "2026-07-01", "见面", "讨论技术方案"],
                vec!["李四", "2026-06-28", "邮件", "发送论文初稿"],
                vec!["张三", "2026-06-15", "微信", "约下周见面"],
            ]),
        ]),
        ("项目跟踪模板", "任务、负责人、状态、截止日期。默认模板，可删除。", "projects", vec![
            ("tasks", vec![
                ("任务", "文本", vec![]),
                ("负责人", "文本", vec![]),
                ("状态", "单选", vec!["待开始", "进行中", "已完成", "已取消"]),
                ("优先级", "单选", vec!["高", "中", "低"]),
                ("截止日期", "文本", vec![]),
                ("备注", "文本", vec![]),
            ], vec![
                vec!["需求分析", "张三", "已完成", "高", "2026-07-01", ""],
                vec!["原型设计", "李四", "进行中", "高", "2026-07-10", "等待UI评审"],
                vec!["后端开发", "王五", "待开始", "中", "2026-07-20", ""],
                vec!["用户测试", "张三", "待开始", "中", "2026-07-30", "需准备测试脚本"],
            ]),
            ("milestones", vec![
                ("里程碑", "文本", vec![]),
                ("目标日期", "文本", vec![]),
                ("状态", "单选", vec!["达成", "延期", "待定"]),
            ], vec![
                vec!["MVP 发布", "2026-08-01", "待定"],
                vec!["Beta 测试", "2026-08-15", "待定"],
            ]),
        ]),
        ("研究样本表", "实验记录、文献元数据和调研样本。适合后续交给 Agent 做 pandas 分析。", "research", vec![
            ("experiments", vec![
                ("样本编号", "文本", vec![]),
                ("来源", "文本", vec![]),
                ("年龄", "整数", vec![]),
                ("城市", "文本", vec![]),
                ("状态", "单选", vec!["已清洗", "待复核", "新导入"]),
                ("评分", "数字", vec![]),
                ("最后更新", "文本", vec![]),
                ("备注", "文本", vec![]),
            ], vec![
                vec!["S-1024", "问卷星", "28", "上海", "已清洗", "4.6", "2026-07-08", "样本质量高，可纳入主分析"],
                vec!["S-1025", "访谈", "35", "杭州", "待复核", "3.8", "2026-07-08", "补充职业字段"],
                vec!["S-1026", "问卷星", "31", "北京", "已清洗", "4.2", "2026-07-07", "与第二轮样本匹配"],
                vec!["S-1027", "线下访谈", "42", "成都", "新导入", "4.9", "2026-07-07", "需要 Agent 摘要访谈文本"],
                vec!["S-1028", "CSV 导入", "24", "广州", "已清洗", "3.9", "2026-07-06", ""],
                vec!["S-1029", "CSV 导入", "39", "南京", "待复核", "4.1", "2026-07-06", "缺少同意书编号"],
            ]),
        ]),
    ];

    let now = now_iso();
    for (name, desc, file_stem, tables) in &templates {
        let id = uuid::Uuid::new_v4().to_string();
        let db_path = dir.join(format!("{id}.sqlite"));

        let conn = Connection::open(&db_path)
            .map_err(|e| format!("创建模板数据库失败: {e}"))?;
        conn.execute_batch("PRAGMA journal_mode=WAL;").ok();
        ensure_columns_meta_table(&conn)?;

        for (table_name, columns, rows) in tables {
            let mut col_defs = vec![
                "_rowid TEXT PRIMARY KEY NOT NULL".to_string(),
                "_created_at TEXT NOT NULL DEFAULT ''".to_string(),
                "_updated_at TEXT NOT NULL DEFAULT ''".to_string(),
            ];
            let mut col_names: Vec<String> = vec![];
            for (col_name, _, _) in columns {
                let n = sanitize_column_name(col_name);
                col_defs.push(format!("\"{n}\" TEXT"));
                col_names.push(n);
            }
            let create_sql = format!("CREATE TABLE \"{table_name}\" ({})", col_defs.join(", "));
            conn.execute_batch(&create_sql)
                .map_err(|e| format!("创建模板表失败: {e}"))?;

            let column_defs: Vec<ColumnDef> = columns.iter().map(|(n, t, o)| ColumnDef {
                name: n.to_string(),
                col_type: t.to_string(),
                options: o.iter().map(|s| s.to_string()).collect(),
                comment: String::new(),
            }).collect();
            save_column_defs(&conn, table_name, &column_defs)?;
            set_table_owner(&conn, table_name, "user")?;

            // Read any existing _rowid values (should be none for new).
            let existing_ids = existing_row_ids(&conn, table_name).unwrap_or_default();

            for row in rows {
                let mut row_id = uuid::Uuid::new_v4().to_string();
                while existing_ids.contains(&row_id) {
                    row_id = uuid::Uuid::new_v4().to_string();
                }
                let placeholders: Vec<&str> = vec!["?"; col_names.len() + 3];
                let all_cols: Vec<String> = std::iter::once("_rowid".to_string())
                    .chain(std::iter::once("_created_at".to_string()))
                    .chain(std::iter::once("_updated_at".to_string()))
                    .chain(col_names.iter().map(|n| format!("\"{n}\"")))
                    .collect();
                let insert_sql = format!(
                    "INSERT INTO \"{table_name}\" ({}) VALUES ({})",
                    all_cols.join(", "),
                    placeholders.join(", "),
                );
                let mut values: Vec<Box<dyn rusqlite::types::ToSql>> = vec![
                    Box::new(row_id),
                    Box::new(now.clone()),
                    Box::new(now.clone()),
                ];
                for val_str in row {
                    values.push(Box::new(val_str.to_string()));
                }
                let param_refs: Vec<&dyn rusqlite::types::ToSql> = values.iter().map(|v| v.as_ref()).collect();
                conn.execute(&insert_sql, param_refs.as_slice())
                    .map_err(|e| format!("插入模板数据失败: {e}"))?;
            }
        }

        reg.databases.push(DatabaseRegistryEntry {
            id,
            name: name.to_string(),
            description: desc.to_string(),
            created_at: now.clone(),
            updated_at: now.clone(),
            template: true,
        });
    }

    save_registry(state, reg);
    Ok(())
}


// ── Agent / Host API helpers（&AppState）──────────────────────────────────────

pub(crate) fn agent_list_databases(state: &AppState) -> Result<Vec<DatabaseMeta>, String> {
    let dir = ensure_databases_dir(state);
    let mut reg = load_registry(state);
    if reg.databases.is_empty() {
        create_template_databases(state, &dir, &mut reg)?;
    }
    let mut databases: Vec<DatabaseMeta> = vec![];
    for entry in &reg.databases {
        let db_path = dir.join(format!("{}.sqlite", entry.id));
        let tables = if db_path.exists() {
            read_tables_meta(&db_path).unwrap_or_default()
        } else {
            vec![]
        };
        databases.push(DatabaseMeta {
            id: entry.id.clone(),
            name: entry.name.clone(),
            description: entry.description.clone(),
            created_at: entry.created_at.clone(),
            updated_at: entry.updated_at.clone(),
            template: entry.template,
            tables,
        });
    }
    Ok(databases)
}

pub(crate) fn agent_get_schema(state: &AppState, db_id: &str) -> Result<Vec<TableMeta>, String> {
    let conn = open_db(state, db_id)?;
    read_tables_meta_from_conn(&conn)
}

pub(crate) fn agent_query_raw(state: &AppState, db_id: &str, sql: &str) -> Result<QueryResult, String> {
    let trimmed = sql.trim().to_uppercase();
    if !trimmed.starts_with("SELECT") && !trimmed.starts_with("WITH") {
        return Err("仅允许 SELECT 查询".into());
    }
    for keyword in &["INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "ATTACH", "DETACH"] {
        if trimmed.contains(keyword) {
            return Err(format!("不允许使用 {keyword} 语句"));
        }
    }
    let conn = open_db(state, db_id)?;
    let start = std::time::Instant::now();
    let final_sql = if trimmed.contains("LIMIT") {
        sql.to_string()
    } else {
        format!("{sql} LIMIT 10000")
    };
    let mut stmt = conn.prepare(&final_sql).map_err(|e| format!("SQL 错误: {e}"))?;
    let column_count = stmt.column_count();
    let column_names: Vec<String> = (0..column_count)
        .map(|i| stmt.column_name(i).unwrap_or("?").to_string())
        .collect();
    let rows: Vec<Vec<serde_json::Value>> = stmt
        .query_map([], |row| {
            let mut vals = vec![];
            for i in 0..column_count {
                let val: rusqlite::types::Value = row.get(i).unwrap_or(rusqlite::types::Value::Null);
                vals.push(sql_to_json(val));
            }
            Ok(vals)
        })
        .map_err(|e| format!("查询执行失败: {e}"))?
        .filter_map(|r| r.ok())
        .collect();
    let row_count = rows.len() as u64;
    Ok(QueryResult {
        columns: column_names,
        rows,
        row_count,
        elapsed_ms: start.elapsed().as_millis() as u64,
    })
}

pub(crate) fn agent_create_database(state: &AppState, name: &str) -> Result<DatabaseMeta, String> {
    if name.trim().is_empty() {
        return Err("数据库名称不能为空".into());
    }
    let dir = ensure_databases_dir(state);
    let mut reg = load_registry(state);
    let id = uuid::Uuid::new_v4().to_string();
    let now = now_iso();
    let db_path = dir.join(format!("{id}.sqlite"));
    let conn = Connection::open(&db_path).map_err(|e| format!("创建数据库失败: {e}"))?;
    conn.execute_batch("PRAGMA journal_mode=WAL;").map_err(|e| format!("初始化数据库: {e}"))?;
    reg.databases.push(DatabaseRegistryEntry {
        id: id.clone(),
        name: name.to_string(),
        description: String::new(),
        created_at: now.clone(),
        updated_at: now.clone(),
        template: false,
    });
    save_registry(state, &reg);
    Ok(DatabaseMeta {
        id,
        name: name.to_string(),
        description: String::new(),
        created_at: now.clone(),
        updated_at: now,
        template: false,
        tables: vec![],
    })
}

pub(crate) fn agent_create_table(
    state: &AppState,
    db_id: &str,
    table_name: &str,
    description: Option<String>,
    columns: Vec<ColumnDef>,
) -> Result<TableMeta, String> {
    if table_name.trim().is_empty() {
        return Err("表名不能为空".into());
    }
    if columns.is_empty() {
        return Err("至少需要一个列".into());
    }
    let conn = open_db(state, db_id)?;
    let mut col_defs = vec![
        "_rowid TEXT PRIMARY KEY NOT NULL".to_string(),
        "_created_at TEXT NOT NULL DEFAULT ''".to_string(),
        "_updated_at TEXT NOT NULL DEFAULT ''".to_string(),
    ];
    for col in &columns {
        let sql_type = build_sqlite_type(&col.col_type);
        let name = sanitize_column_name(&col.name);
        col_defs.push(format!("\"{name}\" {sql_type}"));
    }
    let sql = format!("CREATE TABLE \"{table_name}\" ({})", col_defs.join(", "));
    conn.execute_batch(&sql).map_err(|e| format!("创建表失败: {e}"))?;
    save_column_defs(&conn, table_name, &columns)?;
    set_table_owner(&conn, table_name, "agent")?;
    update_registry_timestamp(state, db_id);
    Ok(TableMeta {
        name: table_name.to_string(),
        description: description.unwrap_or_default(),
        row_count: 0,
        columns,
        owner: "agent".into(),
    })
}

pub(crate) fn agent_table_owner(state: &AppState, db_id: &str, table_name: &str) -> Result<String, String> {
    let conn = open_db(state, db_id)?;
    get_table_owner(&conn, table_name)
}

pub(crate) fn agent_insert_rows(
    state: &AppState,
    db_id: &str,
    table_name: &str,
    rows: Vec<HashMap<String, serde_json::Value>>,
) -> Result<Vec<String>, String> {
    if rows.is_empty() {
        return Err("行数据不能为空".into());
    }
    let conn = open_db(state, db_id)?;
    let cols = load_column_defs(&conn, table_name)?;
    let col_names: Vec<String> = cols.iter().map(|c| sanitize_column_name(&c.name)).collect();
    let placeholders: Vec<String> = (0..col_names.len() + 3).map(|_| "?".to_string()).collect();
    let all_cols: Vec<String> = std::iter::once("_rowid".to_string())
        .chain(std::iter::once("_created_at".to_string()))
        .chain(std::iter::once("_updated_at".to_string()))
        .chain(col_names.iter().map(|n| format!("\"{n}\"")))
        .collect();
    let sql = format!(
        "INSERT INTO \"{table_name}\" ({}) VALUES ({})",
        all_cols.join(", "),
        placeholders.join(", "),
    );
    let now = now_iso();
    let mut row_ids = vec![];
    for row in &rows {
        let row_id = uuid::Uuid::new_v4().to_string();
        let mut values: Vec<Box<dyn rusqlite::types::ToSql>> = vec![
            Box::new(row_id.clone()),
            Box::new(now.clone()),
            Box::new(now.clone()),
        ];
        for col in &cols {
            let val = row.get(&col.name).cloned().unwrap_or(serde_json::Value::Null);
            values.push(json_to_sql(val));
        }
        let params: Vec<&dyn rusqlite::types::ToSql> = values.iter().map(|v| v.as_ref()).collect();
        conn.execute(&sql, params.as_slice())
            .map_err(|e| format!("插入行失败: {e}"))?;
        row_ids.push(row_id);
    }
    update_registry_timestamp(state, db_id);
    Ok(row_ids)
}

pub(crate) fn agent_delete_rows(
    state: &AppState,
    db_id: &str,
    table_name: &str,
    row_ids: Vec<String>,
) -> Result<u64, String> {
    if row_ids.is_empty() {
        return Ok(0);
    }
    let conn = open_db(state, db_id)?;
    let placeholders: Vec<String> = row_ids
        .iter()
        .enumerate()
        .map(|(i, _)| format!("?{}", i + 1))
        .collect();
    let sql = format!(
        "DELETE FROM \"{table_name}\" WHERE _rowid IN ({})",
        placeholders.join(", ")
    );
    let params: Vec<&dyn rusqlite::types::ToSql> =
        row_ids.iter().map(|s| s as &dyn rusqlite::types::ToSql).collect();
    let deleted = conn
        .execute(&sql, params.as_slice())
        .map_err(|e| format!("删除行失败: {e}"))? as u64;
    update_registry_timestamp(state, db_id);
    Ok(deleted)
}


#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    #[test]
    fn test_read_tables() {
        let path = Path::new("/Users/wuguirong/notes/.inknote/databases/dc8448e0-2246-46a7-a0ae-1ec3ed53db04.sqlite");
        if !path.exists() {
            println!("Test sqlite file not found at {:?}", path);
            return;
        }
        match read_tables_meta(path) {
            Ok(tables) => {
                println!("SUCCESS: tables count = {}", tables.len());
                assert_eq!(tables.len(), 2);
                assert_eq!(tables[0].name, "books");
                assert_eq!(tables[1].name, "quotes");
            }
            Err(e) => {
                panic!("failed to read tables: {}", e);
            }
        }
    }
}


