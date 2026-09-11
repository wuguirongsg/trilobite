# 旧笔记代码清理审计

日期：2026-09-08  
状态：第一批与第二批迁移均已完成——前端已迁移到工作区文件语义，Note 后端命令、`noteStore`、`types.ts` Note 类型、sidecar note 工具与 `trilobite-legacy` crate 均已移除；vault 句柄现为纯路径

## 2026-09-08 实施结果

- 已删除生产入口不可达的 BlockNote 编辑器、手写/批注、旧右栏、旧笔记树、退役笔记图谱及其专用测试与样式。
- 已删除 chart、map、excalidraw 三个旧 BlockNote 插件包，并清理 Vite、TypeScript、Vitest 与 pnpm workspace 配置。
- 已移除 33 个直接前端依赖；保留项目白板使用的 X6、聊天/设置使用的 Mermaid、D2、marked，以及当前文件工作区使用的 Monaco。
- Mermaid/D2 渲染器、聊天笔记引用树和知识库网页预览已拆到中性模块，避免为复用少量能力保留整棵旧编辑器依赖树。
- 当前批次共删除约 4.7 万行（含锁文件变化），生产构建通过，17 个测试文件的 85 项测试通过。
- 快速录入、PlanCard、聊天引用、项目 note id、Trash 及后端 Note CRUD 已按第二批迁移到工作区文件语义；Note 后端命令与 `noteStore` 已删除。

## 结论

旧笔记域已经分成两部分：

1. **可直接删除的生产不可达代码**：BlockNote 编辑器、手写画布、旧右栏/笔记图谱、旧笔记列表组件，以及只服务这些模块的依赖。
2. **仍被当前流程调用的兼容层**：笔记 CRUD、快速录入、项目中的笔记关联、聊天 `@笔记`、PlanCard 落盘、资源/文档预览。它们不能随第一批一起删除，必须先迁移到工作区文件语义或拆出通用能力。

因此不应直接删除整个 `commands/notes`、`inknote-core` 或 `inknote-storage`。

## 证据

- 当前主应用的 workspace 分支只挂载 `FileWorkspace`，文本文件由 Monaco `FileEditor` 打开。
- 从 `ui/src/main.tsx` 与 `ui/src/quick-capture-main.tsx` 做静态 import/dynamic-import 可达性扫描：244 个非测试 TS/TSX 文件中，105 个生产入口不可达。
- 以旧 `components/Editor.tsx` 为根的孤岛有 71 个文件、约 14,292 行。
- 再合并 `RightPanel`、`NewNoteTypeDialog`、旧内嵌 `QuickCapture`、旧 `NoteItem`/`NoteContextMenu` 子树，共 89 个互相引用但生产入口不可达的文件、约 18,423 行。
- `create_handwriting_note` 不在 `ALWAYS_ON_EXTRA` 或任何 `PACK_CATALOG` 工具包内；只有 `tools/__init__.py` 导出它。对应 `/draft/handwriting` 也只有这条旧链路调用。
- 旧知识图谱 `/graph/extract` 已固定返回“知识图谱已下线”，`/graph/note/...` 固定返回空结果；旧 UI 图谱只挂在不可达的 `RightPanel` 下。
- `note_operations` 的创建端点没有当前 UI/Agent 生产者；UI 仅保留历史消息中 operation id 的卡片渲染。

## 第一批：低风险直接清理

### A. 旧富文本与手写 UI 岛

删除生产不可达的旧根及其专用子树：

- `ui/src/components/Editor.tsx`
- `ui/src/components/editor/`
- `ui/src/components/annotation/` 与 `AnnotationLayer.tsx`
- `ui/src/components/WorkspaceHome.tsx`
- `ui/src/components/RightPanel.tsx`
- `ui/src/components/HistoryTab.tsx`、`NoteBlockViewer.tsx`、`NoteGitHistoryPanel.tsx`
- `ui/src/components/KnowledgeGraph*.tsx`、`LinkGraphTab.tsx`
- `ui/src/components/NewNoteTypeDialog.tsx`
- `ui/src/components/QuickCapture.tsx`（不是仍在使用的 `QuickCaptureWindow.tsx`）
- 已不可达的旧 sidebar note item/context menu，以及只被上述子树引用的 editor/annotation helpers 和测试

删除后同步清理 `App.css` 中 BlockNote、handwriting、annotation 专用样式，以及 `uiStore`/菜单中只操作旧 editor/right panel 的状态和动作。

### B. 专用前端依赖

在删除 A 后按实际 import 复核并移除：

- `@blocknote/code-block`
- `@blocknote/core`
- `@blocknote/mantine`
- `@blocknote/react`
- `@antv/g6`（只服务已退役笔记图谱；不要删除项目白板使用的 `@antv/x6*`）
- `perfect-freehand`
- `docx-preview`
- `katex`
- `turndown`、`turndown-plugin-gfm`、`@types/turndown`
- `@mantine/hooks`、`@floating-ui/react`

`@mantine/core/styles.css` 已随 BlockNote 一起移除。`mermaid`、`marked`、D2、Monaco、X6 等仍被聊天 Markdown、设置页、文件工作区或项目白板使用，不能按“旧编辑器依赖”一并删除。

### C. Agent 手写生成链

删除：

- `sidecar/inknote_agent/tools/handwriting.py`
- `tools/__init__.py` 中的导出
- `host_client.save_handwriting_note`
- `src-tauri/src/commands/notes/agent_draft.rs`
- Host API `/draft/handwriting`
- 前端 tool meta/i18n 中 `create_handwriting_note` 文案
- 仅供该链路使用的 handwriting icon resource

该工具当前没有被 Agent 注册，删除不会缩减真实可用工具面，反而避免 Python 包初始化时加载 1,885 行无效实现。

### D. 已退役知识图谱空壳

删除旧图谱 UI 后，可继续删除：

- Sidecar 的 retired graph HTTP routes/response models
- `tools/graph_tools.py` 及 registry 中未使用的 re-export
- `agents/graph_extraction.py`
- `rag/graph_store.py` 及对应测试
- 仅由旧图谱使用的 `ladybug` Python 依赖

这符合既有产品决策：知识图谱未来以内部组件/工具重做，不恢复旧笔记图谱入口。

## 第二批：迁移后再删

以下仍有生产调用，不能直接删除：

| 当前调用 | 现状 | 删除前替代 |
|---|---|---|
| `QuickCaptureWindow -> api.saveNote` | 快速录入仍写隐藏的 `inbox` 笔记 | 改为 workspace `write`，明确新建文件名与目标目录 |
| `PlanCard -> api.saveNote` | 计划卡仍把产物保存成 Note | 改为工作区 Markdown artifact |
| `AgentPanel -> NoteMentionPicker/noteStore` | 聊天仍保留 `@笔记` UI | 改为工作区文件 picker/reference |
| Projects 的 `NoteSelector`/Materials | 任务、结构、材料仍可绑定 note id | 迁移为 workspace-relative file reference，并处理旧数据 |
| App/AppTitleBar 的 `newNote/showWorkspaceHome/routeAppLink` | 菜单和链接仍调用旧 noteStore，workspace 已不展示 Editor | 删除旧菜单动作，内部链接改走 workspace file router |
| Settings Trash | 仍管理旧笔记 trash | 明确保留兼容入口或迁移为文件回收站 |

迁移完成后才能收缩 `noteStore`、`types.ts` 的 Note 类型，以及 Rust 的 CRUD、annotations、encryption、note git history、export、links、trash 等命令。

## 不属于笔记、必须保留或拆出后保留

- `commands/notes/assets.rs` 中被聊天附件、项目 context/material 使用的资源能力。
- `commands/notes/document_preview.rs` 中被项目材料预览使用的能力。
- `commands/notes/resources.rs` 中通用 workspace/vault 资源浏览能力。
- `commands/notes/search.rs` 中当前 `SearchPanel` 使用的 workspace 搜索能力。
- `inknote-core::config`、`inknote-storage::git` 等仍是配置、Git 与应用状态基础，不可整 crate 删除。
- Sidecar `crawler.py` 已被网络情境观察复用，不随旧 ingest/note pipeline 删除。

这些通用能力应先从 `commands/notes` 移到 `workspace/assets/search/preview` 等中性模块，再考虑删除旧 crate。

## 可独立追加的一小批

- 旧 `note_operations` 后台长笔记操作已于 Phase 3 删除（服务、路由、UI 卡片与 scratch 存储）；没有生产创建者，历史消息不再渲染 operation 卡片。
- 文章采集 UI 已删除；`/ingest`、Rust `ingest_url`、`inknote-ingestion`、`inknote-agent` formatter 与 sidecar `ingest_agent` 已于 Phase 3 一并删除；保留被自主网络观察复用的 crawler。

## 推荐执行顺序与验收

1. PR/提交 1：删除第一批 A+B；执行 UI typecheck、unit tests、production build。
2. PR/提交 2：删除第一批 C+D；执行 sidecar tests、Rust tests/check、Sidecar 启动与 `/chat` 冒烟。
3. PR/提交 3：迁移快速录入、PlanCard、聊天引用、项目引用到 workspace-relative file。
4. PR/提交 4：拆出通用 assets/search/preview/resources，最后收缩 notes backend/crates。

每批都验证：workspace 文件打开/保存、聊天发送与附件、项目页、搜索、设置、网络情境观察、Sidecar 重启。不要一次性删除整个旧产品域。

## 2026-09-10 决定：删除语义与旧 `.trash`

- 工作区文件删除采用文件系统语义，不做应用内回收站；误删恢复依赖 Git 提交历史（Git Dashboard / `git_log`）。
- 设置页移除 Note 回收站入口（`SettingsTrashTab` 及 `list_trash`/`restore_from_trash`/`purge_trash_note` 前端调用）；对应 Rust 命令与 `FsStorage` trash 逻辑随 `feat-legacy-note-backend-removal` 一并删除。
- 旧 `.trash` 目录保留为工作区内普通隐藏文件夹：可在文件树中浏览或删除，应用不再专门管理，也不阻塞工作区文件语义。
