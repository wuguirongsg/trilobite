# Workspace File Explorer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the workspace notes tree and BlockNote view with a Vault file tree plus Monaco text editing, image preview, and external-open for binaries.

**Architecture:** New Rust `workspace_fs` commands resolve paths against the active Vault root (`notes_dir`) and never reuse note CRUD. The UI gets a `fileStore` plus `FileTree` / `FileWorkspace`. `App.tsx` mounts `FileWorkspace` instead of `Editor`. Note IPC, `noteStore`, Gallery, and Agent stay.

**Tech Stack:** Tauri 2, Rust, React 18, Zustand, Monaco (`monaco-editor` + `@monaco-editor/react`), Vitest, existing `open_vault_resource` + `convertFileSrc`.

**Spec:** `docs/superpowers/specs/2026-09-05-workspace-file-explorer-design.md`

## Global Constraints

- Text files are editable and saved with `Cmd/Ctrl+S` (option B).
- Editor is Monaco via `@monaco-editor/react`; Markdown is source mode, not WYSIWYG.
- Root is the current Vault `notes_dir`.
- Tree is lazy-loaded one directory at a time.
- First version is single-file; no tabs, create, delete, rename, or drag.
- Workspace UI must not call `openNote` / `showWorkspaceHome`.
- Do not uninstall BlockNote or delete `Editor.tsx` / `noteStore` / note IPC.
- Relative paths use `/`. Rust rejects `..`, absolute paths, and vault escape.
- `read_workspace_file` rejects files > 2MB or non-UTF-8.
- `write_workspace_file` overwrites existing regular files only.
- Rust error strings are exactly: `invalid path`, `path escapes vault`, `not found`, `is a directory`, `too large`, `not utf-8`, `not a file`.
- Same-directory sort: directories first, then case-insensitive name.
- Do not edit `/Users/wuguirong/sourceCode/inknode`.

## File map

Create:

- `src-tauri/src/commands/workspace_fs.rs`
- `ui/src/lib/fileKind.ts`
- `ui/src/lib/fileKind.test.ts`
- `ui/src/lib/monacoEnv.ts`
- `ui/src/stores/fileStore.ts`
- `ui/src/stores/fileStore.test.ts`
- `ui/src/components/workspace/FileTree.tsx`
- `ui/src/components/workspace/FileWorkspace.tsx`
- `ui/src/components/workspace/FileEditor.tsx`
- `ui/src/components/workspace/ImagePreview.tsx`
- `ui/src/components/workspace/ExternalFileCard.tsx`
- `ui/src/components/workspace/UnsavedChangesDialog.tsx`

Modify:

- `src-tauri/src/commands/mod.rs`
- `src-tauri/src/lib.rs`
- `ui/package.json`
- `ui/src/types.ts`
- `ui/src/lib/tauri.ts`
- `ui/src/components/Sidebar.tsx`
- `ui/src/App.tsx`
- `ui/src/components/TopBar.tsx`
- `ui/src/components/AppTitleBar.tsx`
- `ui/src/stores/uiStore.ts`
- `ui/src/components/sidebar/VaultSwitcher.tsx`
- `ui/src/i18n/locales/zh-CN.json`
- `ui/src/i18n/locales/en-US.json`

Do not delete: `ui/src/components/Editor.tsx`, `WorkspaceHome.tsx`, `noteStore.ts`, BlockNote packages.

---

### Task 1: Rust workspace path + list/read/write

**Files:**
- Create: `src-tauri/src/commands/workspace_fs.rs`
- Modify: `src-tauri/src/commands/mod.rs`
- Modify: `src-tauri/src/lib.rs` (handler list only; can wait until Task 2 if you prefer compiling tests first — register in this task so `cargo test` still builds the lib)

**Interfaces:**
- Consumes: `state.vault.lock().unwrap().fs.notes_dir`
- Produces:
  - `pub const MAX_TEXT_BYTES: u64 = 2 * 1024 * 1024;`
  - `pub struct WorkspaceEntry { name: String, relative_path: String, kind: String, size: u64, modified: Option<i64> }` (`relativePath` / `relative_path` via serde rename_all camelCase)
  - `pub fn resolve_in_vault(vault_root: &Path, relative: &str) -> Result<PathBuf, String>`
  - `pub fn list_dir(vault_root: &Path, relative: Option<&str>) -> Result<Vec<WorkspaceEntry>, String>`
  - `pub fn read_text(vault_root: &Path, relative: &str) -> Result<String, String>`
  - `pub fn write_text(vault_root: &Path, relative: &str, content: &str) -> Result<(), String>`
  - Tauri commands: `list_workspace_dir`, `read_workspace_file`, `write_workspace_file`, `resolve_workspace_path`

- [ ] **Step 1: Write the failing unit tests at the bottom of `workspace_fs.rs`**

Create the file with types + `todo!()` implementations plus this `#[cfg(test)]` module (tests will fail until the functions exist):

```rust
use serde::Serialize;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::SystemTime;
use tauri::Manager;
use tauri::State;

use crate::state::AppState;

pub const MAX_TEXT_BYTES: u64 = 2 * 1024 * 1024;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WorkspaceEntry {
    pub name: String,
    pub relative_path: String,
    pub kind: String,
    pub size: u64,
    pub modified: Option<i64>,
}

pub fn resolve_in_vault(vault_root: &Path, relative: &str) -> Result<PathBuf, String> {
    todo!()
}

pub fn list_dir(vault_root: &Path, relative: Option<&str>) -> Result<Vec<WorkspaceEntry>, String> {
    todo!()
}

pub fn read_text(vault_root: &Path, relative: &str) -> Result<String, String> {
    todo!()
}

pub fn write_text(vault_root: &Path, relative: &str, content: &str) -> Result<(), String> {
    todo!()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::io::Write;

    fn temp_vault(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("trilobite-wsfs-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn resolve_rejects_parent_and_absolute() {
        let vault = temp_vault("resolve");
        assert_eq!(resolve_in_vault(&vault, "..").unwrap_err(), "invalid path");
        assert_eq!(resolve_in_vault(&vault, "a/../b").unwrap_err(), "invalid path");
        assert_eq!(resolve_in_vault(&vault, "/etc/passwd").unwrap_err(), "invalid path");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn resolve_accepts_nested_relative() {
        let vault = temp_vault("ok");
        fs::create_dir_all(vault.join("docs")).unwrap();
        fs::write(vault.join("docs/hi.md"), "hi").unwrap();
        let resolved = resolve_in_vault(&vault, "docs/hi.md").unwrap();
        assert_eq!(resolved, vault.join("docs/hi.md"));
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn list_sorts_dirs_first_case_insensitive() {
        let vault = temp_vault("list");
        fs::create_dir_all(vault.join("Zebra")).unwrap();
        fs::write(vault.join("alpha.md"), "a").unwrap();
        fs::write(vault.join("Beta.md"), "b").unwrap();
        let entries = list_dir(&vault, None).unwrap();
        let names: Vec<_> = entries.iter().map(|e| e.name.as_str()).collect();
        assert_eq!(names, vec!["Zebra", "alpha.md", "Beta.md"]);
        assert_eq!(entries[0].kind, "dir");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn read_rejects_too_large_and_non_utf8() {
        let vault = temp_vault("read");
        fs::write(vault.join("ok.md"), "hello").unwrap();
        assert_eq!(read_text(&vault, "ok.md").unwrap(), "hello");

        let mut big = fs::File::create(vault.join("big.md")).unwrap();
        big.write_all(&vec![b'x'; (MAX_TEXT_BYTES as usize) + 1]).unwrap();
        assert_eq!(read_text(&vault, "big.md").unwrap_err(), "too large");

        fs::write(vault.join("bin.md"), [0xff, 0xfe, 0xfd]).unwrap();
        assert_eq!(read_text(&vault, "bin.md").unwrap_err(), "not utf-8");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_does_not_create_or_overwrite_dir() {
        let vault = temp_vault("write");
        fs::create_dir_all(vault.join("folder")).unwrap();
        assert_eq!(write_text(&vault, "missing.md", "x").unwrap_err(), "not found");
        assert_eq!(write_text(&vault, "folder", "x").unwrap_err(), "is a directory");
        fs::write(vault.join("exist.md"), "old").unwrap();
        write_text(&vault, "exist.md", "new").unwrap();
        assert_eq!(fs::read_to_string(vault.join("exist.md")).unwrap(), "new");
        fs::remove_dir_all(&vault).ok();
    }
}
```

- [ ] **Step 2: Run tests and confirm they fail**

Run: `cargo test -p inknote-tauri commands::workspace_fs::tests -- --nocapture`

Expected: compile error (`mod workspace_fs` missing) or `todo!()` / not-found function panic.

- [ ] **Step 3: Implement the module**

Add to `src-tauri/src/commands/mod.rs`:

```rust
pub mod workspace_fs;
```

Replace the `todo!()` functions with:

```rust
fn is_root_ref(relative: Option<&str>) -> bool {
    matches!(relative.map(str::trim), None | Some("") | Some("."))
}

pub fn resolve_in_vault(vault_root: &Path, relative: &str) -> Result<PathBuf, String> {
    let trimmed = relative.trim();
    if trimmed.is_empty() || trimmed == "." {
        return Ok(vault_root.to_path_buf());
    }
    if Path::new(trimmed).is_absolute() {
        return Err("invalid path".into());
    }
    let mut joined = PathBuf::new();
    for raw in trimmed.replace('\\', "/").split('/') {
        if raw.is_empty() || raw == "." {
            continue;
        }
        if raw == ".." {
            return Err("invalid path".into());
        }
        if raw.contains(':') {
            return Err("invalid path".into());
        }
        joined.push(raw);
    }
    if joined.as_os_str().is_empty() {
        return Ok(vault_root.to_path_buf());
    }
    let candidate = vault_root.join(&joined);
    let root_canon = vault_root
        .canonicalize()
        .map_err(|_| "not found".to_string())?;
    if !candidate.exists() {
        return Err("not found".into());
    }
    let canon = candidate.canonicalize().map_err(|_| "not found".to_string())?;
    if !canon.starts_with(&root_canon) {
        return Err("path escapes vault".into());
    }
    Ok(candidate)
}

fn to_unix_rel(path: &Path) -> String {
    path.iter()
        .map(|c| c.to_string_lossy().into_owned())
        .collect::<Vec<_>>()
        .join("/")
}

fn modified_millis(meta: &fs::Metadata) -> Option<i64> {
    meta.modified().ok().and_then(|t| {
        t.duration_since(SystemTime::UNIX_EPOCH)
            .ok()
            .map(|d| d.as_millis() as i64)
    })
}

pub fn list_dir(vault_root: &Path, relative: Option<&str>) -> Result<Vec<WorkspaceEntry>, String> {
    let dir = if is_root_ref(relative) {
        resolve_in_vault(vault_root, ".")?
    } else {
        resolve_in_vault(vault_root, relative.unwrap_or(""))?
    };
    if !dir.is_dir() {
        return Err("not found".into());
    }
    let prefix = if is_root_ref(relative) {
        PathBuf::new()
    } else {
        PathBuf::from(relative.unwrap().replace('\\', "/").trim_matches('/'))
    };
    let mut entries = Vec::new();
    for item in fs::read_dir(&dir).map_err(|e| e.to_string())? {
        let item = item.map_err(|e| e.to_string())?;
        let name = item.file_name().to_string_lossy().into_owned();
        let meta = item.metadata().map_err(|e| e.to_string())?;
        let kind = if meta.is_dir() { "dir" } else { "file" };
        let rel = if prefix.as_os_str().is_empty() {
            name.clone()
        } else {
            format!("{}/{}", to_unix_rel(&prefix), name)
        };
        entries.push(WorkspaceEntry {
            name,
            relative_path: rel,
            kind: kind.into(),
            size: if meta.is_file() { meta.len() } else { 0 },
            modified: modified_millis(&meta),
        });
    }
    entries.sort_by(|a, b| {
        let dir_cmp = (a.kind != "dir").cmp(&(b.kind != "dir"));
        if dir_cmp != std::cmp::Ordering::Equal {
            return dir_cmp;
        }
        a.name.to_lowercase().cmp(&b.name.to_lowercase())
    });
    Ok(entries)
}

pub fn read_text(vault_root: &Path, relative: &str) -> Result<String, String> {
    let path = resolve_in_vault(vault_root, relative)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    if !path.is_file() {
        return Err("not a file".into());
    }
    let meta = fs::metadata(&path).map_err(|_| "not found".to_string())?;
    if meta.len() > MAX_TEXT_BYTES {
        return Err("too large".into());
    }
    let bytes = fs::read(&path).map_err(|e| e.to_string())?;
    String::from_utf8(bytes).map_err(|_| "not utf-8".to_string())
}

pub fn write_text(vault_root: &Path, relative: &str, content: &str) -> Result<(), String> {
    let path = resolve_in_vault(vault_root, relative)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    if !path.is_file() {
        return Err("not a file".into());
    }
    fs::write(&path, content).map_err(|e| e.to_string())
}
```

Add commands (same file):

```rust
#[tauri::command]
pub fn list_workspace_dir(
    path: Option<String>,
    state: State<'_, AppState>,
) -> Result<Vec<WorkspaceEntry>, String> {
    let vault = state.vault.lock().unwrap();
    list_dir(&vault.fs.notes_dir, path.as_deref())
}

#[tauri::command]
pub fn read_workspace_file(path: String, state: State<'_, AppState>) -> Result<String, String> {
    let vault = state.vault.lock().unwrap();
    read_text(&vault.fs.notes_dir, &path)
}

#[tauri::command]
pub fn write_workspace_file(
    path: String,
    content: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    write_text(&vault.fs.notes_dir, &path, &content)
}

#[tauri::command]
pub fn resolve_workspace_path(
    path: String,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<String, String> {
    let vault = state.vault.lock().unwrap();
    let absolute = resolve_in_vault(&vault.fs.notes_dir, &path)?;
    if !absolute.is_file() {
        return Err(if absolute.is_dir() {
            "is a directory".into()
        } else {
            "not a file".into()
        });
    }
    app.asset_protocol_scope()
        .allow_file(&absolute)
        .map_err(|e| e.to_string())?;
    Ok(absolute.to_string_lossy().into_owned())
}
```

In `src-tauri/src/lib.rs` `generate_handler!`, add next to other commands:

```rust
commands::workspace_fs::list_workspace_dir,
commands::workspace_fs::read_workspace_file,
commands::workspace_fs::write_workspace_file,
commands::workspace_fs::resolve_workspace_path,
```

Remove unused `Component` import if the compiler warns; keep `use std::path::{Path, PathBuf};`.

- [ ] **Step 4: Run tests and confirm they pass**

Run: `cargo test -p inknote-tauri commands::workspace_fs::tests`

Expected: 4 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add src-tauri/src/commands/workspace_fs.rs src-tauri/src/commands/mod.rs src-tauri/src/lib.rs
git commit -m "$(cat <<'EOF'
feat: add vault-scoped workspace file commands

EOF
)"
```

---

### Task 2: Classify file kinds

**Files:**
- Create: `ui/src/lib/fileKind.ts`
- Test: `ui/src/lib/fileKind.test.ts`

**Interfaces:**
- Consumes: none
- Produces:
  - `export type WorkspaceFileKind = "text" | "image" | "external"`
  - `export function extname(relativePath: string): string`
  - `export function classifyWorkspaceFile(relativePath: string): WorkspaceFileKind`
  - `export function monacoLanguage(relativePath: string): string`
  - `export function workspaceErrorKind(message: string): "too_large" | "not_utf8" | "other"`

- [ ] **Step 1: Write the failing test**

```ts
import { describe, expect, it } from "vitest";
import {
  classifyWorkspaceFile,
  monacoLanguage,
  workspaceErrorKind,
} from "./fileKind";

describe("classifyWorkspaceFile", () => {
  it("maps extensions to text, image, or external", () => {
    expect(classifyWorkspaceFile("n.md")).toBe("text");
    expect(classifyWorkspaceFile("src/App.tsx")).toBe("text");
    expect(classifyWorkspaceFile(".gitignore")).toBe("text");
    expect(classifyWorkspaceFile("pic.PNG")).toBe("image");
    expect(classifyWorkspaceFile("deck.pptx")).toBe("external");
    expect(classifyWorkspaceFile("report.pdf")).toBe("external");
  });
});

describe("monacoLanguage", () => {
  it("maps known extensions and falls back to plaintext", () => {
    expect(monacoLanguage("a.ts")).toBe("typescript");
    expect(monacoLanguage("a.md")).toBe("markdown");
    expect(monacoLanguage("a.unknownext")).toBe("plaintext");
  });
});

describe("workspaceErrorKind", () => {
  it("recognizes rust error strings", () => {
    expect(workspaceErrorKind("too large")).toBe("too_large");
    expect(workspaceErrorKind("not utf-8")).toBe("not_utf8");
    expect(workspaceErrorKind("not found")).toBe("other");
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ui && npm test -- src/lib/fileKind.test.ts`

Expected: FAIL, cannot find module `./fileKind`.

- [ ] **Step 3: Implement `fileKind.ts`**

Use the exact text-extension set from the spec. Implementation:

```ts
export type WorkspaceFileKind = "text" | "image" | "external";

const TEXT_EXT = new Set([
  "md", "markdown", "txt", "json", "jsonc", "yaml", "yml", "toml", "xml",
  "html", "css", "scss", "ts", "tsx", "js", "jsx", "mjs", "cjs", "py", "rs",
  "go", "java", "kt", "swift", "c", "h", "cpp", "hpp", "cs", "rb", "php",
  "sh", "bash", "zsh", "fish", "sql", "graphql", "vue", "svelte", "astro",
  "ini", "cfg", "conf", "env", "gitignore", "dockerignore", "editorconfig",
  "lock", "csv", "log", "r", "lua", "zig", "dart",
]);

const IMAGE_EXT = new Set(["png", "jpg", "jpeg", "webp", "gif", "svg"]);

const LANG: Record<string, string> = {
  md: "markdown", markdown: "markdown", txt: "plaintext",
  json: "json", jsonc: "json", yaml: "yaml", yml: "yaml",
  xml: "xml", html: "html", css: "css", scss: "scss",
  ts: "typescript", tsx: "typescript", js: "javascript", jsx: "javascript",
  mjs: "javascript", cjs: "javascript", py: "python", rs: "rust",
  go: "go", java: "java", kt: "kotlin", swift: "swift",
  c: "c", h: "c", cpp: "cpp", hpp: "cpp", cs: "csharp",
  rb: "ruby", php: "php", sh: "shell", bash: "shell", zsh: "shell",
  fish: "shell", sql: "sql", graphql: "graphql",
};

export function extname(relativePath: string): string {
  const base = relativePath.split("/").pop() ?? relativePath;
  if (base.startsWith(".") && !base.slice(1).includes(".")) {
    return base.slice(1).toLowerCase();
  }
  const dot = base.lastIndexOf(".");
  if (dot <= 0) return "";
  return base.slice(dot + 1).toLowerCase();
}

export function classifyWorkspaceFile(relativePath: string): WorkspaceFileKind {
  const ext = extname(relativePath);
  if (IMAGE_EXT.has(ext)) return "image";
  if (TEXT_EXT.has(ext)) return "text";
  return "external";
}

export function monacoLanguage(relativePath: string): string {
  return LANG[extname(relativePath)] ?? "plaintext";
}

export function workspaceErrorKind(message: string): "too_large" | "not_utf8" | "other" {
  if (message === "too large") return "too_large";
  if (message === "not utf-8") return "not_utf8";
  return "other";
}
```

- [ ] **Step 4: Run tests**

Run: `cd ui && npm test -- src/lib/fileKind.test.ts`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add ui/src/lib/fileKind.ts ui/src/lib/fileKind.test.ts
git commit -m "$(cat <<'EOF'
feat: classify workspace files for Monaco vs external open

EOF
)"
```

---

### Task 3: fileStore + Tauri API wrappers

**Files:**
- Modify: `ui/src/types.ts` (add `WorkspaceEntry`)
- Modify: `ui/src/lib/tauri.ts` (add 4 api methods)
- Create: `ui/src/stores/fileStore.ts`
- Test: `ui/src/stores/fileStore.test.ts`

**Interfaces:**
- Consumes: `classifyWorkspaceFile`, `workspaceErrorKind`, Task 1 commands
- Produces `useFileStore` with:
  - `childrenByDir: Record<string, WorkspaceEntry[]>`
  - `treeError: string | null`
  - `treeLoading: boolean`
  - `current: OpenedWorkspaceFile | null`
  - `draft: string`
  - `dirty: boolean`
  - `saveStatus: "saved" | "saving" | "unsaved"`
  - `saveError: boolean`
  - `openError: string | null`
  - `pendingLeave: null | { resolve: (choice: "save" | "discard" | "cancel") => void }`
  - `loadDir(path?: string): Promise<void>`
  - `refreshExpanded(expanded: string[]): Promise<void>`
  - `openFile(relativePath: string, size?: number): Promise<boolean>`
  - `setDraft(text: string): void`
  - `save(): Promise<void>`
  - `confirmLeave(): Promise<boolean>`
  - `resolveLeave(choice: "save" | "discard" | "cancel"): Promise<void>`
  - `resetVault(): void`

`OpenedWorkspaceFile`:

```ts
export interface OpenedWorkspaceFile {
  relativePath: string;
  name: string;
  kind: WorkspaceFileKind;
  size?: number;
  content?: string;
  absolutePath?: string;
  fallbackReason?: "too_large" | "not_utf8";
}
```

- [ ] **Step 1: Add types and api methods**

In `ui/src/types.ts` next to `VaultResource`:

```ts
export interface WorkspaceEntry {
  name: string;
  relativePath: string;
  kind: "file" | "dir";
  size: number;
  modified: number | null;
}
```

In `ui/src/lib/tauri.ts` import `WorkspaceEntry` and add:

```ts
  listWorkspaceDir: (path?: string) =>
    invoke<WorkspaceEntry[]>("list_workspace_dir", { path: path ?? null }),
  readWorkspaceFile: (path: string) =>
    invoke<string>("read_workspace_file", { path }),
  writeWorkspaceFile: (path: string, content: string) =>
    invoke<void>("write_workspace_file", { path, content }),
  resolveWorkspacePath: (path: string) =>
    invoke<string>("resolve_workspace_path", { path }),
```

- [ ] **Step 2: Write failing store tests**

```ts
import { beforeEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => ({
  listWorkspaceDir: vi.fn(),
  readWorkspaceFile: vi.fn(),
  writeWorkspaceFile: vi.fn(),
  resolveWorkspacePath: vi.fn(),
}));

vi.mock("../lib/tauri", () => ({ api: apiMock }));

import { useFileStore } from "./fileStore";

beforeEach(() => {
  vi.clearAllMocks();
  useFileStore.setState({
    childrenByDir: {},
    treeError: null,
    treeLoading: false,
    current: null,
    draft: "",
    dirty: false,
    saveStatus: "saved",
    saveError: false,
    openError: null,
    pendingLeave: null,
  });
});

describe("fileStore dirty/save", () => {
  it("clears dirty after a successful save and keeps dirty after failure", async () => {
    apiMock.readWorkspaceFile.mockResolvedValue("hello");
    await useFileStore.getState().openFile("n.md");
    useFileStore.getState().setDraft("hello world");
    expect(useFileStore.getState().dirty).toBe(true);

    apiMock.writeWorkspaceFile.mockResolvedValue(undefined);
    await useFileStore.getState().save();
    expect(useFileStore.getState().dirty).toBe(false);
    expect(useFileStore.getState().saveStatus).toBe("saved");
    expect(useFileStore.getState().saveError).toBe(false);

    useFileStore.getState().setDraft("again");
    apiMock.writeWorkspaceFile.mockRejectedValue(new Error("disk full"));
    await expect(useFileStore.getState().save()).rejects.toThrow();
    expect(useFileStore.getState().dirty).toBe(true);
    expect(useFileStore.getState().saveError).toBe(true);
    expect(useFileStore.getState().draft).toBe("again");
  });

  it("falls back to external when text read is too large", async () => {
    apiMock.readWorkspaceFile.mockRejectedValue(new Error("too large"));
    apiMock.resolveWorkspacePath.mockResolvedValue("/vault/n.md");
    await useFileStore.getState().openFile("n.md", 9_000_000);
    const current = useFileStore.getState().current;
    expect(current?.kind).toBe("external");
    expect(current?.fallbackReason).toBe("too_large");
    expect(useFileStore.getState().openError).toBeNull();
  });
});
```

- [ ] **Step 3: Run tests — expect fail**

Run: `cd ui && npm test -- src/stores/fileStore.test.ts`

Expected: FAIL, cannot find `./fileStore`.

- [ ] **Step 4: Implement `fileStore.ts`**

```ts
import { create } from "zustand";
import { api } from "../lib/tauri";
import {
  classifyWorkspaceFile,
  workspaceErrorKind,
  type WorkspaceFileKind,
} from "../lib/fileKind";
import type { WorkspaceEntry } from "../types";

export interface OpenedWorkspaceFile {
  relativePath: string;
  name: string;
  kind: WorkspaceFileKind;
  size?: number;
  content?: string;
  absolutePath?: string;
  fallbackReason?: "too_large" | "not_utf8";
}

type LeaveChoice = "save" | "discard" | "cancel";

interface FileStore {
  childrenByDir: Record<string, WorkspaceEntry[]>;
  treeError: string | null;
  treeLoading: boolean;
  current: OpenedWorkspaceFile | null;
  draft: string;
  dirty: boolean;
  saveStatus: "saved" | "saving" | "unsaved";
  saveError: boolean;
  openError: string | null;
  pendingLeave: { resolve: (choice: LeaveChoice) => void } | null;
  loadDir: (path?: string) => Promise<void>;
  refreshExpanded: (expanded: string[]) => Promise<void>;
  openFile: (relativePath: string, size?: number) => Promise<boolean>;
  setDraft: (text: string) => void;
  save: () => Promise<void>;
  confirmLeave: () => Promise<boolean>;
  resolveLeave: (choice: LeaveChoice) => Promise<void>;
  resetVault: () => void;
}

function fileName(relativePath: string): string {
  return relativePath.split("/").pop() || relativePath;
}

function invokeError(e: unknown): string {
  if (e instanceof Error) return e.message;
  return String(e);
}

export const useFileStore = create<FileStore>((set, get) => ({
  childrenByDir: {},
  treeError: null,
  treeLoading: false,
  current: null,
  draft: "",
  dirty: false,
  saveStatus: "saved",
  saveError: false,
  openError: null,
  pendingLeave: null,

  loadDir: async (path = "") => {
    set({ treeLoading: true, treeError: null });
    try {
      const entries = await api.listWorkspaceDir(path || undefined);
      set((s) => ({
        childrenByDir: { ...s.childrenByDir, [path]: entries },
        treeLoading: false,
      }));
    } catch (e) {
      set({ treeLoading: false, treeError: invokeError(e) });
    }
  },

  refreshExpanded: async (expanded) => {
    const paths = ["", ...expanded.filter(Boolean)];
    for (const path of paths) {
      await get().loadDir(path);
    }
  },

  confirmLeave: async () => {
    if (!get().dirty) return true;
    return await new Promise<boolean>((resolve) => {
      set({
        pendingLeave: {
          resolve: (choice) => {
            void (async () => {
              if (choice === "cancel") {
                set({ pendingLeave: null });
                resolve(false);
                return;
              }
              if (choice === "save") {
                try {
                  await get().save();
                } catch {
                  set({ pendingLeave: null });
                  resolve(false);
                  return;
                }
              }
              set({
                pendingLeave: null,
                dirty: false,
                saveStatus: "saved",
                saveError: false,
              });
              resolve(true);
            })();
          },
        },
      });
    });
  },

  resolveLeave: async (choice) => {
    get().pendingLeave?.resolve(choice);
  },

  openFile: async (relativePath, size) => {
    const ok = await get().confirmLeave();
    if (!ok) return false;
    set({ openError: null });
    const kind = classifyWorkspaceFile(relativePath);
    const name = fileName(relativePath);
    try {
      if (kind === "text") {
        try {
          const content = await api.readWorkspaceFile(relativePath);
          set({
            current: { relativePath, name, kind: "text", size, content },
            draft: content,
            dirty: false,
            saveStatus: "saved",
            saveError: false,
          });
          return true;
        } catch (e) {
          const reason = workspaceErrorKind(invokeError(e));
          if (reason === "too_large" || reason === "not_utf8") {
            const absolutePath = await api.resolveWorkspacePath(relativePath).catch(() => undefined);
            set({
              current: {
                relativePath,
                name,
                kind: "external",
                size,
                absolutePath,
                fallbackReason: reason,
              },
              draft: "",
              dirty: false,
            });
            return true;
          }
          throw e;
        }
      }
      const absolutePath = await api.resolveWorkspacePath(relativePath);
      set({
        current: { relativePath, name, kind, size, absolutePath },
        draft: "",
        dirty: false,
        saveStatus: "saved",
        saveError: false,
      });
      return true;
    } catch (e) {
      set({ openError: invokeError(e), current: null, draft: "", dirty: false });
      return false;
    }
  },

  setDraft: (text) => {
    const current = get().current;
    if (!current || current.kind !== "text") return;
    set({
      draft: text,
      dirty: text !== (current.content ?? ""),
      saveStatus: text !== (current.content ?? "") ? "unsaved" : "saved",
      saveError: false,
    });
  },

  save: async () => {
    const current = get().current;
    if (!current || current.kind !== "text") return;
    set({ saveStatus: "saving", saveError: false });
    try {
      await api.writeWorkspaceFile(current.relativePath, get().draft);
      set((s) => ({
        current: s.current ? { ...s.current, content: s.draft } : null,
        dirty: false,
        saveStatus: "saved",
        saveError: false,
      }));
    } catch (e) {
      set({ saveStatus: "unsaved", saveError: true });
      throw e;
    }
  },

  resetVault: () => {
    set({
      childrenByDir: {},
      treeError: null,
      current: null,
      draft: "",
      dirty: false,
      saveStatus: "saved",
      saveError: false,
      openError: null,
      pendingLeave: null,
    });
  },
}));
```

- [ ] **Step 5: Run tests**

Run: `cd ui && npm test -- src/stores/fileStore.test.ts src/lib/fileKind.test.ts`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add ui/src/types.ts ui/src/lib/tauri.ts ui/src/stores/fileStore.ts ui/src/stores/fileStore.test.ts
git commit -m "$(cat <<'EOF'
feat: add workspace file store and IPC wrappers

EOF
)"
```

---

### Task 4: FileTree + replace sidebar FILES

**Files:**
- Create: `ui/src/components/workspace/FileTree.tsx`
- Modify: `ui/src/components/Sidebar.tsx`
- Modify: `ui/src/i18n/locales/zh-CN.json`
- Modify: `ui/src/i18n/locales/en-US.json`

**Interfaces:**
- Consumes: `useFileStore.loadDir`, `openFile`, `childrenByDir`, `treeError`
- Produces: clickable lazy tree; refresh reloads expanded dirs

- [ ] **Step 1: Add i18n keys**

In both locale files, add a sibling object (keep existing `sidebar.*` keys):

```json
  "workspace_fs": {
    "empty": "从左侧选择一个文件",
    "tree_error": "无法列出文件",
    "retry": "重试",
    "refresh": "刷新",
    "open_external": "用外部应用打开",
    "open_external_failed": "无法用外部应用打开：{{error}}",
    "too_large": "文件过大，无法在编辑器中打开",
    "not_utf8": "文件不是有效文本，无法在编辑器中打开",
    "save_failed": "保存失败，点击重试",
    "unsaved_title": "有未保存的更改",
    "unsaved_body": "切换前要先保存吗？",
    "save": "保存",
    "discard": "丢弃",
    "cancel": "取消",
    "saved": "已保存",
    "unsaved": "未保存",
    "saving": "保存中"
  }
```

English `en-US.json` values:

```json
  "workspace_fs": {
    "empty": "Select a file from the sidebar",
    "tree_error": "Could not list files",
    "retry": "Retry",
    "refresh": "Refresh",
    "open_external": "Open with default app",
    "open_external_failed": "Could not open externally: {{error}}",
    "too_large": "File is too large to open in the editor",
    "not_utf8": "File is not valid text",
    "save_failed": "Save failed, click to retry",
    "unsaved_title": "Unsaved changes",
    "unsaved_body": "Save before switching?",
    "save": "Save",
    "discard": "Discard",
    "cancel": "Cancel",
    "saved": "Saved",
    "unsaved": "Unsaved",
    "saving": "Saving"
  }
```

- [ ] **Step 2: Implement `FileTree.tsx`**

```tsx
import { ChevronDown, File, Folder } from "lucide-react";
import { useEffect, useState } from "react";
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";
import type { WorkspaceEntry } from "../../types";

function TreeNode({ entry, depth }: { entry: WorkspaceEntry; depth: number }) {
  const { childrenByDir, loadDir, openFile, current } = useFileStore();
  const [expanded, setExpanded] = useState(false);
  const selected = current?.relativePath === entry.relativePath;

  useEffect(() => {
    if (entry.kind === "dir" && expanded && !childrenByDir[entry.relativePath]) {
      void loadDir(entry.relativePath);
    }
  }, [expanded, entry.kind, entry.relativePath, childrenByDir, loadDir]);

  if (entry.kind === "dir") {
    const kids = childrenByDir[entry.relativePath];
    return (
      <div>
        <button
          type="button"
          className="flex items-center gap-1.5 w-full px-2 py-1 rounded-md text-left text-[13px] text-on-surface hover:bg-surface-container"
          style={{ paddingLeft: 8 + depth * 12 }}
          onClick={() => setExpanded((v) => !v)}
        >
          <ChevronDown
            size={12}
            className={`flex-shrink-0 text-on-surface-variant/50 transition-transform ${expanded ? "" : "-rotate-90"}`}
          />
          <Folder size={13} className="flex-shrink-0 text-on-surface-variant/70" />
          <span className="truncate">{entry.name}</span>
        </button>
        {expanded && (
          <div>
            {(kids ?? []).map((child) => (
              <TreeNode key={child.relativePath} entry={child} depth={depth + 1} />
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <button
      type="button"
      className={`flex items-center gap-1.5 w-full px-2 py-1 rounded-md text-left text-[13px] ${
        selected ? "text-primary" : "text-on-surface hover:bg-surface-container"
      }`}
      style={{
        paddingLeft: 8 + depth * 12,
        backgroundColor: selected
          ? "color-mix(in srgb, var(--ink-primary) 10%, transparent)"
          : undefined,
      }}
      onClick={() => void openFile(entry.relativePath, entry.size)}
    >
      <File size={13} className="flex-shrink-0 text-on-surface-variant/70" />
      <span className="truncate">{entry.name}</span>
    </button>
  );
}

export function FileTree() {
  const t = useT();
  const { childrenByDir, treeError, loadDir } = useFileStore();
  const root = childrenByDir[""] ?? [];

  useEffect(() => {
    if (!childrenByDir[""] && !treeError) void loadDir("");
  }, [childrenByDir, treeError, loadDir]);

  if (treeError) {
    return (
      <div className="px-3 py-2 text-2xs text-error">
        <div>{t("workspace_fs.tree_error")}</div>
        <button type="button" className="underline mt-1" onClick={() => void loadDir("")}>
          {t("workspace_fs.retry")}
        </button>
        <div className="mt-1 text-on-surface-variant">{treeError}</div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-2 min-h-0 pb-4">
      {root.map((entry) => (
        <TreeNode key={entry.relativePath} entry={entry} depth={0} />
      ))}
    </div>
  );
}

```

`.git` / `node_modules` / `.inknote` / `target` stay collapsed because local `expanded` defaults to `false`. Do not auto-expand them.

- [ ] **Step 3: Replace FILES body in `Sidebar.tsx`**

Keep NAV, divider, Git commit/sync buttons, VaultSwitcher.

Remove from this file: `TagFilterBar`, `buildTree`, `NoteItem`, `FolderItem`, `NoteContextMenu`, `FolderContextMenu`, `NewFolderInput`, `NewNoteTypeDialog`, sort mode, create `+` menu, `loadNotes` / `openNote` / `newNote` usage in the FILES section.

FILES header becomes: label `t("sidebar.files")` + existing Git commit/sync + refresh that calls `useFileStore.getState().refreshExpanded(Object.keys(useFileStore.getState().childrenByDir))`.

Replace the files tree JSX with `<FileTree />`.

On `inknote:vault-changed` (already listened): also `useFileStore.getState().resetVault(); void useFileStore.getState().loadDir("");`.

Remove unused imports after the cut. Do not delete the sidebar component files on disk (`NoteItem.tsx` etc.) in this task; just stop importing them from `Sidebar.tsx`.

- [ ] **Step 4: Typecheck**

Run: `cd ui && npx tsc --noEmit`

Expected: no errors from Sidebar / FileTree / i18n keys.

- [ ] **Step 5: Commit**

```bash
git add ui/src/components/workspace/FileTree.tsx ui/src/components/Sidebar.tsx ui/src/i18n/locales/zh-CN.json ui/src/i18n/locales/en-US.json
git commit -m "$(cat <<'EOF'
feat: show vault file tree in the workspace sidebar

EOF
)"
```

---

### Task 5: Monaco workspace + type routing

**Files:**
- Create: `ui/src/lib/monacoEnv.ts`
- Create: `ui/src/components/workspace/FileEditor.tsx`
- Create: `ui/src/components/workspace/ImagePreview.tsx`
- Create: `ui/src/components/workspace/ExternalFileCard.tsx`
- Create: `ui/src/components/workspace/UnsavedChangesDialog.tsx`
- Create: `ui/src/components/workspace/FileWorkspace.tsx`
- Modify: `ui/package.json` (and lockfile via npm/pnpm install)
- Modify: `ui/src/App.tsx`
- Modify: `ui/src/stores/uiStore.ts`
- Modify: `ui/src/components/sidebar/VaultSwitcher.tsx`

**Interfaces:**
- Consumes: `useFileStore`, `monacoLanguage`, `api.openVaultResource`, `api.resolveWorkspacePath`
- Produces: workspace main pane; leave-guard on view/vault change

- [ ] **Step 1: Install Monaco**

From `ui/`:

```bash
npm install monaco-editor @monaco-editor/react
```

If the repo root uses pnpm workspace, run the install the same way other UI deps were added (`pnpm add` in `ui` or workspace filter). Do not invent a second package manager.

- [ ] **Step 2: Monaco workers (`ui/src/lib/monacoEnv.ts`)**

```ts
import { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import editorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";
import jsonWorker from "monaco-editor/esm/vs/language/json/json.worker?worker";
import cssWorker from "monaco-editor/esm/vs/language/css/css.worker?worker";
import htmlWorker from "monaco-editor/esm/vs/language/html/html.worker?worker";
import tsWorker from "monaco-editor/esm/vs/language/typescript/ts.worker?worker";

self.MonacoEnvironment = {
  getWorker(_, label) {
    if (label === "json") return new jsonWorker();
    if (label === "css" || label === "scss" || label === "less") return new cssWorker();
    if (label === "html" || label === "handlebars" || label === "razor") return new htmlWorker();
    if (label === "typescript" || label === "javascript") return new tsWorker();
    return new editorWorker();
  },
};

loader.config({ monaco });
```

- [ ] **Step 3: Pane components**

`FileEditor.tsx`:

```tsx
import Editor from "@monaco-editor/react";
import { useEffect } from "react";
import "../../lib/monacoEnv";
import { monacoLanguage } from "../../lib/fileKind";
import { useFileStore } from "../../stores/fileStore";
import { useThemeStore } from "../../stores/themeStore";

export function FileEditor() {
  const { current, draft, setDraft, save } = useFileStore();
  const resolved = useThemeStore((s) => s.resolved);
  const monacoTheme = resolved === "dark" ? "vs-dark" : "light";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        void save();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [save]);

  if (!current || current.kind !== "text") return null;

  return (
    <Editor
      height="100%"
      language={monacoLanguage(current.relativePath)}
      value={draft}
      theme={monacoTheme}
      onChange={(value) => setDraft(value ?? "")}
      options={{
        minimap: { enabled: false },
        fontSize: 13,
        wordWrap: "on",
        scrollBeyondLastLine: false,
        automaticLayout: true,
      }}
    />
  );
}
```

If `themeStore` has no `theme` field named that way, read the existing store (`ui/src/stores/themeStore.ts`) and use its actual dark/light flag. Do not invent a new theme system.

`ImagePreview.tsx`:

```tsx
import { convertFileSrc } from "@tauri-apps/api/core";
import { useFileStore } from "../../stores/fileStore";

export function ImagePreview() {
  const current = useFileStore((s) => s.current);
  if (!current?.absolutePath) return null;
  return (
    <div className="h-full w-full flex items-center justify-center bg-surface overflow-auto p-6">
      <img
        src={convertFileSrc(current.absolutePath)}
        alt={current.name}
        className="max-w-full max-h-full object-contain"
      />
    </div>
  );
}
```

`ExternalFileCard.tsx`:

```tsx
import { useState } from "react";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";

export function ExternalFileCard() {
  const t = useT();
  const current = useFileStore((s) => s.current);
  const [error, setError] = useState<string | null>(null);
  if (!current) return null;

  const reason =
    current.fallbackReason === "too_large"
      ? t("workspace_fs.too_large")
      : current.fallbackReason === "not_utf8"
        ? t("workspace_fs.not_utf8")
        : null;

  return (
    <div className="h-full flex items-center justify-center p-8">
      <div className="max-w-md w-full rounded-xl border border-outline-variant/20 bg-surface-container-low p-6 space-y-3">
        <div className="text-base font-medium text-on-surface">{current.name}</div>
        <div className="text-sm text-on-surface-variant">{current.relativePath}</div>
        {current.size != null && (
          <div className="text-sm text-on-surface-variant">{current.size} bytes</div>
        )}
        {reason && <div className="text-sm text-on-surface-variant">{reason}</div>}
        <button
          type="button"
          className="px-3 py-2 rounded-lg bg-primary text-on-primary text-sm"
          onClick={async () => {
            setError(null);
            try {
              await api.openVaultResource(current.absolutePath || current.relativePath);
            } catch (e) {
              setError(String(e));
            }
          }}
        >
          {t("workspace_fs.open_external")}
        </button>
        {error && (
          <div className="text-sm text-error">
            {t("workspace_fs.open_external_failed", { error })}
          </div>
        )}
      </div>
    </div>
  );
}
```

`UnsavedChangesDialog.tsx`:

```tsx
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";

export function UnsavedChangesDialog() {
  const t = useT();
  const pendingLeave = useFileStore((s) => s.pendingLeave);
  const resolveLeave = useFileStore((s) => s.resolveLeave);
  if (!pendingLeave) return null;
  return (
    <div className="fixed inset-0 z-[400] flex items-center justify-center bg-black/30">
      <div className="w-[360px] rounded-xl bg-surface border border-outline-variant/20 p-5 space-y-4">
        <div className="text-base font-medium">{t("workspace_fs.unsaved_title")}</div>
        <div className="text-sm text-on-surface-variant">{t("workspace_fs.unsaved_body")}</div>
        <div className="flex justify-end gap-2">
          <button type="button" className="px-3 py-1.5 text-sm" onClick={() => void resolveLeave("cancel")}>
            {t("workspace_fs.cancel")}
          </button>
          <button type="button" className="px-3 py-1.5 text-sm" onClick={() => void resolveLeave("discard")}>
            {t("workspace_fs.discard")}
          </button>
          <button
            type="button"
            className="px-3 py-1.5 text-sm rounded-lg bg-primary text-on-primary"
            onClick={() => void resolveLeave("save")}
          >
            {t("workspace_fs.save")}
          </button>
        </div>
      </div>
    </div>
  );
}
```

`FileWorkspace.tsx`:

```tsx
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";
import { FileEditor } from "./FileEditor";
import { ImagePreview } from "./ImagePreview";
import { ExternalFileCard } from "./ExternalFileCard";
import { UnsavedChangesDialog } from "./UnsavedChangesDialog";

export function FileWorkspace() {
  const t = useT();
  const current = useFileStore((s) => s.current);
  const openError = useFileStore((s) => s.openError);
  const saveError = useFileStore((s) => s.saveError);
  const save = useFileStore((s) => s.save);

  return (
    <div className="relative h-full w-full">
      {openError && (
        <div className="absolute top-3 left-3 z-10 text-sm text-error">{openError}</div>
      )}
      {saveError && (
        <button
          type="button"
          className="absolute top-3 right-3 z-10 text-sm text-error underline"
          onClick={() => void save()}
        >
          {t("workspace_fs.save_failed")}
        </button>
      )}
      {!current && !openError && (
        <div className="h-full flex items-center justify-center text-sm text-on-surface-variant">
          {t("workspace_fs.empty")}
        </div>
      )}
      {current?.kind === "text" && <FileEditor />}
      {current?.kind === "image" && <ImagePreview />}
      {current?.kind === "external" && <ExternalFileCard />}
      <UnsavedChangesDialog />
    </div>
  );
}
```

Use `useThemeStore((s) => s.resolved)` — it is already `"light" | "dark"`.

- [ ] **Step 4: Mount workspace and leave-guard**

`App.tsx`: replace

```tsx
{view === "workspace" ? (
  <div className="flex h-full overflow-hidden">
    <Editor />
    {rightPanelOpen && <RightPanel />}
  </div>
) : (
```

with

```tsx
{view === "workspace" ? (
  <FileWorkspace />
) : (
```

Remove unused `Editor`, `RightPanel`, `rightPanelOpen` imports/bindings if nothing else in the file needs them. Keep the existing `view === "workspace" && agentPanelOpen` Agent panel.

`uiStore.setView`: before switching away from workspace, await `useFileStore.getState().confirmLeave()`; if `false`, return without changing `view`. Keep the existing `flushActiveDraft` call (harmless).

`VaultSwitcher.handleSwitch`: before `api.switchVault`, `const ok = await useFileStore.getState().confirmLeave(); if (!ok) return;`. After success: existing `resetVault()` plus `useFileStore.getState().resetVault(); void useFileStore.getState().loadDir("");`.

- [ ] **Step 5: Typecheck + unit tests**

Run:

```bash
cd ui && npx tsc --noEmit && npm test -- src/stores/fileStore.test.ts src/lib/fileKind.test.ts
```

Expected: PASS / no tsc errors.

- [ ] **Step 6: Commit**

```bash
git add ui/package.json ui/package-lock.json ui/src/lib/monacoEnv.ts ui/src/components/workspace ui/src/App.tsx ui/src/stores/uiStore.ts ui/src/components/sidebar/VaultSwitcher.tsx
git commit -m "$(cat <<'EOF'
feat: open workspace files in Monaco with external fallback

EOF
)"
```

If the repo uses `pnpm-lock.yaml` instead, add that lockfile, not `package-lock.json`.

---

### Task 6: Top bar path + drop note tabs in workspace

**Files:**
- Modify: `ui/src/components/TopBar.tsx`
- Modify: `ui/src/components/AppTitleBar.tsx`

**Interfaces:**
- Consumes: `useFileStore.current`, `dirty`, `saveStatus`, `saveError`, `save`
- Produces: workspace chrome shows path + save state; no note tabs / right panel / encryption

- [ ] **Step 1: Change `TopBar` workspace branch**

When `view === "workspace"`:

- If no `current`, return `null` (empty state needs no note chrome).
- Else render a slim header: `current.relativePath` + status text (`workspace_fs.saved` / `unsaved` / `saving`). If `saveError`, the status control calls `save()`.
- Do not render encryption, color-eink, or right-panel buttons on workspace.
- Do not read `currentNote` / `workspaceHomeVisible` for workspace visibility.

Leave non-workspace TopBar behavior as-is (gallery/agent/git still use the existing header).

- [ ] **Step 2: Change `AppTitleBar` center label**

When `view === "workspace"`, do not render `NoteTitleTabs`. Render `current?.relativePath ?? t("nav.workspace")`. Keep `NoteTitleTabs` in the file unused, or only render it when `view !== "workspace"` if some other view still depends on it — first version: workspace never mounts `NoteTitleTabs`.

Do not delete the `NoteTitleTabs` function if that causes a large unrelated diff; simply stop calling it from the workspace branch.

- [ ] **Step 3: Typecheck**

Run: `cd ui && npx tsc --noEmit`

Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add ui/src/components/TopBar.tsx ui/src/components/AppTitleBar.tsx
git commit -m "$(cat <<'EOF'
feat: show workspace file path instead of note tabs

EOF
)"
```

---

### Task 7: Manual verification

**Files:** none new

- [ ] **Step 1: Start the desktop app**

Run the existing Tauri dev command from the repo root (same as README / package.json, typically `npm run tauri dev` or `cargo tauri dev`).

- [ ] **Step 2: Hand-check against the spec**

1. Sidebar FILES lists folders and non-md files, not just notes.
2. `.git` / `node_modules` appear collapsed and can be expanded without freezing the UI.
3. Open a `.md`, edit, `Cmd/Ctrl+S`, reopen — change persisted.
4. Unsaved edit + click another file → save / discard / cancel dialog works.
5. Open a `.pdf` or `.pptx` → card + system app opens.
6. Open a `.png` → in-app image.
7. Workspace does not show `WorkspaceHome` or BlockNote.
8. Agent view still opens and can run.

- [ ] **Step 3: Commit only if verification forced a fix**

If you had to fix bugs, commit those fixes with `fix:` messages. Do not commit unrelated formatting.

---

## Self-review

| Spec item | Task |
|-----------|------|
| Vault file tree, lazy load | 1, 4 |
| Monaco edit + save | 3, 5 |
| Image preview | 5 |
| PDF/PPT external open | 5 |
| Path escape / size / utf-8 | 1, 2, 3 |
| Dirty confirm | 3, 5 |
| Remove WorkspaceHome / BlockNote from workspace | 5 |
| Keep Agent / note backend | 4–6 do not delete them |
| Top bar path, no note tabs / RightPanel | 5, 6 |
| No create/delete/tabs/preview split | not scheduled |
| Refresh-only FILES header | 4 |
| Global search unchanged | not touched |

No TBD leftovers. Command names, error strings, and store methods are the same across tasks.
