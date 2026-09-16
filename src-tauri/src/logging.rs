//! Host-side unified JSONL logging.
//!
//! Mirrors the sidecar contract (see
//! `.harness/registry/decisions/2026-09-15-unified-logging.md`):
//! `<data root>/logs/host/trilobite.jsonl`, size-based rotation, secret
//! redaction, and a human-readable stderr layer for development.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};

use chrono::Local;
use regex::Regex;
use tracing::field::{Field, Visit};
use tracing_subscriber::fmt::format::Writer;
use tracing_subscriber::fmt::{FmtContext, FormatEvent, FormatFields};
use tracing_subscriber::prelude::*;
use tracing_subscriber::registry::LookupSpan;
use tracing_subscriber::EnvFilter;

pub const SCHEMA_VERSION: u32 = 1;
pub const LOG_FILE_NAME: &str = "trilobite.jsonl";
pub const MAX_BYTES: u64 = 5 * 1024 * 1024;
pub const BACKUP_COUNT: usize = 5;
pub const SOURCES: [&str; 3] = ["host", "sidecar", "ui"];
const READ_LIMIT_MAX: usize = 200;
const REDACTED: &str = "[REDACTED]";

fn level_rank(level: &str) -> u8 {
    match level.to_ascii_uppercase().as_str() {
        "DEBUG" => 10,
        "INFO" => 20,
        "WARNING" => 30,
        "ERROR" => 40,
        "CRITICAL" => 50,
        _ => 0,
    }
}

fn redact_patterns() -> &'static [Regex] {
    static PATTERNS: OnceLock<Vec<Regex>> = OnceLock::new();
    PATTERNS.get_or_init(|| {
        vec![
            Regex::new(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+").unwrap(),
            Regex::new(r"\bsk-[A-Za-z0-9_\-]{8,}").unwrap(),
            Regex::new(
                r"(?i)\b(api[_-]?key|apikey|authorization|access[_-]?token|refresh[_-]?token|token|password|passwd|secret)\b\s*[:=]\s*\S+",
            )
            .unwrap(),
        ]
    })
}

pub fn redact_text(text: &str) -> String {
    let mut redacted = text.to_string();
    for pattern in redact_patterns() {
        redacted = pattern.replace_all(&redacted, REDACTED).to_string();
    }
    redacted
}

pub fn logs_root(data_root: &Path) -> PathBuf {
    data_root.join("logs")
}

pub fn host_log_path(data_root: &Path) -> PathBuf {
    logs_root(data_root).join("host").join(LOG_FILE_NAME)
}

pub fn ui_log_path(data_root: &Path) -> PathBuf {
    logs_root(data_root).join("ui").join(LOG_FILE_NAME)
}

#[derive(serde::Deserialize)]
pub struct UiLogEntry {
    pub level: String,
    pub message: String,
    #[serde(default)]
    pub logger: Option<String>,
    #[serde(default)]
    pub session_id: Option<String>,
    #[serde(default)]
    pub run_id: Option<String>,
    #[serde(default)]
    pub conversation_id: Option<String>,
    #[serde(default)]
    pub project_id: Option<String>,
    #[serde(default)]
    pub generation_id: Option<String>,
    #[serde(default)]
    pub event: Option<String>,
}

/// Append UI console entries to `<data root>/logs/ui/trilobite.jsonl`.
pub fn append_ui_entries(data_root: &Path, entries: &[UiLogEntry]) -> Result<(), String> {
    if entries.is_empty() {
        return Ok(());
    }
    let mut writer = RotatingWriter::open(&ui_log_path(data_root), MAX_BYTES, BACKUP_COUNT)
        .map_err(|error| error.to_string())?;
    for entry in entries {
        let mut payload = serde_json::json!({
            "schema_version": SCHEMA_VERSION,
            "ts": Local::now().to_rfc3339(),
            "level": entry.level,
            "source": "ui",
            "logger": entry.logger.clone().unwrap_or_else(|| "ui.console".to_string()),
            "message": redact_text(&entry.message),
        });
        let object = payload.as_object_mut().expect("object payload");
        let correlation = [
            ("session_id", &entry.session_id),
            ("run_id", &entry.run_id),
            ("conversation_id", &entry.conversation_id),
            ("project_id", &entry.project_id),
            ("generation_id", &entry.generation_id),
            ("event", &entry.event),
        ];
        for (key, value) in correlation {
            if let Some(value) = value {
                if !value.is_empty() {
                    object.insert(key.to_string(), serde_json::Value::String(redact_text(value)));
                }
            }
        }
        let line = serde_json::to_string(&payload).map_err(|error| error.to_string())?;
        writer
            .write_all(line.as_bytes())
            .map_err(|error| error.to_string())?;
        writer.write_all(b"\n").map_err(|error| error.to_string())?;
    }
    writer.flush().map_err(|error| error.to_string())?;
    tracing::debug!(
        target: "trilobite::logging",
        entries = entries.len(),
        "appended ui log entries"
    );
    Ok(())
}

/// Read matching entries newest-first, bounded by `limit` (max 200).
pub fn read_recent_entries(
    data_root: &Path,
    source: Option<&str>,
    level: Option<&str>,
    pattern: Option<&str>,
    limit: usize,
) -> Result<Vec<serde_json::Value>, String> {
    let capped = limit.clamp(1, READ_LIMIT_MAX);
    let min_rank = level_rank(level.unwrap_or(""));
    let matcher = match pattern {
        Some(value) if !value.is_empty() => Some(Regex::new(value).map_err(|e| e.to_string())?),
        _ => None,
    };

    let sources: Vec<&str> = match source {
        Some(value) if !value.is_empty() => vec![value],
        _ => SOURCES.to_vec(),
    };

    let mut files: Vec<PathBuf> = Vec::new();
    for name in sources {
        let dir = logs_root(data_root).join(name);
        let Ok(dir_entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in dir_entries.flatten() {
            let path = entry.path();
            let matches_name = path
                .file_name()
                .map(|name| name.to_string_lossy().starts_with(LOG_FILE_NAME))
                .unwrap_or(false);
            if matches_name {
                files.push(path);
            }
        }
    }
    files.sort_by_key(|path| fs::metadata(path).and_then(|meta| meta.modified()).ok());

    let mut collected: Vec<serde_json::Value> = Vec::new();
    for path in files.iter().rev() {
        let content = match fs::read_to_string(path) {
            Ok(content) => content,
            Err(_) => continue,
        };
        for line in content.lines().rev() {
            let line = line.trim();
            if line.is_empty() {
                continue;
            }
            let Ok(value) = serde_json::from_str::<serde_json::Value>(line) else {
                continue;
            };
            let entry_level = value.get("level").and_then(|item| item.as_str()).unwrap_or("");
            if level_rank(entry_level) < min_rank {
                continue;
            }
            if let Some(matcher) = &matcher {
                let message = value.get("message").and_then(|item| item.as_str()).unwrap_or("");
                if !matcher.is_match(message) {
                    continue;
                }
            }
            collected.push(value);
            if collected.len() >= capped {
                return Ok(collected);
            }
        }
    }
    Ok(collected)
}

fn backup_path(base: &Path, index: usize) -> PathBuf {
    let mut name = base.file_name().unwrap_or_default().to_os_string();
    name.push(format!(".{index}"));
    base.with_file_name(name)
}

pub struct RotatingWriter {
    path: PathBuf,
    file: File,
    written: u64,
    max_bytes: u64,
    backups: usize,
}

impl RotatingWriter {
    pub fn open(path: &Path, max_bytes: u64, backups: usize) -> io::Result<Self> {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)?;
        }
        let file = OpenOptions::new().create(true).append(true).open(path)?;
        let written = file.metadata().map(|meta| meta.len()).unwrap_or(0);
        Ok(Self {
            path: path.to_path_buf(),
            file,
            written,
            max_bytes,
            backups,
        })
    }

    fn rotate(&mut self) -> io::Result<()> {
        self.file.flush()?;
        if self.backups > 0 {
            let _ = fs::remove_file(backup_path(&self.path, self.backups));
            for index in (1..self.backups).rev() {
                let from = backup_path(&self.path, index);
                if from.exists() {
                    let _ = fs::rename(&from, backup_path(&self.path, index + 1));
                }
            }
            if self.path.exists() {
                fs::rename(&self.path, backup_path(&self.path, 1))?;
            }
        }
        self.file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.path)?;
        self.written = 0;
        Ok(())
    }
}

impl Write for RotatingWriter {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        if self.max_bytes > 0 && self.written > 0 && self.written + buf.len() as u64 > self.max_bytes {
            self.rotate()?;
        }
        let written = self.file.write(buf)?;
        self.written += written as u64;
        Ok(written)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.file.flush()
    }
}

#[derive(Clone)]
struct SharedWriter(Arc<Mutex<RotatingWriter>>);

struct SharedWriterGuard(Arc<Mutex<RotatingWriter>>);

impl Write for SharedWriterGuard {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.0.lock().unwrap().write(buf)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.0.lock().unwrap().flush()
    }
}

impl<'a> tracing_subscriber::fmt::MakeWriter<'a> for SharedWriter {
    type Writer = SharedWriterGuard;

    fn make_writer(&'a self) -> Self::Writer {
        SharedWriterGuard(self.0.clone())
    }
}

const CORRELATION_KEYS: [&str; 6] = [
    "session_id",
    "run_id",
    "conversation_id",
    "project_id",
    "generation_id",
    "event",
];

#[derive(Default)]
struct MessageVisitor {
    message: String,
    fields: Vec<(String, String)>,
}

impl MessageVisitor {
    fn push_field(&mut self, key: &str, value: String) {
        if key == "message" {
            self.message = value;
            return;
        }
        self.fields.push((key.to_string(), value));
    }

    fn correlation(&self) -> Vec<(&str, &str)> {
        let mut found = Vec::new();
        for key in CORRELATION_KEYS {
            if let Some((_, value)) = self.fields.iter().find(|(name, _)| name == key) {
                found.push((key, value.as_str()));
            }
        }
        found
    }

    fn extras(&self) -> Vec<(&str, &str)> {
        self.fields
            .iter()
            .filter(|(name, _)| !CORRELATION_KEYS.contains(&name.as_str()))
            .map(|(name, value)| (name.as_str(), value.as_str()))
            .collect()
    }
}

impl Visit for MessageVisitor {
    fn record_debug(&mut self, field: &Field, value: &dyn std::fmt::Debug) {
        self.push_field(field.name(), format!("{value:?}"));
    }

    fn record_str(&mut self, field: &Field, value: &str) {
        self.push_field(field.name(), value.to_string());
    }
}

struct JsonlEventFormat;

impl<S, N> FormatEvent<S, N> for JsonlEventFormat
where
    S: tracing::Subscriber + for<'a> LookupSpan<'a>,
    N: for<'a> FormatFields<'a> + 'static,
{
    fn format_event(
        &self,
        _ctx: &FmtContext<'_, S, N>,
        mut writer: Writer<'_>,
        event: &tracing::Event<'_>,
    ) -> std::fmt::Result {
        let mut visitor = MessageVisitor::default();
        event.record(&mut visitor);
        let metadata = event.metadata();
        let mut payload = serde_json::json!({
            "schema_version": SCHEMA_VERSION,
            "ts": Local::now().to_rfc3339(),
            "level": metadata.level().as_str(),
            "source": "host",
            "logger": metadata.target(),
            "message": redact_text(&visitor.message),
        });
        if let Some(object) = payload.as_object_mut() {
            for (key, value) in visitor.correlation().into_iter().chain(visitor.extras()) {
                object.insert(
                    key.to_string(),
                    serde_json::Value::String(redact_text(value)),
                );
            }
        }
        let line = serde_json::to_string(&payload).map_err(|_| std::fmt::Error)?;
        write!(writer, "{line}")?;
        writeln!(writer)
    }
}

/// Install the host logging subscriber. Falls back to stderr-only when the
/// log file cannot be opened so a logging failure never blocks startup.
pub fn init(data_root: &Path) {
    let filter = EnvFilter::try_from_default_env()
        .unwrap_or_else(|_| EnvFilter::new("info,trilobite::logging=debug"));

    match RotatingWriter::open(&host_log_path(data_root), MAX_BYTES, BACKUP_COUNT) {
        Ok(writer) => {
            let file_writer = SharedWriter(Arc::new(Mutex::new(writer)));
            let _ = tracing_subscriber::registry()
                .with(filter)
                .with(
                    tracing_subscriber::fmt::layer()
                        .event_format(JsonlEventFormat)
                        .with_writer(file_writer),
                )
                .with(tracing_subscriber::fmt::layer().with_writer(std::io::stderr))
                .try_init();
        }
        Err(_) => {
            let _ = tracing_subscriber::registry()
                .with(filter)
                .with(tracing_subscriber::fmt::layer().with_writer(std::io::stderr))
                .try_init();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_dir() -> PathBuf {
        let stamp = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|elapsed| elapsed.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!("tlb-logging-{}-{stamp}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn redact_text_masks_secrets() {
        let text = "api_key=sk-abcdefgh12345 Authorization: Bearer abc.def token=xyz password: hunter2";
        let redacted = redact_text(text);
        assert!(!redacted.contains("sk-abcdefgh12345"));
        assert!(!redacted.contains("abc.def"));
        assert!(!redacted.contains("hunter2"));
        assert!(redacted.contains(REDACTED));
    }

    #[test]
    fn append_ui_entries_writes_redacted_jsonl() {
        let dir = temp_dir();
        let entries = vec![UiLogEntry {
            level: "error".into(),
            message: "failed api_key=secretvalue".into(),
            logger: Some("ui.test".into()),
            session_id: Some("s1".into()),
            run_id: None,
            conversation_id: None,
            project_id: None,
            generation_id: None,
            event: None,
        }];
        append_ui_entries(&dir, &entries).unwrap();
        let content = fs::read_to_string(ui_log_path(&dir)).unwrap();
        let payload: serde_json::Value = serde_json::from_str(content.trim()).unwrap();
        assert_eq!(payload["source"], "ui");
        assert_eq!(payload["level"], "error");
        assert_eq!(payload["session_id"], "s1");
        assert!(!payload["message"].as_str().unwrap().contains("secretvalue"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn read_recent_entries_filters_by_level_and_limit() {
        let dir = temp_dir();
        let make = |level: &str, message: &str| UiLogEntry {
            level: level.into(),
            message: message.into(),
            logger: None,
            session_id: None,
            run_id: None,
            conversation_id: None,
            project_id: None,
            generation_id: None,
            event: None,
        };
        append_ui_entries(&dir, &[make("info", "hello"), make("error", "boom")]).unwrap();

        let all = read_recent_entries(&dir, Some("ui"), None, None, 50).unwrap();
        assert_eq!(all.len(), 2);
        let only_errors = read_recent_entries(&dir, Some("ui"), Some("error"), None, 50).unwrap();
        assert_eq!(only_errors.len(), 1);
        assert_eq!(only_errors[0]["message"], "boom");
        let limited = read_recent_entries(&dir, Some("ui"), None, None, 1).unwrap();
        assert_eq!(limited.len(), 1);
        assert_eq!(limited[0]["message"], "boom");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn host_log_path_lives_under_data_root() {
        let root = Path::new("/tmp/tlb-root");
        assert_eq!(
            host_log_path(root),
            root.join("logs").join("host").join(LOG_FILE_NAME)
        );
    }

    #[test]
    fn rotating_writer_bounds_size_and_keeps_backups() {
        let dir = temp_dir();
        let path = dir.join("trilobite.jsonl");
        let mut writer = RotatingWriter::open(&path, 200, 2).unwrap();
        for index in 0..40 {
            writeln!(writer, "{{\"n\":{index},\"pad\":\"{}\"}}", "x".repeat(40)).unwrap();
        }
        writer.flush().unwrap();
        drop(writer);

        let mut files: Vec<PathBuf> = fs::read_dir(&dir)
            .unwrap()
            .flatten()
            .map(|entry| entry.path())
            .collect();
        files.sort();
        assert!(files.len() >= 2, "expected rotation backups, got {files:?}");
        let total: u64 = files
            .iter()
            .map(|file| fs::metadata(file).unwrap().len())
            .sum();
        assert!(total <= 200 * 4);
        let _ = fs::remove_dir_all(&dir);
    }
}
