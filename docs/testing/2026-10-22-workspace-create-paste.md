# 工作区文件树：新建文件/文件夹 与 系统剪贴板粘贴（REQ-131）

- 日期：2026-10-22
- 需求：`REQ-131`（项目需求池）
- 状态：**implemented / experimental**（代码与自动化验证完成；原生窗口交互待用户实机复测）

## 用户诉求

1. 工作区左侧文件列表里，对文件夹右键需要「新增文件」「新增文件夹」；新增文件就是普通空文本文件。
2. 在 Finder 里 `Cmd+C` 复制文件后，希望在文件树里 `Cmd+V` 粘贴进来。

## 做了什么

### 宿主（Rust）

| 文件 | 变更 |
|---|---|
| `crates/trilobite-capability/src/workspace.rs` | 新增 `create_directory`（父目录一并创建，已存在报 `exists`）、`import_external_entry`（外部文件/目录复制进工作区目录，同名自动 `name 2.ext`，跳过符号链接，目录递归有预算上限，拒绝复制进自身）、`unique_entry_name` |
| `crates/trilobite-capability/src/lib.rs` | 导出上述两个新函数 |
| `src-tauri/src/commands/workspace_fs.rs` | 新增命令 `create_workspace_dir`、`paste_workspace_entries_from_clipboard`；macOS 经 AppKit `NSPasteboard` 读取 `public.file-url`（主线程执行 + 3 秒超时兜底），并配 `file_url_to_path` / `percent_decode` |
| `src-tauri/src/lib.rs` | 注册两个新命令 |
| `src-tauri/Cargo.toml` | macOS 启用 `objc2-app-kit` 的 `NSPasteboard` / `NSPasteboardItem` feature |

写盘边界没有放宽：目标目录仍由 `resolve_dir_ref` / `resolve_for_create` 校验在工作区根内；
新增的是「读系统剪贴板里的文件路径 + 复制进工作区」，没有新增任意路径写入通道。

### 前端（UI）

| 文件 | 变更 |
|---|---|
| `ui/src/components/workspace/FileTree.tsx` | 右键菜单（目录条目、文件条目所在目录、空白处根）新增「新建文件」「新建文件夹」与常驻「粘贴」；就地命名输入复用重命名输入框；新建的文件创建后直接在编辑器打开；`Cmd/Ctrl+V` 与 `paste` 事件触发系统剪贴板粘贴（焦点在 input/textarea/contenteditable 时不拦截），落点为最近一次点击/右键的目录；错误码 `clipboard has no files` / `exists` 转成中文提示 |
| `ui/src/components/workspace/entryName.ts` | 抽出纯函数 `nextEntryName`，用于新建时按目录已有条目自动避重 |
| `ui/src/stores/fileStore.ts` | 新增 `createEntry(dir, kind, name)`、`pasteFromSystemClipboard(targetDir)` |
| `ui/src/lib/tauri.ts` | 新增 `createWorkspaceDir`、`pasteWorkspaceEntriesFromClipboard` 的 IPC 封装 |
| `ui/src/i18n/locales/{zh-CN,en-US}.json` | 新增 `menu_new_file` / `menu_new_folder` / `new_file_default` / `new_folder_default` / `clipboard_empty` / `exists_error` |

粘贴行为：内部剪贴板（条目剪切/复制）优先；内部剪贴板为空时才读系统剪贴板里的文件。
从外部粘贴同名条目**不覆盖**，由 `unique_entry_name` 改成 `name 2.ext`。

## 验证证据（本轮实际执行）

| 命令 | 结果 |
|---|---|
| `cargo test -p trilobite-capability workspace::` | **27 passed**（含新增 6 项：建目录/建目录已存在/导入文件/同名改名/目录递归导入/拒绝复制进自身/拒绝符号链接源） |
| `cargo check -p tlb-tauri` | 通过（仅既有 warnings） |
| `cargo test -p tlb-tauri --lib clipboard_path_tests` | **3 passed**（`file://` URL → 本地路径、非 file URL 拒绝、百分号解码） |
| `npx tsc --noEmit -p tsconfig.json`（`ui/`） | 通过 |
| `npx vitest run src/components/workspace src/stores/fileStore.test.ts` | **22 passed**（`entryName` 4 项 + `fileStore` 新增 4 项 + 既有用例） |
| `pnpm run build`（`ui/`） | 成功（`ui/dist` 产出，含 file-viewer 资源） |

## 未验证 / 已知限制（不要当作已验收）

1. **原生窗口未实机验证**：右键菜单的新建流程、新建后自动打开、粘贴的实际落盘，本轮只用单测与类型/构建覆盖，未在 Tauri 原生窗口里点过；需要重启应用（新增了宿主命令）后由用户复测。
2. **macOS 下 `Cmd+V` 能否到达 WebView 的键盘事件未知**：应用自定义菜单里有系统预定义「粘贴」项（`PredefinedMenuItem::paste`），
   `Cmd+V` 可能被菜单消费而不触发 DOM `keydown`/`paste`。因此粘贴做了双通道：能收到键盘/粘贴事件就走该路径，
   收不到时**右键「粘贴」始终可用**（宿主直接读系统剪贴板，不依赖 WebView 事件）。实机确认后应把结论补进本节。
3. **非 macOS 平台**：`clipboard_file_paths` 在非 macOS 返回空，Windows/Linux 需要另行实现（CF_HDROP / text-uri-list），当前会提示「剪贴板里没有可粘贴的文件」。
4. 从系统剪贴板粘贴进来的目录不会递归重建内部文件的搜索索引（与既有「工作区内复制目录」行为一致）。
5. 粘贴目录时源目录若包含目标目录本身会被拒绝（`cannot move into itself`），提示为英文错误码原文。

## 回退点

本轮改动集中在上述 5 个 Rust 文件与 5 个 UI 文件 + 2 个 locale JSON + 2 个新文件，
可用 `git revert`（或回退本轮 commit）完整撤销；未触及其他模块。


## 第二轮：实机复测反馈后的修复（2026-10-22）

用户反馈「还是没办法从 Finder 粘贴」。诊断为两个独立问题：

### 1. file reference URL 没被解析（真正的 bug）

- 证据：`osascript -e 'clipboard info'` 显示剪贴板含 `«class furl»`（确实复制了文件）；
  宿主诊断测试读到 `/.file/id=6571367.90351866`；`stat "/.file/id=..."` 返回 `Not a directory`。
- 原因：Finder 复制文件时 NSPasteboard 常给出 *file reference URL*（`file:///.file/id=...`），
  它不是可直接 `stat` 的路径，必须经 `NSURL` 还原。
- 修复：新增 `file_url_string_to_path`（`NSURL::URLWithString` → `filePathURL()` → `path()`），
  原字符串解析 `file_url_to_path` 保留为回退；`objc2-foundation` 增加 `NSURL` feature。
- 修复后同一诊断测试输出真实路径 `/Users/wuguirong/Downloads/stitch_ (5)/screen.png`，
  并断言每个路径 `exists()`。

### 2. `Cmd+V` 到不了页面

- 现象：日志里没有任何粘贴命令报错，说明请求根本没发出。
- 原因：macOS 上 `Cmd+V` 由应用菜单的系统预定义「粘贴」转发给焦点元素；
  焦点不在可编辑元素时 WebKit 不派发 DOM `paste` 事件，前端监听拿不到。
- 修复：文件树内放一个不可见的 `textarea` 作为粘贴落点，在文件树内按下鼠标时（点文件条目除外）
  把焦点交给它；系统粘贴落到它身上后由 `onPaste` 转成「粘贴文件」。
  原有 keydown / document `paste` 监听保留，覆盖其它平台与情形。
- 顺带修正粘贴优先级：**系统剪贴板有文件时优先用它**，没有才回落到文件树内部剪贴板，
  避免内部残留条目抢走 Finder 粘贴。剪贴板「没有文件」不再当异常，store 返回空列表由调用方回落。

### 第二轮验证（实际执行）

| 命令 | 结果 |
|---|---|
| `cargo test -p tlb-tauri --lib clipboard_path_tests -- --include-ignored --nocapture` | 5 passed；打印真实路径，路径存在性断言通过 |
| `cargo test -p trilobite-capability workspace::` | 27 passed |
| `npx tsc --noEmit -p tsconfig.json` | 通过 |
| `npx vitest run src/components/workspace src/stores/fileStore.test.ts` | 23 passed |
| `cargo build -p tlb-tauri` | 成功 |
| `pnpm run build` | 成功（`ui/dist` 已更新） |

### 仍需实机确认（不要当作已验收）

1. 隐藏 textarea 接管焦点后，`Cmd+V` 是否真的派发 `paste` —— 需要重启应用（宿主已改）后实测。
2. 右键「粘贴到此目录」现在应可直接工作（路径解析已修），本轮未在原生窗口点过。
3. 焦点接管副作用：在文件树内点击后焦点停留在隐藏 textarea，键盘方向键导航等行为需复核。
4. 非 macOS 平台仍无系统剪贴板文件通道（保持原有提示）。
