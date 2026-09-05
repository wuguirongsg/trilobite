# Agent 文件工具替换笔记工具（第一版）

**状态**：implemented  
**日期**：2026-09-05  
**范围**：从 Agent 工具目录拿掉笔记 CRUD / 任务卡 / 手写笔记工具，换成 Vault 文件列举、读取、搜索、新建与编辑。

## 目标

Agent 把 Vault 当工作区文件树用，不再把「笔记」当成唯一可读写对象。用户让 Agent 整理、修改、保存结果时，走文件工具；设置页「工具」里不再出现笔记专用操作。

成功标准：

- 设置目录不再列出 8 个笔记工具
- Agent 能列目录、读文本、搜文本、新建文件、改已有文件
- 写操作经 Rust host 落盘，Python 不直接写 Vault
- 工作区 UI 保存行为不变（只覆盖已有文件）
- Gallery / 笔记 IPC / 语义索引本轮不拆

## 已定决策

| 项 | 选择 |
|----|------|
| 新工具 | `list_dir`、`read_file`、`search_files`、`write_file`、`edit_file` |
| 新建 | `write_file` 可创建文件；缺失父目录一并创建 |
| 写通道 | Rust host（新接口）；不启用现有 `filesystem_*` |
| UI 保存 | `write_workspace_file` 仍只覆盖已存在文件 |
| 任务卡 | `analyze_note` / `transform_note` 下线，不做文件版 |
| 手写 | `create_handwriting_note` 下线 |
| 语义搜 | `search_notes_semantic` 本轮保留，文案改成「找不到再 `list_dir` + `read_file`」 |
| 笔记后端 | `noteStore`、Gallery、`/draft/save` 等保留，仅 Agent 不再挂笔记工具 |

## 从目录移除

| 工具 | 处理 |
|------|------|
| `list_notes` | 移除 always-on，由 `list_dir` 替代 |
| `read_note` | 移除，由 `read_file` 替代 |
| `search_notes_text` | 移除，由 `search_files` 替代 |
| `create_note` | 移除，由 `write_file` 替代 |
| `edit_note` | 移除，由 `edit_file` 替代 |
| `analyze_note` | 从 always-on 移除；实现可留在仓库，本轮不挂目录 |
| `transform_note` | 同上 |
| `create_handwriting_note` | 从 always-on 移除 |

`read_pdf` / `read_word` / `read_excel` / `read_pptx` / `read_text` 保留。`read_text` 仍只用于用户给出的外部绝对路径；Vault 内文本一律 `read_file`。

## 新工具

路径一律相对 Vault 根，使用 `/`。非法路径、逃出 Vault：工具返回错误字符串，不抛给模型堆栈。

### `list_dir(path="")`

列出一层子项（文件 + 目录），不递归。空或 `"."` 表示 Vault 根。

返回每行 `[file|dir] 相对路径`，同一层目录在前，然后按名字大小写不敏感排序（与工作区树一致）。

Agent 要往下走就再调一次更深的 `path`。

### `read_file(path, offset=0, limit=8000, outline_only=false)`

读 Vault 内 UTF-8 文本。分页规则与现 `read_note` 相同：`limit` 默认 8000、上限 12000；返回 `path_meta`（offset / next_offset / total_chars / has_more / truncated）。

- 目录、不存在、非 UTF-8、大于 2MB：返回错误，并提示改用 `read_pdf` 等或缩小范围
- `outline_only=true`：只对 Markdown 标题做大纲（`#` 行 + start_offset）；其它扩展名返回「无大纲」
- 不再剥离 YAML front matter，全文原样返回

### `search_files(query, folder="", case_sensitive=false)`

在文本文件中做关键词搜索，不限 `.md`。

- `folder` 限定子树；默认整个 Vault
- 只扫文本扩展名（与工作区 Monaco 文本表相同）
- 单文件超过 2MB 或读失败则跳过
- 每条：路径、行号、前后各 1 行；最多 50 条后停止

### `write_file(path, content)`

新建或整文件覆盖。

- `path` 不存在：创建文件；缺失的父目录一并 `create_dir_all`
- `path` 已是普通文件：覆盖
- `path` 已是目录，或某一路径分量是文件却被当作目录：拒绝
- 内容按 UTF-8 写入；字节数 > 2MB：拒绝
- 返回：相对路径、`created=true|false`、字符数
- 不做 git commit，不写 tantivy / LanceDB，不生成笔记 front matter
- 不做空标题 / 空正文的笔记预检

### `edit_file(path, ...)`

只改已存在的普通文件。Python 读出全文，改完经同一条 Rust 写回。

| mode | 行为 |
|------|------|
| `replace` | 用 `content` 整篇替换 |
| `append` | 文末追加 `content` |
| `str_replace` | `old_str` → `new_str`（`new_str=""` 即删除）；默认要求唯一匹配，`replace_all` 可全替 |
| `insert` | 在唯一 `anchor` 的 `before` / `after` 插入 `content` |

文件不存在时返回错误，不改为创建（创建只用 `write_file`）。

## 落盘与路径

```
list_dir / read_file / search_files
  → sidecar 只读扫盘（现有 vault 路径校验）

write_file / edit_file
  → host_client POST /workspace/write
      → Rust 校验路径并写盘
```

### Rust

现有 `resolve_in_vault` 要求目标已存在，UI 的 `write_workspace_file` / `read_workspace_file` **不改**。

新增 `resolve_for_create`：

- 同样拒绝绝对路径、`..`、空段、盘符
- 允许最终文件尚不存在
- canonicalize 已存在的最近祖先，确认整条路径仍落在 Vault 内
- 写盘前 `create_dir_all` 缺失父目录

新增 host：`POST /workspace/write`，Bearer 与现有 host 相同。

请求：`{ "path": "docs/foo.md", "content": "..." }`  
成功：`{ "path": "docs/foo.md", "created": true, "bytes": 12 }`  
失败：HTTP 4xx + 与工作区相同的短错误（`invalid path` / `path escapes vault` / `is a directory` / `too large`）。

不新增 Tauri 命令给前端。不把 UI 保存改成可新建。

### 不启用

`filesystem_list` / `filesystem_read` / `filesystem_write` 继续不当 always-on。`filesystem_write` 禁止写 `.md` 的旧规则不再作为 Agent 主路径。

## 提示词与复盘

所有点名旧工具的指引改成新工具，至少包括：

- `research_agent` 系统提示 / 轻量提示 / 工具说明
- `plans/executor.py`
- `memory/invariants.py`、`pre_save_reflect.py`、`task_completion_reflect.py`
- `search_notes_semantic` 无结果时的降级文案
- 设置页工具活动 i18n（`zh-CN` / `en-US` 里 `create_note` 等键）

「保存/创建笔记」类用户目标：复盘改为检查是否调用了 `write_file` / `edit_file`。  
禁止用 `shell_exec` 读写 Vault 文本：改为禁止绕过 `read_file` / `write_file` / `edit_file`。

## 错误处理

| 情况 | 工具返回 |
|------|----------|
| 路径非法 / 逃出 Vault | 短错误，与 Rust 文案对齐 |
| 列出的不是目录 | 不是目录 |
| 读目录 / 非文件 | 是目录 / 不是文件 |
| 读超大 / 非 UTF-8 | too large / not utf-8，提示改用文档工具 |
| 写超过 2MB | too large |
| 写到已有目录 | is a directory |
| `edit_file` 目标不存在 | 文件不存在，请用 write_file 创建 |
| `str_replace` / `insert` 匹配不唯一 | 说明次数，要求加长上下文或 `replace_all` |
| Host 未就绪 | Rust host API 未就绪 |

## 测试

- Rust：`resolve_for_create` 拒绝 `..` 与绝对路径；可写尚不存在的 `a/b/c.txt` 并创建父目录；写到已有目录失败；内容 > 2MB 失败；写后文件仍在 Vault 内。
- Python：五工具映射与分页 / `str_replace` 行为；`edit_file` 不创建文件；`write_file` 经 host mock 成功返回 `created`。
- 提示词测试：旧工具名不再作为「必须调用」清单（`test_research_agent_dsml.py` 等）。
- 手验：设置页核心工具出现五个新名字、不见笔记八件套；对话里让 Agent 新建一个 `.md` 并再改一行。

## 第一版不做

- 删除 / 重命名 / 单独 `mkdir`
- `analyze_file` / `transform_file` 任务卡
- 文件语义索引
- 拆除 Gallery、笔记 IPC、`/draft/save`
- 卸载 BlockNote
- 改工作区 UI 为可新建文件
- 写文件后自动 git commit 或更新笔记索引

## 非目标

这不是把 Agent 做成 IDE，也不是一次拆掉笔记后端。只让对话工具和「工作区是文件」对齐。
