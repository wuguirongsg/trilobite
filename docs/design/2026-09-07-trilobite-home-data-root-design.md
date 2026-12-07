# Trilobite 全局数据根迁移

- **状态**：implemented（与代码同步）
- **日期**：2026-09-07
- **前提**：1 Space = 1 Project；`trilobite.db` 已从工作区 `.inknote/projects.db` 迁出

## 目标

源码安装、编译、运行是主发布形态。用户工程目录和工作区 Git 树里不得再出现 `.inknote/` 或其它 Trilobite 私有状态。图谱库（LadybugDB）退役，不迁、不兼容。

## 唯一数据根

```text
~/.trilobite/
  trilobite.db
  config.json
  runtime-catalog/     components/
  materials/{project_id}/
  trilobite-autonomy/
  projects/{project_id}/
    retrieval/     databases/  history/  assets/
    scratch/       memory/     traces/   skills/
    video-scripts/ annotations/
    onboarding-guide-initialized
```

解析顺序：

1. `TRILOBITE_DATA_DIR`（测试 / 评测沙箱）
2. `$HOME/.trilobite`（Windows 为 `%USERPROFILE%\.trilobite`）
3. 若 2 尚无 `trilobite.db`，而 Tauri `app_data_dir`（`~/Library/Application Support/com.trilobite.agent` 等）已有，则把该目录内容吸收进 `~/.trilobite`，并留下迁移标记，之后只认 `~/.trilobite`

`TLB_APP_DATA_DIR` 注入值改为上述根；另注入 `TLB_PROJECT_ID`。

禁止在用户工作区创建 `.trilobite/`。

## 工作区 `.inknote` 一次性吸收

打开项目时，若存在 `{vault}/.inknote/` 且尚未标记完成：

| 旧路径 | 新路径 |
|--------|--------|
| `assets/` | `projects/{id}/assets/` |
| `agent-scratch/` | `projects/{id}/scratch/` |
| `agent-history/` | `projects/{id}/history/` |
| `databases/` + `databases.json` | `projects/{id}/databases/` |
| `search-index/` | 不搬（旧 Markdown 派生索引；按当前工作区重建） |
| `skills/` | `projects/{id}/skills/` |
| `video-scripts/` | `projects/{id}/video-scripts/` |
| `annotations/` | `projects/{id}/annotations/` |
| `onboarding-guide-initialized` | `projects/{id}/onboarding-guide-initialized` |
| `projects.db` | 不搬（已由 trilobite.db 导入） |

完成后尽量删除工作区 `.inknote/`。读取仍回退旧路径，避免历史 Markdown `![](.inknote/assets/...)` 在应用内断裂。新写入只进 `~/.trilobite`，逻辑前缀与数据根保持一致：`.trilobite/assets/`、`.trilobite/agent-scratch/`、`.trilobite/video-scripts/`、`.trilobite/materials/`；旧 `.inknote/` 前缀只作历史引用读取兼容保留，不再写入。

嵌入工作区文档、且用户希望进 Git 的配图，应走普通 `write_file` 相对路径（后续增强，本次不改 Agent 写文档策略）。

## 图谱

下线工具包 `graph`、默认预加载和 GraphStore 落盘。HTTP `/graph/*` 返回空结果。源码可暂留，不再创建 `graphdb`。

## 工作区检索投影

全文与语义索引均是可重建投影，不属于用户工作区的权威数据：

- Tantivy 全文索引：`projects/{id}/retrieval/lexical-v1/`
- LanceDB 文档语义索引：`projects/{id}/retrieval/vector-v2/`
- 全文索引覆盖 Markdown、常见源码与文本配置；文档语义索引仅覆盖 Markdown/纯文本/RST/AsciiDoc/Org/LaTeX 及可提取文本的 PDF/DOCX/PPTX
- 源码、配置、表格、日志与生成物不进入通用文本 embedding；未来代码语义检索需要独立代码模型与符号/AST 分块
- 跳过隐藏目录、依赖/构建目录、`.env*`、符号链接、超大文件和非 UTF-8 文本
- 应用内写入即时增量更新；全文搜索时同步外部增删改，文档语义索引后台分批同步、逐批保存 manifest，查询只使用当前可用投影而不等待全量构建
- 搜索结果统一使用工作区相对路径，并由通用文件编辑器打开

## 非目标

- 不重命名 `tlb_agent` 包与 `TLB_*` 环境变量
- 不把 Chromium / 本地模型放进源码树（仍在 `~/.trilobite`）
- 不为每个 Git worktree 复制用户状态；代际评测用 `TRILOBITE_DATA_DIR`
