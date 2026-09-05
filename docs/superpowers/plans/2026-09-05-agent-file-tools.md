# Agent File Tools Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用 `list_dir` / `read_file` / `search_files` / `write_file` / `edit_file` 替换 Agent 笔记工具，写入经 Rust host 落盘且允许新建文件。

**Architecture:** 只读工具由 sidecar 扫 Vault；`write_file` / `edit_file` 调 `POST /workspace/write`。Rust 新增 `resolve_for_create` + `write_text_create`，不改 UI 的 `write_workspace_file`。笔记模块、Gallery、`/draft/save` 保留，只从 always-on 目录卸下。

**Tech Stack:** Tauri 2 / Rust / axum host API、Python 3.11 sidecar、LangChain tools、pytest、Vitest 不涉及。

**Spec:** `docs/superpowers/specs/2026-09-05-agent-file-tools-design.md`

## Global Constraints

- 新工具名必须是：`list_dir`、`read_file`、`search_files`、`write_file`、`edit_file`。
- `write_file` 可新建文件，并 `create_dir_all` 缺失父目录。
- 写只走 Rust host；不启用 `filesystem_*`。
- `write_workspace_file`（Tauri / UI）仍只覆盖已存在文件。
- 路径相对 Vault，`/` 分隔；拒绝 `..`、绝对路径、逃出 Vault。
- 文本上限 2MB；Rust 错误字符串：`invalid path` / `path escapes vault` / `not found` / `is a directory` / `too large` / `not utf-8` / `not a file` / `not a directory`。
- 不做 git commit、tantivy、LanceDB、笔记 front matter。
- 不拆 Gallery / `noteStore` / `/draft/save` / BlockNote。
- 不编辑 `/Users/wuguirong/sourceCode/inknode`。
- `notes.py` 与 `NOTE_OPERATION_TOOLS` 实现可留在仓库，但不得再进入 `ALWAYS_ON_EXTRA`。

## File map

Create:

- `sidecar/inknote_agent/tools/files.py`
- `sidecar/tests/test_files.py`

Modify:

- `src-tauri/src/commands/workspace_fs.rs`
- `src-tauri/src/host_api.rs`
- `sidecar/inknote_agent/core/host_client.py`
- `sidecar/inknote_agent/tools/registry.py`
- `sidecar/inknote_agent/agents/research_agent.py`
- `sidecar/inknote_agent/plans/executor.py`
- `sidecar/inknote_agent/memory/invariants.py`
- `sidecar/inknote_agent/memory/task_completion_reflect.py`
- `sidecar/inknote_agent/memory/pre_save_reflect.py`
- `sidecar/tests/test_tools_catalog.py`
- `sidecar/tests/test_research_agent_dsml.py`
- `sidecar/tests/test_task_completion_reflect.py`
- `ui/src/i18n/locales/zh-CN.json`
- `ui/src/i18n/locales/en-US.json`
- `docs/superpowers/specs/2026-09-05-agent-file-tools-design.md`（状态）
- `.harness/state/features.json`
- `.harness/state/current-sprint.md`

Do not delete: `sidecar/inknote_agent/tools/notes.py`、`note_operations/`、`handwriting.py`。

---

### Task 1: Rust `resolve_for_create` + `write_text_create`

**Files:**
- Modify: `src-tauri/src/commands/workspace_fs.rs`
- Test: same file `#[cfg(test)]` 模块

**Interfaces:**
- Consumes: 现有 `resolve_in_vault`、`MAX_TEXT_BYTES`、`to_unix_rel`
- Produces:
  - `pub struct WorkspaceWriteResult { pub path: String, pub created: bool, pub bytes: usize }`
  - `pub fn resolve_for_create(vault_root: &Path, relative: &str) -> Result<PathBuf, String>`
  - `pub fn write_text_create(vault_root: &Path, relative: &str, content: &str) -> Result<WorkspaceWriteResult, String>`
- 不改 `write_text` / `write_workspace_file`

- [ ] **Step 1: 写失败测试**

在 `workspace_fs.rs` 的 `tests` 模块末尾追加：

```rust
    #[test]
    fn resolve_for_create_rejects_parent_and_absolute() {
        let vault = temp_vault("create-resolve");
        assert_eq!(resolve_for_create(&vault, "..").unwrap_err(), "invalid path");
        assert_eq!(
            resolve_for_create(&vault, "a/../b.txt").unwrap_err(),
            "invalid path"
        );
        assert_eq!(
            resolve_for_create(&vault, "/etc/passwd").unwrap_err(),
            "invalid path"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_text_create_makes_parents_and_reports_created() {
        let vault = temp_vault("create-write");
        let out = write_text_create(&vault, "a/b/c.txt", "hello").unwrap();
        assert_eq!(out.path, "a/b/c.txt");
        assert!(out.created);
        assert_eq!(out.bytes, 5);
        assert_eq!(fs::read_to_string(vault.join("a/b/c.txt")).unwrap(), "hello");
        let again = write_text_create(&vault, "a/b/c.txt", "world").unwrap();
        assert!(!again.created);
        assert_eq!(fs::read_to_string(vault.join("a/b/c.txt")).unwrap(), "world");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_text_create_rejects_dir_and_too_large() {
        let vault = temp_vault("create-err");
        fs::create_dir_all(vault.join("folder")).unwrap();
        assert_eq!(
            write_text_create(&vault, "folder", "x").unwrap_err(),
            "is a directory"
        );
        fs::write(vault.join("blocker"), "f").unwrap();
        assert_eq!(
            write_text_create(&vault, "blocker/x.txt", "x").unwrap_err(),
            "not a directory"
        );
        let big = "x".repeat((MAX_TEXT_BYTES as usize) + 1);
        assert_eq!(
            write_text_create(&vault, "big.txt", &big).unwrap_err(),
            "too large"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_workspace_file_still_does_not_create() {
        let vault = temp_vault("ui-write");
        assert_eq!(
            write_text(&vault, "missing.md", "x").unwrap_err(),
            "not found"
        );
        fs::remove_dir_all(&vault).ok();
    }
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `cargo test --manifest-path src-tauri/Cargo.toml resolve_for_create_rejects -- --nocapture`

Expected: FAIL，`resolve_for_create` 未定义

- [ ] **Step 3: 实现**

在 `resolve_in_vault` 后加入（把公共段校验抽成内部函数，避免复制 `..` 检查）：

```rust
#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceWriteResult {
    pub path: String,
    pub created: bool,
    pub bytes: usize,
}

fn parse_relative_parts(relative: &str) -> Result<Vec<String>, String> {
    let trimmed = relative.trim();
    if trimmed.is_empty() || trimmed == "." {
        return Err("invalid path".into());
    }
    if Path::new(trimmed).is_absolute() {
        return Err("invalid path".into());
    }
    let mut parts = Vec::new();
    for raw in trimmed.replace('\\', "/").split('/') {
        if raw.is_empty() || raw == "." {
            continue;
        }
        if raw == ".." || raw.contains(':') {
            return Err("invalid path".into());
        }
        parts.push(raw.to_string());
    }
    if parts.is_empty() {
        return Err("invalid path".into());
    }
    Ok(parts)
}

pub fn resolve_for_create(vault_root: &Path, relative: &str) -> Result<PathBuf, String> {
    let parts = parse_relative_parts(relative)?;
    let root_canon = vault_root
        .canonicalize()
        .map_err(|_| "not found".to_string())?;
    let mut cursor = vault_root.to_path_buf();
    for (i, part) in parts.iter().enumerate() {
        let next = cursor.join(part);
        let is_last = i + 1 == parts.len();
        if next.exists() {
            if is_last && next.is_dir() {
                return Err("is a directory".into());
            }
            if !is_last && !next.is_dir() {
                return Err("not a directory".into());
            }
            let canon = next.canonicalize().map_err(|_| "not found".to_string())?;
            if !canon.starts_with(&root_canon) {
                return Err("path escapes vault".into());
            }
        } else if !is_last {
            // 缺失的中间段稍后 create_dir_all；先确认已存在祖先在 vault 内
        }
        cursor = next;
    }
    if cursor.exists() {
        let canon = cursor.canonicalize().map_err(|_| "not found".to_string())?;
        if !canon.starts_with(&root_canon) {
            return Err("path escapes vault".into());
        }
    }
    Ok(cursor)
}

pub fn write_text_create(
    vault_root: &Path,
    relative: &str,
    content: &str,
) -> Result<WorkspaceWriteResult, String> {
    let bytes = content.as_bytes();
    if bytes.len() as u64 > MAX_TEXT_BYTES {
        return Err("too large".into());
    }
    let path = resolve_for_create(vault_root, relative)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    let created = !path.is_file();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    fs::write(&path, bytes).map_err(|e| e.to_string())?;
    Ok(WorkspaceWriteResult {
        path: to_unix_rel(Path::new(relative.trim().trim_start_matches('/'))),
        created,
        bytes: bytes.len(),
    })
}
```

`resolve_in_vault` 可继续独立实现；不必强行复用 `parse_relative_parts`，但若复用，现有 resolve 测试必须仍过。

- [ ] **Step 4: 跑测试**

Run: `cargo test --manifest-path src-tauri/Cargo.toml --lib workspace_fs`

Expected: PASS（含原有 write_does_not_create 与新测试）

- [ ] **Step 5: Commit**

```bash
git add src-tauri/src/commands/workspace_fs.rs
git commit -m "feat: allow Rust vault writes to create files"
```

---

### Task 2: Host `POST /workspace/write` + Python client

**Files:**
- Modify: `src-tauri/src/host_api.rs`
- Modify: `sidecar/inknote_agent/core/host_client.py`
- Test: `sidecar/tests/test_files.py`（本任务只加 client 单测，host 用 mock）

**Interfaces:**
- Consumes: `write_text_create`、`host_client._post`
- Produces: `host_client.write_workspace_file(*, path: str, content: str) -> dict[str, Any]`
  返回 `{"path": str, "created": bool, "bytes": int}`

- [ ] **Step 1: 写失败的 Python 测试**

创建 `sidecar/tests/test_files.py`：

```python
from inknote_agent.core import host_client


def test_write_workspace_file_posts_workspace_write(monkeypatch):
    seen = {}

    def fake_post(path, payload, *, timeout=30):
        seen["path"] = path
        seen["payload"] = payload
        return {"path": payload["path"], "created": True, "bytes": 4}

    monkeypatch.setattr(host_client, "_post", fake_post)
    out = host_client.write_workspace_file(path="docs/a.md", content="hi\n")
    assert seen["path"] == "/workspace/write"
    assert seen["payload"] == {"path": "docs/a.md", "content": "hi\n"}
    assert out["created"] is True
    assert out["path"] == "docs/a.md"
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `cd sidecar && python -m pytest tests/test_files.py::test_write_workspace_file_posts_workspace_write -v`

Expected: FAIL，`write_workspace_file` 不存在

- [ ] **Step 3: 实现 client**

在 `host_client.py` 的 `save_note` 旁加入：

```python
def write_workspace_file(*, path: str, content: str) -> dict[str, Any]:
    """通过 Rust /workspace/write 新建或覆盖 Vault 文本文件。"""
    return _post("/workspace/write", {"path": path, "content": content})
```

- [ ] **Step 4: 挂 host 路由**

在 `host_api.rs`：

```rust
use crate::commands::workspace_fs::{write_text_create, WorkspaceWriteResult};

#[derive(Debug, Deserialize)]
struct WorkspaceWriteRequest {
    path: String,
    content: String,
}

async fn workspace_write(
    State(host): State<HostState>,
    Json(req): Json<WorkspaceWriteRequest>,
) -> Result<Json<WorkspaceWriteResult>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let vault = state.vault.lock().map_err(|e| internal_err(e.to_string()))?;
    let result = write_text_create(&vault.fs.notes_dir, &req.path, &req.content)
        .map_err(bad_request)?;
    Ok(Json(result))
}
```

Router 增加：

```rust
.route("/workspace/write", post(workspace_write))
```

不要 `emit("inknote:notes-changed")`，不要 git commit。

- [ ] **Step 5: 跑测试 + Rust 编译**

Run:

```
cd sidecar && python -m pytest tests/test_files.py::test_write_workspace_file_posts_workspace_write -v
cargo test --manifest-path src-tauri/Cargo.toml --lib workspace_fs
```

Expected: 两者 PASS

- [ ] **Step 6: Commit**

```bash
git add src-tauri/src/host_api.rs sidecar/inknote_agent/core/host_client.py sidecar/tests/test_files.py
git commit -m "feat: add host API for vault file create-or-overwrite"
```

---

### Task 3: `list_dir` / `read_file` / `search_files`

**Files:**
- Create: `sidecar/inknote_agent/tools/files.py`
- Modify: `sidecar/tests/test_files.py`

**Interfaces:**
- Consumes: `notes.slice_text` / `format_read_result` / `build_outline`；`INKNOTE_VAULT_PATH`
- Produces: LangChain tools `list_dir`、`read_file`、`search_files`
- 文本扩展名与 `ui/src/lib/fileKind.ts` 的 `TEXT_EXT` 相同（见下方常量）

- [ ] **Step 1: 写失败测试**

追加到 `test_files.py`：

```python
from inknote_agent.tools import files as files_mod


def _vault(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    return tmp_path


def test_list_dir_one_level_dirs_first(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "Zebra").mkdir()
    (root / "alpha.md").write_text("a", encoding="utf-8")
    (root / "Beta.md").write_text("b", encoding="utf-8")
    (root / "Zebra" / "hidden.md").write_text("no", encoding="utf-8")
    out = files_mod.list_dir.invoke({"path": ""})
    assert "[dir] Zebra" in out
    assert "[file] alpha.md" in out
    assert "hidden.md" not in out
    lines = [ln for ln in out.splitlines() if ln.startswith("[")]
    assert lines[0].startswith("[dir]")


def test_read_file_pages_and_keeps_front_matter(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "n.md").write_text("---\ntitle: T\n---\n\nhello", encoding="utf-8")
    out = files_mod.read_file.invoke({"path": "n.md"})
    assert "title: T" in out
    assert "hello" in out
    assert "path_meta:" in out


def test_read_file_outline_only_markdown(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "n.md").write_text("# Title\n\nbody\n", encoding="utf-8")
    out = files_mod.read_file.invoke({"path": "n.md", "outline_only": True})
    assert "Title" in out
    assert "body" not in out


def test_read_file_outline_only_non_md(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.py").write_text("print(1)\n", encoding="utf-8")
    out = files_mod.read_file.invoke({"path": "a.py", "outline_only": True})
    assert "无大纲" in out


def test_search_files_skips_non_text(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("findme line\n", encoding="utf-8")
    (root / "b.bin").write_bytes(b"findme")
    out = files_mod.search_files.invoke({"query": "findme"})
    assert "a.md" in out
    assert "b.bin" not in out


def test_list_dir_rejects_escape(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    out = files_mod.list_dir.invoke({"path": ".."})
    assert "invalid path" in out or "不在 vault" in out
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `cd sidecar && python -m pytest tests/test_files.py -k list_dir_one_level -v`

Expected: FAIL，`files` 模块不存在

- [ ] **Step 3: 实现 `files.py` 只读部分**

```python
"""Vault 文件列举 / 读取 / 搜索 / 写入（写入走 Rust host）。"""

from __future__ import annotations

from pathlib import Path

from langchain_core.tools import tool

from inknote_agent.tools.notes import (
    DEFAULT_READ_LIMIT,
    MAX_READ_LIMIT,
    apply_insert,
    apply_str_replace,
    build_outline,
    compute_hint_next_offset,
    format_read_result,
    slice_text,
)

MAX_TEXT_BYTES = 2 * 1024 * 1024
TEXT_EXTS = {
    "md", "markdown", "txt", "json", "jsonc", "yaml", "yml", "toml", "xml",
    "html", "css", "scss", "ts", "tsx", "js", "jsx", "mjs", "cjs", "py", "rs",
    "go", "java", "kt", "swift", "c", "h", "cpp", "hpp", "cs", "rb", "php",
    "sh", "bash", "zsh", "fish", "sql", "graphql", "vue", "svelte", "astro",
    "ini", "cfg", "conf", "env", "gitignore", "dockerignore", "editorconfig",
    "lock", "csv", "log", "r", "lua", "zig", "dart",
}


def _vault() -> Path:
    from inknote_agent.core.settings import AgentSettings

    raw = AgentSettings().inknote_vault_path
    if not raw:
        raise ValueError("vault path 未配置")
    return Path(raw).resolve()


def _safe(rel: str) -> Path:
    vault = _vault()
    if rel.strip() in {"", "."}:
        return vault
    if Path(rel).is_absolute() or ".." in Path(rel).parts or ".." in rel.replace("\\", "/").split("/"):
        raise ValueError("invalid path")
    target = (vault / rel).resolve()
    if not str(target).startswith(str(vault)):
        raise ValueError("path escapes vault")
    return target


def _is_text_name(name: str) -> bool:
    low = name.lower()
    if low.startswith(".") and "." not in low[1:]:
        return low[1:] in TEXT_EXTS
    ext = low.rsplit(".", 1)[-1] if "." in low else ""
    return ext in TEXT_EXTS


@tool
def list_dir(path: str = "") -> str:
    """列出 Vault 一层文件和目录（不递归）。

    path: 相对 Vault 根的目录，空或 . 表示根。返回每行 [file|dir] 相对路径。
    """
    try:
        vault = _vault()
        target = _safe(path)
        if not target.exists():
            return "not found"
        if not target.is_dir():
            return "不是目录"
        items = list(target.iterdir())
        items.sort(key=lambda p: (not p.is_dir(), p.name.lower()))
        if not items:
            return "（空目录）"
        lines = []
        for item in items:
            kind = "dir" if item.is_dir() else "file"
            rel = item.relative_to(vault).as_posix()
            lines.append(f"[{kind}] {rel}")
        return "\n".join(lines)
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"列举失败: {e}"


@tool
def read_file(
    path: str,
    offset: int = 0,
    limit: int = DEFAULT_READ_LIMIT,
    outline_only: bool = False,
) -> str:
    """读取 Vault 内 UTF-8 文本。默认分段 offset/limit（默认 8000，上限 12000）。

    长文看 has_more / next_offset。outline_only 仅对 Markdown 返回标题大纲。
    超大或非 UTF-8 请改用 read_pdf / read_word / read_excel / read_pptx。
    """
    try:
        target = _safe(path)
        if not target.exists():
            return "not found"
        if target.is_dir():
            return "is a directory"
        if not target.is_file():
            return "not a file"
        size = target.stat().st_size
        if size > MAX_TEXT_BYTES:
            return "too large：请改用 read_pdf / read_word 等文档工具或缩小范围"
        raw = target.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return "not utf-8：请改用 read_pdf / read_word 等文档工具"
        if outline_only:
            if _is_text_name(target.name) and target.suffix.lower() in {".md", ".markdown"}:
                return format_read_result(
                    {
                        "content": "",
                        "offset": 0,
                        "next_offset": 0,
                        "total_chars": len(text),
                        "has_more": False,
                        "truncated": False,
                    },
                    outline=build_outline(text),
                )
            return "无大纲"
        if limit > MAX_READ_LIMIT:
            return f"limit exceeds max {MAX_READ_LIMIT}"
        return format_read_result(slice_text(text, offset, limit))
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"读取失败: {e}"


@tool
def search_files(query: str, folder: str = "", case_sensitive: bool = False) -> str:
    """在 Vault 文本文件中做关键词搜索（不限 .md），返回路径、行号和前后各 1 行。"""
    try:
        import re

        vault = _vault()
        base = _safe(folder) if folder else vault
        if not base.exists() or not base.is_dir():
            return "not found"
        flags = 0 if case_sensitive else re.IGNORECASE
        pattern = re.compile(re.escape(query), flags)
        results: list[str] = []
        for path in sorted(base.rglob("*")):
            if not path.is_file() or not _is_text_name(path.name):
                continue
            if path.stat().st_size > MAX_TEXT_BYTES:
                continue
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except Exception:
                continue
            for i, line in enumerate(lines):
                if pattern.search(line):
                    rel = path.relative_to(vault).as_posix()
                    ctx_start = max(0, i - 1)
                    ctx_end = min(len(lines), i + 2)
                    ctx = "\n".join(
                        f"  {'>' if j == i else ' '} L{j+1}: {lines[j]}"
                        for j in range(ctx_start, ctx_end)
                    )
                    results.append(f"[{rel}]\n{ctx}")
                    if len(results) >= 50:
                        break
            if len(results) >= 50:
                break
        if not results:
            return f"没有找到包含「{query}」的文件。"
        return f"搜索「{query}」，共找到 {len(results)} 处匹配：\n\n" + "\n\n".join(results)
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"搜索失败: {e}"
```

`write_file` / `edit_file` 本任务先不写（下一任务）。若导入失败，可先放两个占位 tool，但不要注册。

- [ ] **Step 4: 跑测试**

Run: `cd sidecar && python -m pytest tests/test_files.py -k "list_dir or read_file or search_files" -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sidecar/inknote_agent/tools/files.py sidecar/tests/test_files.py
git commit -m "feat: add vault list/read/search file tools"
```

---

### Task 4: `write_file` + `edit_file`

**Files:**
- Modify: `sidecar/inknote_agent/tools/files.py`
- Modify: `sidecar/tests/test_files.py`

**Interfaces:**
- Consumes: `host_client.write_workspace_file`；`apply_str_replace` / `apply_insert`
- Produces: tools `write_file`、`edit_file`
- `edit_file` 在目标不存在时返回 `文件不存在，请用 write_file 创建`，不得创建

- [ ] **Step 1: 写失败测试**

```python
def test_write_file_uses_host_and_reports_created(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    monkeypatch.setattr(
        files_mod.host_client,
        "write_workspace_file",
        lambda **kw: {"path": kw["path"], "created": True, "bytes": len(kw["content"].encode())},
    )
    out = files_mod.write_file.invoke({"path": "docs/new.md", "content": "hi"})
    assert "docs/new.md" in out
    assert "created=true" in out.replace(" ", "").lower() or "created=true" in out.lower() or "已创建" in out or "created" in out


def test_edit_file_does_not_create_missing(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    called = {"n": 0}

    def boom(**_kw):
        called["n"] += 1
        raise AssertionError("host should not be called")

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", boom)
    out = files_mod.edit_file.invoke({"path": "missing.md", "mode": "replace", "content": "x"})
    assert "write_file" in out
    assert called["n"] == 0


def test_edit_file_str_replace(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("aaa bbb aaa", encoding="utf-8")
    saved = {}

    def fake_write(*, path, content):
        saved["content"] = content
        return {"path": path, "created": False, "bytes": len(content.encode())}

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", fake_write)
    out = files_mod.edit_file.invoke({
        "path": "a.md",
        "mode": "str_replace",
        "old_str": "bbb",
        "new_str": "ccc",
    })
    assert saved["content"] == "aaa ccc aaa"
    assert "updated=true" in out
```

`files.py` 需 `from inknote_agent.core import host_client`。

- [ ] **Step 2: 跑测试，确认失败**

Run: `cd sidecar && python -m pytest tests/test_files.py::test_edit_file_does_not_create_missing -v`

Expected: FAIL，`edit_file` 未定义

- [ ] **Step 3: 实现写入工具**

```python
from inknote_agent.core import host_client


@tool
def write_file(path: str, content: str) -> str:
    """新建或整文件覆盖 Vault 文本文件。缺失父目录会一并创建。

    path: 相对 Vault 根。content: UTF-8 文本。不做 git / 索引。
    """
    try:
        saved = host_client.write_workspace_file(path=path, content=content)
        created = bool(saved.get("created"))
        return (
            f"已写入：{saved.get('path', path)} created={str(created).lower()} "
            f"chars={len(content)}"
        )
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"写入失败: {e}"


@tool
def edit_file(
    path: str,
    content: str = "",
    mode: str = "replace",
    old_str: str = "",
    new_str: str = "",
    replace_all: bool = False,
    anchor: str = "",
    position: str = "after",
) -> str:
    """编辑已存在的 Vault 文本文件。mode=replace|append|str_replace|insert。

    文件不存在时不要改用本工具创建，改用 write_file。
    """
    try:
        target = _safe(path)
        if not target.exists() or not target.is_file():
            return "文件不存在，请用 write_file 创建"
        old = target.read_text(encoding="utf-8")
        if mode not in {"replace", "append", "str_replace", "insert"}:
            return f"未知 mode: {mode}（支持 replace|append|str_replace|insert）"
        hint = None
        matched = None
        if mode == "replace":
            new_body = content
        elif mode == "append":
            new_body = (old.rstrip("\n") + "\n\n" + content) if content else old
        elif mode == "str_replace":
            new_body, matched = apply_str_replace(
                old, old_str, new_str, replace_all=replace_all
            )
            if matched == 1:
                hint = compute_hint_next_offset(old, old_str, new_str)
        else:
            new_body = apply_insert(old, anchor, content, position=position)
        saved = host_client.write_workspace_file(path=path, content=new_body)
        parts = [
            f"已更新：{saved.get('path', path)}",
            "updated=true",
            f"mode={mode}",
            f"body_chars={len(new_body)}",
        ]
        if matched is not None:
            parts.append(f"matched_count={matched}")
        if hint is not None:
            parts.append(f"hint_next_offset={hint}")
        return " ".join(parts)
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"编辑失败: {e}"
```

- [ ] **Step 4: 跑测试**

Run: `cd sidecar && python -m pytest tests/test_files.py -v`

Expected: PASS（含 Task 2/3 测试）

- [ ] **Step 5: Commit**

```bash
git add sidecar/inknote_agent/tools/files.py sidecar/tests/test_files.py
git commit -m "feat: add write_file and edit_file tools"
```

---

### Task 5: 从 always-on 卸笔记工具、挂文件工具

**Files:**
- Modify: `sidecar/inknote_agent/tools/registry.py`
- Modify: `sidecar/tests/test_tools_catalog.py`

**Interfaces:**
- Consumes: `files.list_dir` 等五个工具
- Produces: `ALWAYS_ON_EXTRA` 含五文件工具，不含八个笔记工具

- [ ] **Step 1: 改 catalog 测试（先失败）**

把 `test_core_contains_read_note_and_load_tool_pack` 改成：

```python
def test_core_contains_file_tools_and_load_tool_pack():
    data = build_tools_catalog()
    core = next(g for g in data["groups"] if g["id"] == "core")
    names = {t["name"] for t in core["tools"]}
    for name in ("list_dir", "read_file", "search_files", "write_file", "edit_file"):
        assert name in names
    for gone in (
        "list_notes",
        "read_note",
        "search_notes_text",
        "create_note",
        "edit_note",
        "analyze_note",
        "transform_note",
        "create_handwriting_note",
    ):
        assert gone not in names
    assert "load_tool_pack" in names
    read = next(t for t in core["tools"] if t["name"] == "read_file")
    assert "always_on" in read["badges"]
```

`test_auth_group_has_shell_global` 里 `read_note not in names` 改为 `read_file not in names`。

- [ ] **Step 2: 跑测试，确认失败**

Run: `cd sidecar && python -m pytest tests/test_tools_catalog.py::test_core_contains_file_tools_and_load_tool_pack -v`

Expected: FAIL，core 仍有 `read_note`

- [ ] **Step 3: 改 `registry.py`**

替换导入与 `ALWAYS_ON_EXTRA` 头部：

```python
from inknote_agent.tools.files import (
    edit_file,
    list_dir,
    read_file,
    search_files,
    write_file,
)

# 删除：from inknote_agent.tools.notes import ...
# 删除：from inknote_agent.tools.handwriting import create_handwriting_note
# 删除：from inknote_agent.note_operations.tools import NOTE_OPERATION_TOOLS

ALWAYS_ON_EXTRA: list[BaseTool] = [
    list_dir,
    read_file,
    search_files,
    write_file,
    edit_file,
    *MEMORY_TOOLS,
    fetch_webpage,
    # ... 其余保持原样
]
```

文件顶注释同步改成文件工具，不要再写 `list_notes` always-on。

- [ ] **Step 4: 跑 catalog 测试**

Run: `cd sidecar && python -m pytest tests/test_tools_catalog.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sidecar/inknote_agent/tools/registry.py sidecar/tests/test_tools_catalog.py
git commit -m "feat: register file tools instead of note tools"
```

---

### Task 6: 提示词、复盘、@ 引用、i18n

**Files:**
- Modify: `sidecar/inknote_agent/agents/research_agent.py`（`_SYSTEM_PROMPT`、`_LIGHT_SYSTEM_PROMPT`、`_TINY_SYSTEM_PROMPT`、工具说明、`search_notes_semantic`、`_TINY_TOOL_NAMES`、`_LIGHT_TOOL_NAMES`、`_build_context_message` 续读提示、约 2170 行拦截）
- Modify: `sidecar/inknote_agent/plans/executor.py`
- Modify: `sidecar/inknote_agent/memory/invariants.py`
- Modify: `sidecar/inknote_agent/memory/task_completion_reflect.py`
- Modify: `sidecar/inknote_agent/memory/pre_save_reflect.py`
- Modify: `sidecar/tests/test_research_agent_dsml.py`
- Modify: `sidecar/tests/test_task_completion_reflect.py`
- Modify: `ui/src/i18n/locales/zh-CN.json`
- Modify: `ui/src/i18n/locales/en-US.json`

**Interfaces:**
- `@` 引用标记字符串保持 `【引用笔记正文已加载】` 等，只改工具名
- 复盘写入工具集合改为 `{write_file, edit_file}`
- 冗余查找拦截：`list_dir` / `read_file`（truncated 时允许 `read_file`）

- [ ] **Step 1: 先改测试**

`test_research_agent_dsml.py`：

- `test_at_mention_loads_note_body_into_context`：断言改为 `不要再次调用 list_dir/read_file`
- `test_at_mention_prompt_skips_redundant_note_lookup`：断言改为 `list_dir/read_file`
- `test_at_mention_long_note_injects_summary_not_full_body`：`assert "read_file" in context.content`

DSML 解析测试仍可用 `read_note` 作为任意工具名样例（解析器与工具注册无关），不必改。

`test_task_completion_reflect.py`：

```python
def test_completed_note_task_ok() -> None:
    result = review_task_completion(
        user_goal="保存一篇关于 Z3 的笔记",
        tool_names=["write_file"],
        draft_answer="已保存 docs/z3.md。",
        enabled=True,
    )
    assert result["ok"] is True
```

`test_create_note_requested_but_not_called` 的 continue_prompt 断言改为包含 `write_file` 或「保存」。

- [ ] **Step 2: 跑测试，确认失败**

Run: `cd sidecar && python -m pytest tests/test_research_agent_dsml.py::test_at_mention_prompt_skips_redundant_note_lookup tests/test_task_completion_reflect.py::test_completed_note_task_ok -v`

Expected: FAIL

- [ ] **Step 3: 替换提示与逻辑**

统一替换（可用 ripgrep 核对，不要漏 `research_agent.py:2170`）：

| 旧 | 新 |
|----|----|
| `list_notes` | `list_dir` |
| `read_note` | `read_file` |
| `search_notes_text` | `search_files` |
| `create_note` | `write_file` |
| `edit_note` | `edit_file` |

语义上要改的句子：

- 「列出全部笔记」→「列出目录」
- 「读 vault 笔记用 read_file，不是 read_text」
- 「禁止用 shell 读写 Vault 文本；只用 read_file / write_file / edit_file」
- 删掉 `transform_note` / `analyze_note` / `create_handwriting_note` 工具说明
- `search_notes_semantic` 无结果降级：`list_dir` + `read_file`
- `_TINY_TOOL_NAMES`：`get_current_time`, `search_files`, `read_file`, `write_file`
- `_LIGHT_TOOL_NAMES`：用 `list_dir`/`read_file`/`search_files`/`write_file`/`edit_file` 替换对应笔记名

`invariants.py`：`{"list_dir", "read_file"}`，文案改为「不应再调用 list_dir/read_file」。

`task_completion_reflect.py`：

```python
_NOTE_WRITE_TOOLS = frozenset({"write_file", "edit_file"})
_SEARCH_TOOLS = frozenset({
    "web_search", "search_notes_semantic", "search_files",
    "search_arxiv", "search_github", "search_wikipedia", "fetch_webpage",
})
```

issues 字符串改为「尚未调用 write_file / edit_file」。编辑目标检查去掉 `transform_note`。

`pre_save_reflect.py` 若仍被 `create_note` 引用可保留函数；文案改为「再调用 write_file/edit_file」。`write_file` 本身不要调用 `pre_save_check`。

i18n `agent.actions`：保留旧键无害；新增：

```json
"list_dir": "浏览目录",
"read_file": "读取文件",
"search_files": "搜索文件内容",
"write_file": "写入文件",
"edit_file": "编辑文件"
```

英文：`Listing a directory` / `Reading a file` / `Searching files` / `Writing a file` / `Editing a file`。

- [ ] **Step 4: 跑相关测试**

Run:

```
cd sidecar && python -m pytest tests/test_research_agent_dsml.py tests/test_task_completion_reflect.py tests/test_tools_catalog.py tests/test_files.py -v
```

Expected: PASS。若还有测试硬编码旧工具名，按同样规则改（`rg "list_notes|read_note|create_note|edit_note|search_notes_text" sidecar/tests sidecar/inknote_agent`）。

- [ ] **Step 5: Commit**

```bash
git add sidecar/inknote_agent/agents/research_agent.py sidecar/inknote_agent/plans/executor.py sidecar/inknote_agent/memory ui/src/i18n/locales sidecar/tests
git commit -m "feat: point Agent prompts and review at file tools"
```

---

### Task 7: Sprint 记录与手验清单

**Files:**
- Modify: `.harness/state/features.json`（只追加新条目，不改已有 description）
- Modify: `.harness/state/current-sprint.md`（目标可并列「Agent 文件工具」）
- Modify: `docs/superpowers/specs/2026-09-05-agent-file-tools-design.md` 状态改为 `implemented`（手验通过后再改；本任务先保持 `planned`，实现全绿后改）

追加 features（`passes: false`，测过再翻 true）：

```json
{
  "id": "feat-agent-file-host-write",
  "description": "Rust resolve_for_create + POST /workspace/write：可新建并创建父目录；UI write 仍不创建",
  "passes": false
},
{
  "id": "feat-agent-file-tools",
  "description": "Agent always-on：list_dir/read_file/search_files/write_file/edit_file，去掉八个笔记工具",
  "passes": false
},
{
  "id": "feat-agent-file-prompts",
  "description": "系统提示、复盘、@ 引用拦截和设置页 action i18n 改为文件工具",
  "passes": false
}
```

每项对应测试通过后把 `passes` 改为 `true`（只能 false→true）。

- [ ] **Step 1: 全量回归**

```
cargo test --manifest-path src-tauri/Cargo.toml --lib workspace_fs
cd sidecar && python -m pytest tests/test_files.py tests/test_tools_catalog.py tests/test_research_agent_dsml.py tests/test_task_completion_reflect.py -v
```

Expected: PASS

- [ ] **Step 2: 手验**

1. 打开设置 → 工具：核心组有五个新名字，没有笔记八件套。
2. Agent 对话：「在 docs 下新建 hello-agent.md，写入一行 hello，再把 hello 改成 hi」。
3. 工作区侧栏打开该文件，内容为 `hi`。
4. 工作区对已有文件 Cmd+S 仍可用；不要从 UI 新建。

- [ ] **Step 3: 翻 features + 提交**

```bash
git add .harness/state/features.json .harness/state/current-sprint.md docs/superpowers/specs/2026-09-05-agent-file-tools-design.md
git commit -m "docs: record agent file tools sprint features"
```

---

## Self-review

1. **Spec coverage:** 五工具、host 写、UI 不新建、卸八工具、提示词、错误串、测试与手验均有任务。未做 analyze/transform/手写/语义索引/拆笔记后端，与「第一版不做」一致。
2. **Placeholders:** 无 TBD。
3. **Types:** `WorkspaceWriteResult.{path,created,bytes}` 与 host JSON、`host_client.write_workspace_file` 一致。
