# TUI 终端启动器：中断后对账与收口实测（2026-11-01）

状态：implemented（`scripts/tlb-tui` + `sidecar/tlb_agent/tui/launcher.py` 已在 main 上，实测通过）
执行者：B（只读对账 + 留痕），执行时间 2026-11-01 23:20–23:40 CST

## 0 背景

上一轮 A（run `b7fc268a`）在真机取证之后被 `goal_phase_inactive` 中断，期间两次 `edit_file` 被
`goal_project_write_busy` 拒绝、一次 `shell_exec` 报 `database is locked`。因此本轮不以「应已修好」
为前提，全部结论以当前工具输出为准。

## 1 只读事实（原始输出摘要）

| # | 检查项 | 命令 | 实际输出 |
|---|---|---|---|
| 1 | HEAD / 工作区 | `git rev-parse --short HEAD`、`git status --short` | `1d77e68`；status 仅 `?? .commandcode/`（非本目标产物，未 add） |
| 2 | TUI 文件是否入库 | `git ls-files sidecar/tlb_agent/tui scripts/tlb-tui` | 16 个文件全部被跟踪；`git log --oneline -5 -- sidecar/tlb_agent/tui scripts/tlb-tui` 可见 `02971a9`、`aafbb8a`、`b82d1c7`、`277ba9a` |
| 3 | 启动器存在性 | `ls -l scripts/tlb-tui` | `-rwxr-xr-x 919 Nov 1 14:44 scripts/tlb-tui`（薄壳：exec `python -m tlb_agent.tui.launcher`） |
| 4 | 启动器参数 | `./scripts/tlb-tui --help` | exit=0，列出 `--no-reuse / --port / --data-root / --resume / --list-sessions`（另有 `--keep`） |
| 5 | 单测第 1 次 | `sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q` | `83 passed in 4.79s` |
| 6 | 单测第 2 次 | 同上 | `83 passed in 4.71s` |
| 7 | 残留引用 | `grep -n '_pending_tools\|dock: bottom\|noqa' sidecar/tlb_agent/tui/app.py` | 无输出（exit=1） |
| 8 | 独立实例是否清理 | `curl -m 2 http://127.0.0.1:53398/health`；`pgrep -fl tlb-tui-independent-sidecar` | curl exit=7（连接被拒）；pgrep 无输出 → 上轮 53398 实例与 pid 68923 已不在 |
| 9 | 探针目录残留 | `ls -l /tmp/tlb-tui-probe-a/run/` | 仅 `tui-sidecar.log`（0 字节），**无** `tui-sidecar.port` → 端口文件已清 |
| 10 | GUI 实例 | `curl -m 2 http://127.0.0.1:63768/health` | 连接被拒（该端口实例已随 GUI 退出而消失，非本轮操作所致） |
| 11 | 当前 GUI 实例 | `cat <数据根>/run/instance-receipt.json`、`curl http://127.0.0.1:57437/health` | receipt: host_pid=38517、sidecar pid=39079、port=57437；health `{"status":"ok",...}`；`run/sidecar.port`=57437 未被改动 |

## 2 缺配置退出（真机）

```sh
env -u TLB_API_KEY -u TLB_LLM_PROVIDER -u TLB_LLM_MODEL -u TLB_LLM_BASE_URL \
  ./scripts/tlb-tui --no-reuse
```

输出（摘要）：

```
[tlb-tui] 缺少 LLM 配置，独立 sidecar 起不来，因此不启动 TUI。
请先设置下列环境变量（值不要写进仓库或文档）：

  export TLB_LLM_PROVIDER=opencode
  export TLB_LLM_MODEL=<模型名>
  export TLB_LLM_BASE_URL=<OpenAI 兼容 base_url>
  export TLB_API_KEY=<密钥>

使用本地模型、不需要密钥时，TLB_LLM_PROVIDER / TLB_LLM_MODEL / TLB_LLM_BASE_URL
三项齐全即可。
```

`EXIT=3`（非 0），未进入 TUI；随后 `pgrep -fl 'tlb_agent.server|tlb-tui-independent-sidecar'`
无输出，数据根 `run/` 下只有既有 GUI 的 `instance-receipt.json` / `sidecar.port`，未新增独立端口文件。

## 3 60x24 真机界面（tmux capture-pane）

两次独立启动，`tmux new-session -d -s tui60b -x 60 -y 24` +
`./scripts/tlb-tui --no-reuse --data-root /tmp/tlb-tui-probe-b1|b2`：

```
    Trilobite TUI 0.1.0 · http://127.0.0.1:59116（来源 --po
    会话 2b4a45b70d3944d9（新会话）· 输入 /help 查看命令
...
    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 59116
```

第二次（端口 59526）同形。`tmux display -p '#{pane_width}x#{pane_height}'` = `60x24`。
状态字段 `空闲 · 无 run · 端口 <port>` 完整、无省略号，模型名在窄屏被丢弃 —— 与
`2026-10-29-tui-terminal-r2.md` 3.3 节记录的行为一致。

## 4 退出清理（两次）

第一次：

```
[tlb-tui] 清理 sidecar pid 43488：SIGTERM 后 10s 内退出（exit=-15）
[tlb-tui] 仍有残留：pid_alive(43488)=False pgrep=['43764']
```

第二次（把 pgrep 模式用变量拼接，避免调用方 shell 的 cmdline 里出现该字面量）：

```
[tlb-tui] 清理 sidecar pid 44350：SIGTERM 后 10s 内退出（exit=-15）
[tlb-tui] 无孤儿：pid 44350 已回收，pgrep -f tlb-tui-independent-sidecar 无输出
```

两次退出后即时 `pgrep -fl <marker>` 均为空，`/tmp/tlb-tui-probe-b*/run/` 只剩 0 字节日志、
无 `tui-sidecar.port`；tmux 会话随进程结束而消失。

**结论**：`43764` 不是孤儿。`stray_sidecars()` 用 `pgrep -f tlb-tui-independent-sidecar`，
会把「cmdline 里含该字面量的调用方 shell」也算进来（第一次由外层 `sh -c` 命中，第二次改拼接后不再命中）。
真实孤儿：无。

## 5 已知小问题（未修，记入待办）

- 退出时「仍有残留」告警在特定调用方式下会误报（见 §4）。真实用户从普通交互式 shell 启动时
  其 cmdline 不含该字面量，不会触发；故本轮不改 `launcher.py`，避免在已验证代码上做无关改动。

## 6 未验证项（如实标注）

- **多行输入 / 粘贴**（Enter 提交、Shift+Enter 换行、bracketed paste 一次提交）：本轮未测。
- **独立模式下 Host 中介工具降级提示**（截屏/摄像头/A2UI/app 控制/数据库/项目工作区）：
  仅见启动器启动时打印一行说明，未在真实调用失败时抓屏核对。
- **R2 门真机三项**（审批 allow/deny 各一次、Ctrl-C → cancelled、退出重开读回会话）：
  证据来自上轮 A 的 run `b7fc268a`，本轮未重跑，也未归档为独立记录。
- **parity 矩阵 1–12**：未开始。
- 63768 端口的旧 GUI 实例已不存在，故「未受干扰」只能就当前实例 57437 声明（health=ok、
  `run/sidecar.port` 未变），不能追溯声称旧实例状态。

## 7 结论

第一交付（一条命令在终端跑主智能体）的工程面已成立且已在 main：启动器 + 独立 sidecar + 60x24
状态栏 + 缺配置提示 + 退出无孤儿，均有本轮真实输出为证；剩余缺口集中在
「多行输入体验」与「独立模式真机取证/parity 归档」，见 §6。
