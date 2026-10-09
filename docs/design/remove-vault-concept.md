# 移除 vault 概念：以「项目路径空间」为唯一权威

## 背景
vault 是 InkNote 迁移遗留概念，与当前「项目」模型重复。REQ-62 已把工作区权威交给「对话绑定项目」，
但 host 仍保留 `ActiveVault`（实为"当前活跃项目"）并用它做绑定校验与路径解析：
活跃项目一旦被切换，其他项目对话的全部项目作用域写入即 403 `vault_mismatch`（16 个端点）。

## 目标语义（替换规则）
| 概念 | 现状 | 目标 |
|---|---|---|
| 工作区根 vault.root | 当前活跃项目路径 | **绑定项目路径**；无绑定回落活跃项目 |
| 绑定校验 | `binding.vault_id == state.vault.id` | `binding.project_id == 请求 project_id` 且项目存在 |
| 权限根 | vaults/notes_dir | **已添加项目路径集合 + 数据根** |
| 实体与入口 | ActiveVault / vaults.json / commands/vault.rs / 设置「Vault 仓库」/ VaultSwitcher | 全部删除；项目为唯一实体 |
| 对话绑定 | binding.vault_id 由"绑定时活跃项目"写入 | 不再写 vault_id（列保留，停止使用） |

## 落点清单（grep 计数）
Rust（约 20 文件，~300 处）
- `state.rs`(25)：ActiveVault / `vault` 字段 / `vaults_config_path` / 初始化 → 收敛为工作区根解析
- `host_projects.rs`(16)：`require_bound_project` 校验；`resolve_vault_path`(775) ← `read_material_text`(696)
- `commands/vault.rs`(41)、`vault.rs`(10)：vault 命令与 VaultEntry/VaultsConfig → 删除
- `commands/notes/resources.rs`(42)、`assets.rs`(29)、`search.rs`(1)：vault.root → 解析根
- `data_dir.rs`(24)：`migrate_vault_inknote`、受信根派生
- `commands/projects.rs`(22)：活跃项目读写 → 工作区唯一来源
- `onboarding.rs`(32)：`empty_vault` 判定 → 按项目
- `app_control.rs`(9)：上报 id/root/workspace_path
- `commands/git.rs`(17)、`workspace_fs.rs`(7)、`sidecar.rs`(5)、`lib.rs`(13)、`project_delegation.rs`(14)、`conv_history.rs`(13)

前端（约 25 文件，~200 处）
- `components/settings/SettingsVaultTab.tsx`(35) → 删除该设置页
- `components/sidebar/VaultSwitcher.tsx`(26) → 改为项目切换
- `lib/tauri.ts`(13)、`components/ProjectsPage.tsx`(11)、`lib/projectConversation.ts`(9)、`ResourceBrowser.tsx`(9)、`stores/projectAgentStore.ts`(3) 等 → 调用点迁移到项目 API

sidecar（~765 处）
- 以 `vault_root` / `vault_path` / `VAULT` 命名为主，语义即"工作区根" → 重命名为 `project_root` / `workspace_root`（纯重命名）

## 阶段
- **S1（本次核心）**：host 行为收敛（修 403）+ 权限根 / sidecar 根切换
- **S2**：删除 vault 实体与入口（命令、设置页、vaults.json）
- **S3**：命名清理与全量回归

## 验收标准
1. 活跃项目为 TuiCode、本对话绑定 Trilobite 时：dev-log / 需求 / 任务写入成功（不再 403）
2. 文件工具相对路径落在绑定项目仓库；已添加项目路径可访问
3. `cargo check` / `cargo test`、`tsc --noEmit`、`vitest`、`npm run build` 全绿
4. 未绑定对话仍可对已添加项目路径操作

## 回退
每阶段一次提交；回退点 = 阶段起点 commit。

## S2 完成（删除实体与入口）

**删除**：`src-tauri/src/vault.rs`、`src-tauri/src/commands/vault.rs`（list_vaults / add_vault / switch_vault / remove_vault / get_active_vault）及其在 lib.rs 的注册；前端 `components/settings/SettingsVaultTab.tsx` 与设置页「Vault 仓库」标签。

**替换**：
- `VaultEntry` → `commands::projects::ProjectRef`；`vault_id_from_path` → `project_id_from_path`（哈希算法不变，既有项目 id 不漂移）
- `switch_vault` → `commands::projects::set_active_project`（前端 `switchVault` → `setActiveProject`）
- `list_vaults` / `add_vault` → `list_projects` / `create_project`；`remove_vault` → `delete_project`
- `VaultSwitcher` → `ProjectSwitcher`（REQ-63 起它切换的本就是「对话绑定项目」）
- `vaults.json` 仅保留冷启动迁移兼容（`LegacyVaultsConfig`）

**顺带修复**：`delete_material` 原按「当前活跃工作区根」拼 `.inknote/materials/...` 删除，改为按材料所属项目路径解析 + 路径逃逸防护。

**遗留（S3）**：sidecar 与前端内部 `vault_*` 命名、i18n 键（`settings.vault.*` / `sidebar.switch_vault` / `settings.tabs.vault`）；材料 `ref_path`（`.inknote/materials/<项目id>/…`）与实际写入位置（`<数据根>/materials/<项目id>/…`）不一致 —— 删除时并未真正回收文件；因文件名含内容哈希、可能被多条材料共享，回收前需做引用检查，故本次未改，留作独立事项。

**验证**：cargo check 通过；cargo test 114 通过；tsc 0 错误；vitest 367 通过；ui 生产构建成功。

## S3（前端可见部分已完成，sidecar 内部命名待定）

**已完成**：i18n 键去 vault 化（`sidebar.switch_vault` → `switch_project`、`loading_vault` → `loading_project`、`add_vault_short` → `add_project_short`、`settings.vault.*` → `settings.project.*`、删除已无用的 `settings.tabs.vault`），zh-CN 与 en-US 同位更新；`ProjectSwitcher` 默认名 "New Vault" → "New Project"；删除已无引用的 `types.ts::VaultInfo`。tsc 0 错误、vitest 367 通过。

**待定（需先定边界）**：sidecar 里三个名字**不是局部变量**，改名属于协议/配置迁移而非纯重命名：
1. `vault_path` —— host↔sidecar 的请求字段（`/workspace/activate` 等），改名要 host 同步 + 兼容别名；
2. `tlb_vault_path` —— 持久化设置项（AgentSettings），改名要读兼容/迁移；
3. `save_local_image_to_vault` —— 模型可见的工具名，改名影响工具 schema 与提示词。
其余约 700 处多为内部标识符（`vault_root` / `_vault_path` / `process_vault_root` / `fallback_vault` / `vaults_cfg` …），纯改名可行但无行为收益。

**sidecar 回归基线**（本次未改动 sidecar 任何文件，故为既有状态）：`sidecar/.venv/bin/python -m pytest tests -q --ignore=tests/test_sidecar_process_lifecycle.py` = 1141 passed / 2 failed / 9 skipped（2 项失败为进程组清理与 vision 重定向，属既有环境相关）。`tests/test_sidecar_process_lifecycle.py` 需在仓库根运行（`from sidecar.main import ...`），否则收集报错。
