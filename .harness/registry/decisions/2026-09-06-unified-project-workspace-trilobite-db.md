# ADR：统一工作空间与项目 1:1 关系并建立全局独立 trilobite.db 数据层

- 日期：2026-09-06
- 状态：Implemented
- 分支：`feat/unified-project-agile`

## 背景

在历史 InkNote 架构中，存在双层割裂：
1. 磁盘上存在 Vault（笔记库目录），由 `vaults.json` 记录；
2. 每个 Vault 目录下建有 `.inknote/projects.db`，且支持在一个 Vault 下创建多个长篇小说 Project；
3. 用户在左下角切换 Vault，又在页面内部切换 Project，概念严重重叠打架。

进一步地，Trilobite 北极星定位为“持续感知、主动探索、可自我版本化进化的通用智能体”，未来以源码方式安装部署，智能体自身可优化修改自身源码。这带来了更深层次的架构要求：
- **工程纯净度**：用户导入纳管的外部代码仓库不能被写入 `.inknote/` 等私有二进制 SQLite 文件。
- **状态与源码隔离**：智能体自我修改自身源码若触发 Git 回退（`git checkout` / `git reset`），绝不能把敏捷需求、看板进度与探索记忆一同回退冲刷掉。
- **多项目检索性能**：如果按 1 Space = 1 Project 分散存放 SQLite，主界面列出项目时必须跨磁盘多次打开 SQLite 连接，容易引发 I/O 阻塞与句柄泄漏。

## 决策

### 1. 1 Space = 1 Project（空间即项目）
- 一个物理目录就是一个项目，不存在“无目录的项目”，也不存在“不属于项目的 Vault”。
- 新建项目必须指定工作空间物理路径；打开本地已有文件夹即可直接纳管为项目。
- 切换项目即直接热切换当前活跃工作空间，刷新文件树与 Agent 上下文。

### 2. 统一全局数据库 `trilobite.db`
- 将所有项目元数据、敏捷需求、看板任务、参考材料及白板统一收敛到桌面应用全局数据目录：
  `app_data_dir/trilobite.db`（例如 macOS 下 `~/Library/Application Support/com.inknote.desktop/trilobite.db`）。
- 彻底废除 `vaults.json`，`projects` 表扩展 `path TEXT` 与 `is_active INTEGER`，直接作为工作空间和项目的单一事实来源（Single Source of Truth）。
- 外部用户代码仓库 100% 保持纯净代码，零二进制 SQLite 污染。
- 智能体自身源码与工作状态物理隔离，即便 Git 工作区整体回退或代际切换，敏捷需求与任务状态绝对安全。

### 3. 冷启动无损平滑迁移
- 在 `AppState::init()` 中执行 `auto_migrate_legacy_data()`：
  1. 自动检查并读取旧 `vaults.json` 中的历史工作空间；
  2. 自动检查各目录下旧 `.inknote/projects.db`，平滑将已有项目、需求、任务与白板转入全局 `trilobite.db`；
  3. 保障用户资产零丢失。

### 4. 前端交互与命令对齐
- 前端 `ProjectSummary` 增加 `path`, `workspaceId`, `isActive`；
- 后端提供 `open_project_workspace` 命令支持直接选择本地文件夹打开项目；
- 项目中心提供“打开本地项目”快捷操作与系统原生文件夹选择；
- 点击项目卡片直接通过 `api.switchVault` 触发活跃空间热切换与全站事件广播。

## 影响与收益

- **认知负荷减半**：用户不再纠结“Vault 还是 Project”，一个项目就是一个工作区。
- **架构健壮性**：`list_projects` 与 `list_vaults` 统一为单条毫秒级 SQL 查询，彻底消除并发多库连接竞争。
- **自进化就绪**：源码目录与状态持久化完全解耦，为后续 Generation 1 自主探索与代际 Git 分支回退扫清障碍。
