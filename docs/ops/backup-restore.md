# 数据根备份与恢复

Trilobite 的数据根（`~/.trilobite-dev`）里有一部分数据是**不可再生**的：对话记录、
记忆层、主数据库、项目资产与数据库、配置与技能。这些一旦损坏或被误删无法重建，
因此单独做了备份，产物放在数据根**之外**。

## 一、备份什么

| 纳入备份 | 体积（约） | 说明 |
|---|---|---|
| `conversations/` | 266 M | 历史对话与思考过程，唯一副本 |
| `memory/` | 96 M | `memory.md`、日归档、`events.db`、向量索引 |
| `trilobite.db` | 3.1 M | 项目、需求、任务、材料、白板 |
| `projects/*/{databases,history,assets,skills,databases.json}` | 约 6 M | 用户资产、项目数据库与历史 |
| `config.json`、`self-guidance.md`、`trusted-roots.json`、`zim-library.json` | <100 K | 配置与长期指导 |
| `mcp/` | 76 K | MCP 服务配置与授权记录 |
| `snn-learning/`、`trilobite-companion/`、`companion-variants/`、`voice/` | 约 51 M | 技能、伙伴与语音配置 |

排除（可重装或可重建）：

- `browser-cef/`、`voice-engine/`、`components/`、`visible-browser/`：运行时二进制
- `cache/`、`logs/`、`tmp/`、`builds/`：缓存与产物
- `trilobite-chat/`：运行事件账本
- `projects/*/retrieval/`：检索索引，可从原始内容重建
- `projects/*/scratch/`：临时草稿区

## 二、怎么备份

```bash
# 正常备份（本地 + iCloud）
scripts/trilobite-backup.sh

# 只做本地，不同步 iCloud
scripts/trilobite-backup.sh --no-cloud

# 只统计不写盘
scripts/trilobite-backup.sh --dry-run
```

自动执行由 launchd 承担，配置见 `scripts/com.trilobite.backup.plist`，
默认每日 03:30 跑一次（`RunAtLoad` 为 false，登录时不补跑，避免与应用启动抢 IO）。

安装：

```bash
cp scripts/com.trilobite.backup.plist ~/Library/LaunchAgents/
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.trilobite.backup.plist 2>/dev/null
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.trilobite.backup.plist
launchctl print gui/$(id -u)/com.trilobite.backup | head -20
```

> launchd 配置里写的是脚本的绝对路径。如果移动了源码目录，需要同步修改 plist。

## 三、产物与保留策略

```
~/TrilobiteBackups/
├── daily/trilobite-YYYY-MM-DD.tar.gz     # 保留 7 份
├── weekly/trilobite-YYYY-MM-DD.tar.gz    # 每周日的额外留档，保留 4 份
├── manifest-YYYY-MM-DD.json              # sha256 / 体积 / 失败项
└── logs/backup.log
```

iCloud 副本：`~/Library/Mobile Documents/com~apple~CloudDocs/TrilobiteBackups/`，
只保留最近 3 份（免费额度只有 5 G）。

单份压缩后约 **132 MB**，正常日备占用不到 1 G。

## 四、为什么数据库必须用 `.backup`

SQLite 在 WAL 模式下，直接 `cp` 数据库文件可能拿到「主文件已更新、WAL 还没合并」
的不一致状态，这正是历史上库损坏最可能的来源。因此脚本对每个库执行：

```bash
sqlite3 "$src" ".backup '$dst'"          # 在线一致快照
sqlite3 "$dst" "PRAGMA integrity_check;" # 备份本身也要可校验
```

每份备份都会跑一次 `integrity_check`，结果不是 `ok` 就记为失败（退出码 1）。

## 五、怎么恢复

恢复脚本**不直接写回数据根**：先解到临时目录，校验通过后再人工替换，
避免一次误操作覆盖现有数据。

```bash
# 1. 解包 + 校验（会比对同目录 manifest 里的 sha256）
scripts/trilobite-restore.sh \
  ~/TrilobiteBackups/daily/trilobite-2026-11-12.tar.gz \
  /tmp/trilobite-restore-test

# 2. 看输出里的 integrity_check、表数量、需求/任务数、事件数是否合理

# 3. 确认后停掉 Trilobite 应用，再替换（示例，按需调整）
#    mv ~/.trilobite-dev ~/.trilobite-dev.broken
#    mv /tmp/trilobite-restore-test ~/.trilobite-dev

# 4. 启动应用确认
```

恢复演练已在 2026-11-12 实际执行过一次：sha256 校验通过，两个库
`integrity_check` 均为 `ok`，对话文件 272/272、`trilobite.db` 表数量 18/18 与原库一致。

## 六、注意事项

- **同盘备份防不了整盘故障**：`~/TrilobiteBackups` 与数据根在同一块盘上，只能防误删、
  库损坏、升级翻车。真正异地要靠 iCloud 那份或外接磁盘。
- **iCloud 免费额度 5 G**：单份 132 MB、保留 3 份约 400 MB，长期留意用量。
- 备份在应用运行时进行：`conversations/*.json` 采用「临时文件 + rename」写入，
  单文件不一致风险低；SQLite 走 `.backup`，不受并发写影响。
- `memory/conversations-v1/lancedb`、`memory/events-v1/lancedb` 是向量索引，虽然
  字节级复制可能不是事务一致的，但索引可重建，恢复后若异常可重建而不影响原始数据。
