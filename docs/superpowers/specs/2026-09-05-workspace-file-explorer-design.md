# 工作区文件树 + Monaco 编辑器（第一版）

**状态**：planned  
**日期**：2026-09-05  
**范围**：替换工作区侧栏笔记树与 BlockNote 查看链，改为 Vault 全文件浏览与文本编辑。

## 目标

工作区不再是笔记产品。左侧列出当前 Vault 下的全部文件；点击文本文件用 Monaco 编辑并保存；图片在应用内预览；PDF / PPT 等用系统默认应用打开。

成功标准：

- 侧栏能浏览 Vault 全文件（懒加载）
- 文本能编辑，`Cmd/Ctrl+S` 保存，未保存有脏标记
- PDF / PPT 等能外部打开
- 工作区不再出现 `WorkspaceHome` 和 BlockNote

## 已定决策

| 项 | 选择 |
|----|------|
| 文本编辑 | 可编辑并保存（方案 B） |
| 编辑器 | Monaco（`@monaco-editor/react`），源码模式，不做 Markdown WYSIWYG |
| 根目录 | 当前 Vault 的 `notes_dir` |
| 树加载 | 按目录懒加载，不一次扫整库 |
| 标签页 | 第一版单文件，不做多标签 |
| 文件变更 | 第一版不新建 / 删除 / 重命名 / 拖拽 |
| 笔记后端 | Agent / Gallery / 项目继续可用；工作区 UI 不再调用 `openNote` |
| BlockNote 依赖 | 工作区停用入口；第一版不卸载 npm 包 |

## 交互

### 侧栏 FILES

- 展示当前 Vault 根的文件树：文件夹 + 所有文件，不再只列 `.md`。
- `.git`、`.inknote`、`node_modules`、`target` 出现在树里，默认折叠；用户可手动展开。
- 去掉标签筛选、笔记排序、新建（`+`）、笔记右键菜单、`NoteItem` / `buildTree`。
- FILES 区头只留刷新：重新拉取已展开目录的一层列表。
- 保留 NAV、Git 区头按钮、底部 `VaultSwitcher`。
- 同一层排序：文件夹在前，然后按文件名大小写不敏感排列。
- 切换 Vault 时清空已打开文件与树缓存，重新列出新根。
- 顶栏全局搜索第一版不改，仍走现有笔记搜索，不接到文件树。

### 主区分流

| 类型 | 判定 | 主区 |
|------|------|------|
| 文本 | 扩展名属于文本表，且内容为合法 UTF-8、大小 ≤ 2MB | Monaco，可编辑保存 |
| 图片 | `.png` `.jpg` `.jpeg` `.webp` `.gif` `.svg` | 应用内预览 |
| 外部 | 其余（含 `.pdf` `.ppt` `.pptx` `.doc` `.docx`），或文本通道被拒绝 | 文件名 / 大小 / 类型 +「用外部应用打开」 |

未选文件时：空状态文案「从左侧选择一个文件」。不再渲染 `WorkspaceHome`（新建笔记 / 手写 / 采集 / 询问 Agent 那四个入口）。

文本扩展名（第一版固定集合）：

`.md` `.markdown` `.txt` `.json` `.jsonc` `.yaml` `.yml` `.toml` `.xml` `.html` `.css` `.scss` `.ts` `.tsx` `.js` `.jsx` `.mjs` `.cjs` `.py` `.rs` `.go` `.java` `.kt` `.swift` `.c` `.h` `.cpp` `.hpp` `.cs` `.rb` `.php` `.sh` `.bash` `.zsh` `.fish` `.sql` `.graphql` `.vue` `.svelte` `.astro` `.ini` `.cfg` `.conf` `.env` `.gitignore` `.dockerignore` `.editorconfig` `.lock` `.csv` `.log` `.r` `.lua` `.zig` `.dart`

不在此表、或读失败（超大 / 非 UTF-8）→ 走外部卡片，并说明原因。

### 保存与离开

- 编辑产生脏标记；`Cmd/Ctrl+S` 调用 `write_workspace_file`。
- 保存成功清除脏标记；失败保留内容和脏标记，提示「保存失败，点击重试」。
- 未保存时切换文件、切换 Vault、离开 `workspace` 视图：对话框「保存 / 丢弃 / 取消」。
- 第一版不做自动草稿备份。

### 顶栏与右侧栏

- 工作区顶栏改为当前文件相对路径 + 脏/保存状态；去掉笔记标题标签页。
- 工作区不再打开笔记 `RightPanel`（大纲 / 历史 / 图谱）。
- `view === "workspace"` 时右侧 Agent 面板保持现有开关，不在本次改动。

## 架构

工作区读写走独立链路，不复用 `noteStore` / `get_note` / `save_note`。

```
Sidebar.FileTree
  → fileStore.openFile(relativePath)
      → 文本: read_workspace_file → FileEditor (Monaco)
      → 图片: 解析绝对路径 → ImagePreview
      → 其它: ExternalFileCard → open_vault_resource
  → Cmd/Ctrl+S: write_workspace_file
```

### 新前端单元

| 单元 | 职责 |
|------|------|
| `fileStore` | 树节点缓存、当前路径、打开内容、脏状态、保存中/失败 |
| `FileTree` | 替换侧栏 FILES，展开时请求一层子项 |
| `FileWorkspace` | 替换 `Editor` + `WorkspaceHome`，按类型分流 |
| `FileEditor` | 封装 Monaco，只处理文本 |
| `ImagePreview` | 图片预览 |
| `ExternalFileCard` | 元信息 + 外部打开 |

`App.tsx`：`view === "workspace"` 渲染 `FileWorkspace`，不再渲染 `Editor`。

### 新 Rust 命令

路径一律相对 Vault 根（`notes_dir`）。解析后必须仍落在 Vault 内；含 `..` 或逃出根目录则拒绝。

| 命令 | 行为 |
|------|------|
| `list_workspace_dir(path?)` | 列出一层子项：`name`、`relativePath`、`kind: file \| dir`、`size`、`modified`。`path` 为空或 `"."` 表示根。 |
| `read_workspace_file(path)` | 返回 UTF-8 文本。文件不存在、是目录、大于 2MB、或非合法 UTF-8 → 错误。 |
| `write_workspace_file(path, content)` | 只覆盖**已存在的普通文件**。不创建新文件，不写目录。 |

外部打开复用已有 `open_vault_resource`。图片预览：用与 `read_workspace_file` 相同的路径校验得到 Vault 内绝对路径，前端 `convertFileSrc` 显示；不新开自定义协议。磁盘上文件已消失时，读/写都失败，编辑器内容与脏标记保留。

Monaco 主题跟随应用亮/暗色；语言 ID 由扩展名映射到 Monaco 内置语言，未识别则 `plaintext`。

命令挂在独立模块（例如 `src-tauri/src/commands/workspace_fs.rs`），不要塞进 `commands/notes/`。

### 路径与安全

- 前端只传相对路径（使用 `/`）。
- Rust 做 canonicalize / 前缀校验，拒绝绝对路径和 `..`。
- 写操作禁止路径穿越、禁止写到 Vault 外。

## 错误处理

| 情况 | UI |
|------|-----|
| 列目录失败 | 树区域白话错误 + 重试 |
| 读文件失败 | 主区白话错误 + 重试；不进入 Monaco |
| 超大 / 非 UTF-8 | `ExternalFileCard` + 原因 |
| 保存失败 | 保持脏标记与缓冲；「保存失败，点击重试」 |
| 外部打开失败 | 卡片内显示原因，仍留在卡片视图 |
| 路径非法 | Rust 拒绝；前端当普通失败 |

## 测试

- Rust：`..` 与绝对路径被拒；合法相对路径可读；非 UTF-8 / >2MB 不能走 `read_workspace_file`；`write` 不创建新文件、不覆盖目录。
- 前端：扩展名分流（文本 / 图片 / 外部）；保存成功清脏、失败保留脏。
- 手验：改 `.md` 并保存；点 PDF 用系统应用打开；展开含 `node_modules` 的目录不卡死。

## 清理范围（工作区查看链）

第一版从工作区停用并拆除入口：

- 侧栏：`buildTree`、`NoteItem`、`TagFilterBar`、笔记/文件夹右键菜单（仅工作区 FILES 使用的那些）
- 主区：`Editor`、`WorkspaceHome` 不再被 `App.tsx` 挂载
- 工作区不再调用 `openNote` / `showWorkspaceHome`

第一版不删除：

- `noteStore` 与笔记 IPC（Agent / Gallery / 项目仍可能调用）
- BlockNote npm 依赖
- `src-tauri` 笔记 CRUD
- Gallery 笔记卡片、Agent 笔记操作卡片

## 第一版不做

- 多标签
- 文件新建 / 删除 / 重命名 / 拖拽移动
- Markdown 预览分栏或所见即所得
- 工作区内的笔记标签筛选、双链、图谱、笔记全文搜索
- 拆除 Agent / Gallery / 项目对笔记后端的依赖
- 卸载 BlockNote

## 非目标

这不是全量 UI 重写，也不把 Trilobite 做成 IDE。只替换工作区的「看笔记」为「看工作区文件」。
