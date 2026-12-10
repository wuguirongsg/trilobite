//! Permanent deletion of compaction derivatives, including in-flight writers.
use rusqlite::{params, Connection};
use std::path::Path;
use std::time::Duration;

pub(super) fn purge_compaction_data(data_root: &Path, session_id: &str) -> Result<(), String> {
    let dir = data_root.join("trilobite-chat");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut conn = Connection::open(dir.join("runs.db")).map_err(|e| e.to_string())?;
    conn.busy_timeout(Duration::from_secs(5))
        .map_err(|e| e.to_string())?;
    let tx = conn.transaction().map_err(|e| e.to_string())?;
    tx.execute_batch(
        "CREATE TABLE IF NOT EXISTS context_deleted_sessions (session_id TEXT PRIMARY KEY);",
    )
    .map_err(|e| e.to_string())?;
    tx.execute(
        "INSERT OR IGNORE INTO context_deleted_sessions VALUES (?)",
        params![session_id],
    )
    .map_err(|e| e.to_string())?;
    for table in ["context_checkpoints", "context_archives"] {
        let exists: bool = tx
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type='table' AND name=?)",
                params![table],
                |row| row.get(0),
            )
            .map_err(|e| e.to_string())?;
        if exists {
            tx.execute(
                &format!("DELETE FROM {table} WHERE session_id=?"),
                params![session_id],
            )
            .map_err(|e| e.to_string())?;
        }
    }
    tx.commit().map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn deletion_purges_only_its_session_and_blocks_late_writers() {
        let dir = std::env::temp_dir().join(format!(
            "trilobite-compaction-delete-{}",
            std::process::id()
        ));
        std::fs::create_dir_all(dir.join("trilobite-chat")).unwrap();
        let conn = Connection::open(dir.join("trilobite-chat/runs.db")).unwrap();
        conn.execute_batch("CREATE TABLE context_checkpoints(session_id TEXT); CREATE TABLE context_archives(session_id TEXT);
            INSERT INTO context_checkpoints VALUES ('a'),('b'); INSERT INTO context_archives VALUES ('a'),('b');").unwrap();
        purge_compaction_data(&dir, "a").unwrap();
        purge_compaction_data(&dir, "a").unwrap();
        for table in ["context_checkpoints", "context_archives"] {
            assert_eq!(
                conn.query_row(
                    &format!("SELECT count(*) FROM {table} WHERE session_id='a'"),
                    [],
                    |r| r.get::<_, i64>(0)
                )
                .unwrap(),
                0
            );
            assert_eq!(
                conn.query_row(
                    &format!("SELECT count(*) FROM {table} WHERE session_id='b'"),
                    [],
                    |r| r.get::<_, i64>(0)
                )
                .unwrap(),
                1
            );
        }
        assert_eq!(
            conn.query_row(
                "SELECT count(*) FROM context_deleted_sessions WHERE session_id='a'",
                [],
                |r| r.get::<_, i64>(0)
            )
            .unwrap(),
            1
        );
        drop(conn);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn deletion_before_any_archive_exists_still_leaves_a_tombstone() {
        let dir =
            std::env::temp_dir().join(format!("trilobite-compaction-empty-{}", std::process::id()));
        purge_compaction_data(&dir, "a").unwrap();
        let conn = Connection::open(dir.join("trilobite-chat/runs.db")).unwrap();
        assert_eq!(
            conn.query_row("SELECT count(*) FROM context_deleted_sessions", [], |r| r
                .get::<_, i64>(
                0
            ))
            .unwrap(),
            1
        );
        drop(conn);
        std::fs::remove_dir_all(dir).unwrap();
    }
}
