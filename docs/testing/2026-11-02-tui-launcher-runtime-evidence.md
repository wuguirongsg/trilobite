# TUI 启动器运行时证据：用例名 / 60x24 状态栏重排 / 缺配置退出（2026-11-02）

状态：verified（三项均为本轮真机实跑，原始输出照抄；未跑项在 §5 逐条标未验证）
执行者：A（启动器收口，节点 `39fda657`），执行时间 2026-11-02 12:52–12:57 CST
前置记录：`2026-11-01-companion-tui-launcher-reconcile.md`（启动器工程面已入库）、
`2026-11-02-tui-data-root-session-store.md`（`--data-root` 决定会话落盘根）

## 0 起始事实（不凭记忆，逐条现取）

| 检查项 | 命令 | 实际输出 |
|---|---|---|
| HEAD | `git log --oneline -2` | `fc63adf fix(tui): 修 --data-root 未决定 TUI 会话落盘根 + 补用例` |
| 工作区 | `git status --short` | 仅 `?? .commandcode/`、`?? docs/architecture/2026-11-02-companion-long-run-assessment.md`（均非本目标，未 add） |
| 启动器 | `ls -l scripts/tlb-tui` | `-rwxr-xr-x 919 Nov 1 14:44 scripts/tlb-tui`（薄壳 → `python -m tlb_agent.tui.launcher`） |
| GUI 实例 | `cat ~/.trilobite-dev/run/sidecar.port`；`curl http://127.0.0.1:59691/health` | `59691`；`{"status":"ok","snn_prefetch":{...}}`（**全程未附着、未重启、未写真实 `run/sidecar.port`**） |
| 真实会话数 | `ls ~/.trilobite-dev/tui/sessions/ \| wc -l` | `12`（结束时仍 12） |

本轮所有独立实例一律用 `--data-root /tmp/tlb-tui-*`，且 tmux 用**独立 socket**
（`tmux -L tlbnarrow-<suffix>`）起自己的 server，不碰用户已有 tmux 会话。

## 1 ① 用例名核对（`pytest -v`）

```sh
cd sidecar && .venv/bin/python -m pytest tlb_agent/tui/tests -v
```

关键行（原文照抄）：

```
tlb_agent/tui/tests/test_app.py::test_status_bar_keeps_state_and_drops_model_when_narrow PASSED [ 17%]
tlb_agent/tui/tests/test_app.py::test_status_bar_refits_on_resize PASSED [ 19%]
...
tlb_agent/tui/tests/test_launcher.py::test_read_port_accepts_valid_number PASSED [ 39%]
tlb_agent/tui/tests/test_launcher.py::test_build_sidecar_env_strips_host_variables PASSED [ 50%]
tlb_agent/tui/tests/test_launcher.py::test_config_problem_when_nothing_configured PASSED [ 55%]
tlb_agent/tui/tests/test_launcher.py::test_config_problem_ok_with_local_llm_triplet PASSED [ 58%]
tlb_agent/tui/tests/test_launcher.py::test_main_reuses_live_instance PASSED [ 60%]
tlb_agent/tui/tests/test_launcher.py::test_main_no_reuse_skips_discovery PASSED [ 61%]
tlb_agent/tui/tests/test_launcher.py::test_main_missing_config_exits_nonzero_without_tui PASSED [ 62%]
tlb_agent/tui/tests/test_launcher.py::test_wait_for_sidecar_returns_port_when_healthy PASSED [ 65%]
tlb_agent/tui/tests/test_launcher.py::test_stop_sidecar_sigterm_path PASSED [ 67%]
tlb_agent/tui/tests/test_launcher.py::test_sidecar_marker_is_pgrep_friendly PASSED [ 69%]
tlb_agent/tui/tests/test_launcher.py::test_host_only_hint_for_screenshot PASSED [ 71%]
tlb_agent/tui/tests/test_launcher.py::test_help_mentions_required_flags PASSED [ 77%]
...
============================== 89 passed in 5.92s ==============================
```

- `test_status_bar_refits_on_resize`：PASSED（`on_resize` → `_refresh_status(width)` 的行为有回归用例兜住）。
- 启动器：`test_launcher.py` 共 40 例全 PASSED，**已覆盖**端口文件解析、Host 环境变量剥离、
  `TLB_LLM_*` 继承、数据根钉住、缺配置判定、复用/`--no-reuse`、缺配置非 0 退出、
  sidecar 起不来时的日志尾部、SIGTERM 清理、marker 的 pgrep 友好性、Host-only 降级提示、
  `--help` 六个参数。**因此本轮不新增用例**（参数解析已有 `test_help_mentions_required_flags` 覆盖）。

## 2 ② 60x24 真机状态栏（tmux capture-pane）

### 2.1 空闲启动（60x24，无模型名）

```sh
tmux -L tlbnarrow-<suffix> new-session -d -s narrow-<suffix> -x 60 -y 24 \
  "cd <repo> && ./scripts/tlb-tui --no-reuse --data-root /tmp/tlb-tui-narrow-<suffix>"
tmux -L ... display-message -p -t <sess> '#{session_name} #{window_width}x#{window_height}'
```

```
narrow-1793595173-14929 60x24
=== CAPTURE 60x24 (narrow) ===

    Trilobite TUI 0.1.0 · http://127.0.0.1:49678（来源
    --port）
    会话 8eee94577b2b4e2e（新会话）· 输入 /help 查看命令
    ...
    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 49678
```

状态字段 `空闲 · 无 run · 端口 49678` **完整、无 `…`**；端口文件 `<临时根>/run/tui-sidecar.port` = `49678`。

### 2.2 为什么对照必须带一次真实对话

`app.py:475` 把 `self._model` 初始化为 `""`，只有收到 `inference_config` 事件才赋值
（`app.py:872-877`：`self._model = f"{provider}/{model}"`）。因此**空闲启动时任何宽度都不含模型名**，
拿空闲画面做 120 列对照会得到「宽屏也没有模型名」的假象。为得到可核对对照，在 120 列会话里发了一条
真实消息（`只回复 ok 两个字符，不要调用任何工具。`，模型回复 `ok`，状态栏出现 `上下文 2%`），
然后在**同一会话、同一状态**下改窗口宽度抓屏。

### 2.3 同一会话 120x24（模型名在）

```
=== CAPTURE 120x24 after run ===

    Trilobite TUI 0.1.0 · http://127.0.0.1:49932（来源 --port）
    会话 2c30eea47c2a45f3（新会话）· 输入 /help 查看命令

  █ › 只回复 ok 两个字符，不要调用任何工具。
    自检：任务复盘通过：已对照用户目标检查，本轮交付未发现明显缺口。
    ok

  │  ▶ 思考过程 1 段
    ...
    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 49932 · 上下文 2% · opencode/deepseek-v4.1-flash
```

### 2.4 同一会话 resize 到 60x24（模型名被丢弃，状态字段保住）

```sh
tmux -L ... resize-window -t <sess> -x 60 -y 24
```

```
wide-1793595213-15400 60x24
=== CAPTURE 60x24 (same session, same run state) ===
    ...
    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 49932 · 上下文 2%
```

回切 120 列：

```
  空闲 · 无 run · 端口 49932 · 上下文 2% · opencode/deepseek-v4.1-flash
```

**结论**：同一会话、同一 run 状态，120 列含 `opencode/deepseek-v4.1-flash`；缩到 60 列后模型名被丢弃，
`空闲 / 无 run / 端口` 三项保留且**无省略号**，回切后模型名恢复 —— 即 `on_resize` 按新列宽重排状态栏
（`app.py:613` → `_refresh_status(width)` → `status_segments` + `fit_status`），本轮为真机可见证据。

### 2.5 退出与清理（C-d）

```
=== narrow FULL pane（退出后）===
[tlb-tui] 已启动独立 sidecar http://127.0.0.1:49678（pid 14943）
[tlb-tui] 端口文件 /tmp/tlb-tui-narrow-1793595173-14929/run/tui-sidecar.port
[tlb-tui] sidecar 日志 /tmp/tlb-tui-narrow-1793595173-14929/run/tui-sidecar.log
[tlb-tui] 独立模式：截屏/摄像头/A2UI 原生渲染/app 控制/数据库/项目工作区等 Host 中介能力不可用，失败时会提示回 GUI。
[tlb-tui] 清理 sidecar pid 14943：SIGTERM 后 10s 内退出（exit=-15）
[tlb-tui] 仍有残留：pid_alive(14943)=False pgrep=['16880']
LAUNCHER_EXIT=0

=== wide FULL pane（退出后）===
[tlb-tui] 已启动独立 sidecar http://127.0.0.1:49932（pid 15418）
[tlb-tui] 清理 sidecar pid 15418：SIGTERM 后 10s 内退出（exit=-15）
[tlb-tui] 无孤儿：pid 15418 已回收，pgrep -f tlb-tui-independent-sidecar 无输出
LAUNCHER_EXIT=0
```

退出后即时核对：

```
=== PROC CHECK (should be none) ===
(none)                     # pgrep -fl 'tlb_agent[.]tui|tlb[-]tui|uvi[c]orn|main[.]py' 无输出
=== TEMP RUN DIRS ===
/tmp/tlb-tui-narrow-.../run:  tui-sidecar.log（0 字节）      # 无 tui-sidecar.port
/tmp/tlb-tui-wide-.../run:    tui-sidecar.log（0 字节）      # 无 tui-sidecar.port
=== REAL DATA ROOT run/ ===
instance-receipt.json  sidecar.port                          # 与开始时完全一致
=== real sidecar.port ===  59691
=== 59691 health ===       {"status":"ok","snn_prefetch":{...}}
=== real tui sessions ===  12
```

### 2.6 复现的「仍有残留」误报（如实记录，未改代码）

窄屏那次报 `仍有残留：pid_alive(14943)=False pgrep=['16880']`，但：
① 自己的 sidecar 14943 已确认死亡；② 报出的 `16880` 不是 14943；③ 同一时刻另一个会话的
sidecar（15418）仍在运行、且两个 launcher 的清理几乎同时发生。

这与 `2026-11-01-companion-tui-launcher-reconcile.md` §4 记录的是同一现象（当时误报 pid=43764）。
**推断**（未做独立实验证明）：`stray_sidecars()` 用 `pgrep -f tlb-tui-independent-sidecar`，而 `pgrep`
只排除自身 pid，因此并发清理时另一方的 `pgrep` 进程（其 argv 含该字面量）会被算成「残留」。
之后单独执行 `pgrep -f <marker>` 两次均 rc=1 无输出，说明真实孤儿确实没有。
本轮按「不为凑绿改已验证代码」的原则**未修改** `launcher.py`；若要消掉误报，最小改法是在
`stray_sidecars()` 里过滤掉命令行不含 `main.py` 的匹配项（或排除 `pgrep` 自身），留待后续单独评审。

## 3 ③ 缺配置非 0 退出（真机）

B 给的命令未带 `--data-root`；为不触碰真实数据根（红线），本轮加 `--data-root /tmp/tlb-tui-missingcfg-<suffix>`，
代码路径与默认根完全相同：`main()` 里 `--no-reuse` 跳过 `discover()` → `config_problem()` 返回提示 →
立即 `return 3`，**在任何数据根写入之前退出**（下面「临时根零内容」即证据）。

```sh
env -u TLB_API_KEY -u TLB_LLM_PROVIDER -u TLB_LLM_MODEL -u TLB_LLM_BASE_URL \
  ./scripts/tlb-tui --no-reuse --data-root /tmp/tlb-tui-missingcfg-<suffix>
```

stdout：空。stderr（全文）：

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

```
EXIT=3
=== temp root contents (must be empty: no run/, no sessions) ===
(end)                          # find 无任何条目：没起 sidecar、没建会话目录
=== AFTER: real run/ ===
instance-receipt.json  sidecar.port     # 未新增 tui-sidecar.port
=== 59691 health === {"status":"ok",...}
=== real sessions === 12
```

`EXIT=3` 非 0、明确列出需要设置哪些变量、未进入 TUI（无渲染画面、无进程）、未留 sidecar。

## 4 回归红线（本轮结束时复核）

| 红线 | 命令 | 结果 |
|---|---|---|
| 单测连跑 2 次 | `cd sidecar && .venv/bin/python -m pytest tlb_agent/tui/tests -q` ×2 | 两次均 `89 passed`，0 failed |
| 残留引用 | `grep -n '_pending_tools\|dock: bottom\|noqa' sidecar/tlb_agent/tui/app.py` | 无输出（rc=1） |
| 未改监督面 | — | 未改 `src-tauri/`、未改 `approval.py` 档位来源逻辑、未用 noqa/lint-disable |

## 5 未验证项（如实标注，不写「应该可以」）

- **60x24 空闲画面不含模型名**：这是代码事实（`_model` 只在 `inference_config` 后非空），
  不是窄屏丢弃的结果；「窄屏丢模型名」的证据来自 §2.4 的同会话 resize 对照，两者不要混读。
- **「仍有残留」误报的成因**：§2.6 的 pgrep 自匹配解释属推断，本轮未做独立实验（额外起进程超出本轮范围）。
- **审批 allow/deny、Ctrl-C → cancelled、退出重开读回会话**：本轮未跑（属 R2 门，见
  `2026-10-29-tui-terminal-r2.md` 与启动器对账记录），本轮不对其作任何通过声明。
- **独立模式 Host 中介工具失败时的降级提示**：只核到启动器启动时打印的一行说明（§2.5），
  未在真实工具调用失败时抓屏。
- **parity 矩阵**：未开始。

## 6 结论

本轮三项全部有真机输出为证：① `test_status_bar_refits_on_resize` 与 40 个启动器用例在 `pytest -v`
中 PASSED、总 89 passed；② 60x24 状态栏字段完整无省略号，且同会话 120↔60 对照证明模型名按宽度丢弃/恢复；
③ 缺配置 `EXIT=3`、打印需设变量、不启 TUI、不留 sidecar，真实 GUI 实例（59691）与真实会话（12 个）全程未受影响。
本轮**零代码改动**，只新增本文档。
