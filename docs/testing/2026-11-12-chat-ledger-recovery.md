# 2026-11-12 主 Agent 输入框与运行库恢复

## 已确认的故障

- 主 Agent 输入框无法获得焦点、无法输入；截图显示引擎未启动。
- 开发实例数据根为 `/Users/wuguirong/.trilobite-dev`。sidecar 在 `ChatRunStore._connect()` 执行 WAL 初始化时反复报 `sqlite3.DatabaseError: file is not a database` 并退出。
- `trilobite-chat/runs.db` 原文件为 1,060,245,504 字节，文件起始为 B-tree 索引页字节，不是 SQLite 文件头。覆盖/损坏的来源尚未查明。
- UI 将引擎就绪与 textarea 的 disabled 绑定，导致后台故障扩大为不能编辑草稿。

## 已实施的前端修复

`4064d7cd`，0.4.73 → 0.4.74：三处 textarea 离线或缺凭据时仍可编辑，发送仍校验；基础就绪状态不等待可选模型能力查询；离线每三秒重新检查，旧请求响应不能覆盖新状态。27 项定向回归、TypeScript、UI 生产构建和版本检查通过。首次命令额外运行了原有 1074 项前端测试，均通过；新测试最初因 jsdom 环境缺少 API 未收集，补齐 mock 后七项新回归均通过。

## 用户授权与数据恢复

用户在确认恢复候选并不能保证无损后，于本聊天明确回复“恢复吧”，授权备份、替换恢复库和重启引擎。

离线检查确认原库无进程占用，安装时间 2026-11-12 12:28:45（Asia/Shanghai）。持久备份目录：

`/Users/wuguirong/.trilobite-dev/backups/input-repair-20261112-122845/`

- `runs-original-corrupt.db`：损坏原件的完整副本，已与原件校验 SHA-256 一致。
- `runs-recovered-before-start.db`：恢复库在启动前的快照。
- `installation.json`：安装时间、路径与校验值。
- `recovery-report.json` 和 `README.md`：恢复方法、计数和局限。

原件 SHA-256：`49c75d7388edfe3ff48a6a3a58305f891b3472a9ca687a413bd91eaa50a0a687`

恢复库安装前 SHA-256：`f673508ef34329e3d6f4bff8edcc58981eb44e0b41640978a3ea6420d3b4d9b0`

在临时副本中利用既有 2026-10-23 备份的首个 schema 页引导恢复，从未归属记录找回额外 schema 行后重建 schema，再用 SQLite `.recover --ignore-freelist` 导出并导入新库。完整 `PRAGMA integrity_check` 返回 `ok`，恢复 50 个业务/系统表及 `lost_and_found`，包括 1,670 条运行和 4,836,309 条事件。

13,619 条记录仍保存在 `lost_and_found`，未自动并入业务表；这些可能含旧/删除记录及索引碎片。结构完整性不证明业务记录完整或无损，不自动重放未知工具动作。272 份独立对话 JSON 文件保留。

恢复前读取目标为 paused、欲望状态为 paused（用户停止）。未主动启用或继续这些目标。启动沿原应用入口和既有权限边界。

## 原生恢复验证

0.4.74 debug 宿主已编译完成并启动，原 no-watch Vite 服务在 31420。应用读取已有凭据时系统启动 SecurityAgent；计算机工具禁止访问 `com.apple.SecurityAgent`，已请求用户在系统对话框确认，未绕过凭据边界。引擎健康与原生输入验证待该环节完成。
