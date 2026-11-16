# TUI 启动器：回收上一轮遗留的独立 sidecar

- 日期：2026-11-16
- 状态：**单测与真机证据均已取得；本记录随改动一起提交（commit hash 见交付说明）。**
- 关联设计：`docs/design/2026-10-24-tui-terminal-interface.md`、
  `docs/testing/2026-11-16-tui-host-shim-independent-mode.md`

## 缺口

`launcher.main()` 起独立实例前只对 `<数据根>/run/tui-sidecar.port` 做 `unlink()`，不读里面记的东西。
于是上一轮 TUI 非正常退出（终端被关、tmux 会话崩、休眠后被强杀）留下的独立 sidecar
会继续活着、占着端口和它起的 Host shim；下一次启动既发现不了也管不了它。

## 做法（`sidecar/tlb_agent/tui/launcher.py`）

启动器**自己**再写一份只属于 TUI 的 owner 记录，启动时只信这一份：

```
<数据根>/run/tui-sidecar.owner.json
{"tag": "tlb-tui-launcher/independent-sidecar", "pid": 1738, "port": 54191,
 "started_at": 1794820162.75, "written_by": "tlb-tui-launcher"}
```

判据（三条**同时**成立才算残留，缺一条就跳过）：

| 条件 | 不满足时 |
|---|---|
| 记录里的 `tag` == `TUI_OWNER_TAG` | `foreign`：绝不动该 pid，只打印跳过原因 |
| 记录里的 pid 还活着 | `dead`：跳过，并清掉这份陈旧记录 |
| 记录里的端口 `/health` **不通** | `healthy`：不回收（实例仍在服务），也不重复起第二个 |

判为残留后：`SIGTERM` → 最多 5s 轮询 pid 是否消失 → 仍在则 `SIGKILL` → 再等 5s 复核，
成功才清记录；收不掉（例如无权限）保留记录并明说需人工处理。

边界：

- **不读也不写** Host 的 `run/sidecar.port` 与 `run/instance-receipt.json`；
- **不用** `pgrep` / 进程名批量杀（`stray_sidecars()` 仍然只用于启动器自己退出时的孤儿复核，
  回收路径有关键用例守住这一点）；
- 不改 `sidecar/main.py` 的端口写入格式，`read_port()` / `wait_for_sidecar()` 既有读取路径不变；
- 开关：`--no-reclaim` 或环境变量 `TLB_TUI_NO_RECLAIM=1`（`1/true/yes/on`），关掉后行为与改动前一致，
  `--help` 里可见；
- `--keep` 保留 sidecar 时**也保留** owner 记录，下一次启动才认得出它；正常退出则连记录一起清掉。

## 单元测试

```
sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q
（提交前最终一轮）
第一次：172 passed in 21.57s
第二次：172 passed in 21.52s
（改动前基线 148 passed；实现过程中另有一轮 21.84s / 21.69s，同为 172 passed）
```

`pytest -v` 里可核到的新用例（`tests/test_launcher.py`）：

```
test_reclaim_branch_health_up_skips_without_killing      # /health 通 → 不回收、不发信号、记录保留
test_reclaim_branch_kills_stale_sidecar                  # pid 活着 + /health 不通 → SIGTERM 回收
test_reclaim_escalates_to_sigkill                        # SIGTERM 不收 → SIGKILL，且只针对记录里的 pid
test_reclaim_branch_missing_record_is_skipped            # 记录缺失 → 跳过（不探测、不发信号）
test_reclaim_branch_dead_pid_is_skipped                  # pid 已死 → 跳过 + 清陈旧记录
test_reclaim_branch_foreign_tag_is_never_touched         # 标记不属于本启动器 → 一个信号都不发
test_reclaim_does_not_use_pgrep                          # 回收路径不得走 pgrep / 进程名批量杀
test_reclaim_disabled_ignores_stale_record               # 开关关掉后残留记录也不动
test_reclaim_enabled_reads_flag_and_env                  # --no-reclaim / TLB_TUI_NO_RECLAIM 取值矩阵
test_help_mentions_no_reclaim                            # --help 必须能看到开关
test_owner_record_roundtrip / test_owner_record_rejects_broken_payload[4 组]
test_main_reclaims_stale_record_then_starts              # main 接线：先回收再照常自起
test_main_attaches_to_healthy_previous_sidecar           # /health 通 → 附着，不重复起
test_main_no_reclaim_keeps_old_behaviour                 # 开关关掉：老路径，一个信号都不发
test_main_keep_leaves_owner_record_for_next_reclaim      # --keep 保留记录
```

## 真机验证

环境：临时数据根 `/tmp/tlb-reclaim-verify.629/data`，工作目录 `/tmp/tlb-reclaim-verify.629/work`
（未登记），独立 tmux socket `-L tlbreclaim`；占位 pid 用 `tmux new-session -d 'exec sleep 900'`
造出（活着的进程，但不监听端口）。全程 `--no-reuse`（除 /health 通的那次），未使用真实数据根。

### ① 残留回收（伪造 owner 记录 → pid 1738 / 端口 54191，`/health` 连接被拒）

启动器 stdout（用 `script` 转录，TUI 全屏会擦掉屏幕，只能这样留证）：

```
[tlb-tui] 回收残留独立 sidecar：pid 1738 端口 54191（pid 活着但 /health 不通） → SIGTERM 后已退出（记录已清理）
[tlb-tui] 已启动独立 sidecar http://127.0.0.1:54232（pid 1838）
[tlb-tui] 端口文件 /tmp/tlb-reclaim-verify.629/data/run/tui-sidecar.port
[tlb-tui] owner 记录 /tmp/tlb-reclaim-verify.629/data/run/tui-sidecar.owner.json（下次启动回收上一轮残留时只认这份记录）
```

- `ps -p 1738` → **pid 已消失**；
- TUI 正常进入，画面尾部：

```
    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 54232
```

另一轮同样的伪造（第一轮，pid 712 / 端口 53796，未用 `script` 录 stdout）同样印证：
`ps -p 712` → 已消失，TUI 显示 `端口 53886`，新的 owner 记录已指向 `pid 948 / 53886`。

### ② `/health` 通的分支：不回收、也不重复起

上一轮 sidecar（1838 / 54232）仍在正常服务时再起一个 TUI（不带 `--no-reuse`）：

```
[tlb-tui] 回收：跳过 pid 1838 端口 54232（/health 正常：实例仍在服务，不回收也不重复起）
[tlb-tui] 附着上一轮的独立实例 http://127.0.0.1:54232（pid 1838）：它仍在正常服务，既不回收也不再起第二个。
```

`pgrep -f tlb-tui-independent-sidecar` 里仍然只有 1838（+ 用户既有的两例历史进程），
**没有**第二个 sidecar；新 TUI 状态栏显示 `端口 54232`。

### ③ `--no-reclaim` 开关

伪造残留记录（pid 2564 / 端口 54490）后带开关启动：

```
[tlb-tui] 回收：已关闭（TLB_TUI_NO_RECLAIM=1 或 --no-reclaim），不检查也不碰上一轮的独立 sidecar
[tlb-tui] 已启动独立 sidecar http://127.0.0.1:54502（pid 2577）
```

`ps -p 2564` → `2564 sleep 900`，**仍活着**（开关关掉就不动它），其余输出与改动前一致。

### ④ 标记不属于本启动器（真实 `os.kill` / 真实 `/health` 探测）

把记录 `tag` 改成 `someone-else/not-ours`、pid 指向仍活着的 2564、端口取一个未监听端口，
直接调用 `reclaim_stale_sidecar()`：

```
status: foreign
message: [tlb-tui] 回收：跳过 pid 2564 端口 54631：记录标记 'someone-else/not-ours' 不是本启动器写的（…/tui-sidecar.owner.json），不动它
随后 pid 仍存活: True
```

`ps -p 2564` → 仍在。**一个信号都没发**。

### ⑤ pid 已死的分支

拿一个刚被 `tmux kill-session` 杀掉的 pid（3009，先 `ps` 确认已不在）写进记录：

```
status: dead
message: [tlb-tui] 回收：跳过 pid 3009 端口 54631（进程已不在，清理陈旧的 owner 记录）
记录已清: True
```

### 收尾

- 所有临时 TUI 会话 `/quit` 退出后，`run/` 里只剩空的 `tui-sidecar.log`：
  端口文件与 owner 记录都被正常清理路径删掉了；
- `pgrep -fl tlb-tui-independent-sidecar` 只剩用户既有的 **25956 / 43219**（本次从未触碰，
  它们没有本启动器的 owner 记录），无新孤儿；
- 临时数据根与 tmux socket 已全部删除。

## 未覆盖 / 限制

- 只回收**本启动器**写下的独立 sidecar：历史遗留（如 25956 / 43219，改动前启动、没有 owner 记录）
  本机制不认也不碰，需要用户手工结束；
- 同一数据根下多个 TUI 共用一份 owner 记录，后启动者会覆盖前者（`--keep` 场景下旧实例随之失去跟踪）；
- Windows 上 `SIGKILL` 不存在，升级路径退化为再一次 `SIGTERM`（未在 Windows 实测）。
