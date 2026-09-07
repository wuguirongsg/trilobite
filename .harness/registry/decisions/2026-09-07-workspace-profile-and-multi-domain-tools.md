# ADR：项目工具与工作空间物理融合与多形态动作决策流

- 日期：2026-09-07
- 状态：Implemented
- 分支：`feat/unified-project-agile`

## 背景

原有项目管理工具集仅围绕 SQLite 敏捷数据（需求、任务、材料、白板）操作，存在两大结构性缺陷：
1. **脱离物理工作空间**：智能体只拿到 `project_id` 和 `project_title`，无法获知项目实际对应的本地文件根目录，无法了解目录下的文件结构与形态；
2. **沿用长篇小说单一心智**：保留大量小说写作概念（如 `chapter_id`、章节文稿），未能支持现代工程项目的多样性——现实中的项目既可能是代码仓库（Codebase），也可能是书籍或文稿写作（Writing），还可能是业务数据表格文件（Data Analytics）。
3. **缺少自主分类决策流水线**：智能体在获取项目信息后，不知道下一步是应该深入源码修改、还是分析文稿创作、亦或是查看数据文件进行分析推演。

## 决策

### 1. 物理工作空间形态探测（Workspace Profile）
- 在 Rust Host 端实现轻量即时探测函数 `inspect_workspace_profile(path)`：
  - 自动提取根目录绝对路径 `rootPath`、顶级文件与目录结构 `topStructure`；
  - 自动检测特征标志（Indicators）：
    - 代码指标（Code）：`package.json`, `Cargo.toml`, `pyproject.toml`, `go.mod`, `tsconfig.json`, `src/` 等；
    - 写作指标（Writing）：`SUMMARY.md`, `README.md`, `chapters/`, `drafts/`, 大量 `.md` / `.txt`；
    - 数据指标（Data）：`*.csv`, `*.xlsx`, `*.parquet`, `*.jsonl`, `*.sqlite`, `data/` 目录；
  - 综合分类判定 `workspaceType`: `code` | `writing` | `data` | `hybrid` | `general`；
  - 提取核心文件列表 `keyFiles`。
- 将 `workspace_profile` 随 `ProjectDetail` 和 `/projects/:project_id/snapshot` 直接返回给 Sidecar 与前端 UI。

### 2. Sidecar 项目工具升级
- **新增工具 `get_project_workspace_summary`**：
  提供物理工作空间结构、特征指标、项目形态与下一步行动指南；
- **增强 `get_project_map`**：
  在输出中直接包含 `workspaceProfile` 模块；
- **清理工具描述与旧写作依赖**：
  彻底去除工具中的旧小说特定词汇，通用化为面向代码、文稿与数据的敏捷工程工具。

### 3. 智能体系统提示词重构（场景 P：项目工作空间协同）
- 在 `sidecar/inknote_agent/agents/research_agent.py` 中制定三步决策流水线：
  1. **工作空间感知与诊断**：优先调用 `get_project_workspace_summary` 确定 `workspace_type` 与物理目录全貌；
  2. **分类决策专业操作**：
     - **代码工程（code）**：`search_files`/`read_file` 阅读配置与核心源码 → `edit_file`/`write_file` 实施修改并保证测试 → `create_project_tasks` 记录任务并标记 `review`；
     - **文稿写作（writing）**：读取文稿目录、章节大纲与参考材料 → `write_file`/`edit_file` 撰写、润色文稿 → `add_project_requirements` 规划交付；
     - **数据分析（data）**：定位数据文件（CSV/Excel/Parquet） → 查看表头字段与数据样本 → 统计分析业务指标，将分析报告写入工作区 Markdown 交付物；
  3. **敏捷与文件闭环**：物理文件操作与敏捷需求/任务相互印证，闭环推进。

### 4. 运行时上下文注入与前端展示
- `_build_context_message` 自动提取并注入 `workspace_path`、`workspace_type` 与动作指引；
- 前端 `AgentPanel` 与 `ProjectsPage` 顶栏实时呈现项目形态标识徽章与物理路径。

## 影响与收益

- 智能体获得清晰的工作空间物理感知力，彻底告别盲目猜想；
- 具备跨代码工程、文稿写作、数据分析三大领域的通用执行决策能力；
- 强化了物理文件变更与敏捷看板推进的一体化协同。
