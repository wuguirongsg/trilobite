# TUI 终端界面 · R2 门记录（2026-10-29）

分支 `spike/fullduplex-voice`，基线 HEAD `fb422b6`。环境：Python 3.12.7（`sidecar/.venv`），
textual 8.2.8。运行实例来自 `<数据根>/run/instance-receipt.json`（host_pid 10924 / sidecar pid 11463 /
**port 64563**），抓屏时端口从 receipt 运行时读取，未硬编码。

本文件只记录**真实执行过**的命令与输出；末尾单列未验证项。

---

## 1 本轮改了什么

`sidecar/tlb_agent/tui/app.py`

| 改动 | 原因 |
| --- | --- |
| `#stream-filler`（`height: 1fr`，挂在 `#transcript` 里 `#stream` 与 `#composer` 之间） | 内容不足一屏时把输入行顶到状态栏正上方；内容超出一屏时 fr 解析为 0（滚动容器按视口高度分配剩余空间），输入行紧跟正文末尾随流上滚。 |
| `_scroll_end()` → `_scroll_end_now()` + `call_after_refresh(_scroll_end_settle)`，判定改为 `_composer_clipped()`（输入区下沿是否超出滚动视口），有界补滚 8 帧 | 原实现只补滚一次；`is_vertical_scroll_end` 在虚拟高度未更新时是"假到底"（`scroll_y == 旧 max`），据此判定会提前收工，输入行被挤出视口（偶发红根因）。 |
| `on_resize()` 按新宽度重排状态栏 | 不重排会沿用宽屏算好的那行，被 `text-overflow: ellipsis` 从尾部砍掉。 |
| `status_segments()` 字段优先级改为 状态 → run → 端口 → 上下文 → 模型 | 窄屏"先丢模型名、后丢上下文"，状态字段不丢（原来是先丢上下文）。 |

`sidecar/tlb_agent/tui/tests/test_app.py`

- 新增 `_settle(pilot, app)`：等到输入行整行落在滚动视口内再断言（**不改任何阈值**，超时后断言照样红）。
- `test_prompt_is_inline_single_line_not_docked`：子节点断言更新为 `["stream", "stream-filler", "composer"]`；长内容断言改为「确实滚动过（`scroll_offset.y > 0`）+ 输入行整行可见」，取代原先「输入行贴着正文、`y < height-10`」的旧形态断言。
- 新增 `test_composer_sits_above_status_when_content_is_short`（80x24：短内容 `|prompt.bottom - status.y| ≤ 1`；60 行长内容仍整行可见）。
- 新增 `test_status_bar_refits_on_resize`（120 宽含模型名 → `resize_terminal(60, 24)` 后模型名消失、`空闲`/`无 run`/`端口 9` 仍在、无 `…`）。
- `test_status_bar_keeps_state_and_drops_model_when_narrow`：按新优先级更新（78 列丢模型、保上下文；40 列才丢上下文，状态/run/端口 全在）。

---

## 2 单元测试（textual `run_test`，无网络）

命令与输出（**修复后**最终代码，逐字来自终端）：

```
$ for i in 1 2 3 4 5 6; do sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q; done
===== 全量第 1 次 =====
48 passed in 5.91s
===== 全量第 2 次 =====
48 passed in 6.27s
===== 全量第 3 次 =====
48 passed in 6.00s
===== 全量第 4 次 =====
48 passed in 5.43s
===== 全量第 5 次 =====
48 passed in 5.01s
===== 全量第 6 次 =====
48 passed in 4.84s
```

```
$ for i in 1 2 3 4 5; do sidecar/.venv/bin/python -m pytest \
    "sidecar/tlb_agent/tui/tests/test_app.py::test_prompt_is_inline_single_line_not_docked" -q; done
===== 单跑第 1 次 =====
1 passed in 0.54s
===== 单跑第 2 次 =====
1 passed in 0.45s
===== 单跑第 3 次 =====
1 passed in 0.42s
===== 单跑第 4 次 =====
1 passed in 0.72s
===== 单跑第 5 次 =====
1 passed in 0.46s
```

布局类用例压测（`prompt_is_inline / composer_sits / refits_on_resize / narrow` 四条）：

```
$ for i in $(seq 1 30); do pytest ... -k "prompt_is_inline or composer_sits or refits_on_resize or narrow"; done
30 轮结束     # 无一次 failed，共 120 次用例执行全绿
```

失败复现留证（修复前，证明这不是"偶发但没看见"）：80x24 + 60 行长内容时
`assert 25 <= 23`，`Input(id='prompt').region = Region(x=6, y=24, ...)`，
`VerticalScroll(id='transcript').region.bottom = 23` → 输入行落在视口外。

用例名（`pytest -v` 可核对）与覆盖点：

| 用例 | 覆盖 |
| --- | --- |
| `test_auth_prompt_defaults_to_deny` | `auth_required` → 弹层、默认焦点在 `deny`、Esc 回 `approved=false` |
| `test_approval_allow` | 弹层按 `y` → `approved=true` |
| `test_approval_shows_full_long_command` | 长命令在弹层内可滚动核对到尾部（不盲批） |
| `test_ctrl_c_cancel_writes_cancelled_status` | Ctrl-C → `POST cancel`、界面「已取消」、会话文件 `run_status == "cancelled"` |
| `test_restart_restores_latest_session_from_disk` / `test_resume_replays_previous_session_after_restart` | 退出重开从 `tui/sessions/` 读回历史 |
| `test_prompt_is_inline_single_line_not_docked` | 输入行流内单行、无 dock、长内容整行可见 |
| `test_composer_sits_above_status_when_content_is_short` | 短内容贴状态栏、长内容随流上滚 |
| `test_status_bar_refits_on_resize` | 60 列丢模型名、状态/端口完整、无省略号 |

---

## 3 真机抓屏（`tmux capture-pane`，附着 port 64563 的真实 sidecar）

### 3.1 120x36：真实对话 + 工具卡 + 单行输入行

```
$ tmux new-session -d -s tui-120 -x 120 -y 36 -c .../sidecar \
    ".../sidecar/.venv/bin/python -m tlb_agent.tui --port 64563"
$ tmux send-keys -t tui-120 -l '用 shell_exec 执行 echo tui-verify-ok，然后只回我输出'
$ tmux capture-pane -p -t tui-120

    Trilobite TUI 0.1.0 · http://127.0.0.1:64563（来源 --port）
    会话 5a7c42c091af4a4f（新会话）· 输入 /help 查看命令

  █ › 用 shell_exec 执行 echo tui-verify-ok，然后只回我输出
  │  ▶ ⏺ shell_exec · 0.1s

    自检：任务复盘通过：已对照用户目标检查，本轮交付未发现明显缺口。
    tui-verify-ok


  │  ▶ 思考过程 16 段

    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 64563 · 上下文 19064 tok · opencode/deepseek-v4.1-flash
```

一轮真实对话（用户消息 → `tool_start`/`tool_end` 工具卡 → 正文 `tui-verify-ok` → 思考折叠），
输入行是流内单行 `›`，状态栏带实例端口/上下文/模型。

### 3.2 80x24：短内容，输入行贴状态栏

```
$ tmux new-session -d -s tui-80 -x 80 -y 24 ...
$ tmux capture-pane -p -t tui-80

    Trilobite TUI 0.1.0 · http://127.0.0.1:64563（来源 --port）
    会话 f4cf31688bd74ee8（新会话）· 输入 /help 查看命令
    （……空白……）
    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 64563
```

输入行紧贴状态栏上方，其下没有空白行（旧形态是输入行贴着正文、下面空 7 行）。

### 3.3 60x24：窄屏状态栏丢模型名

```
$ tmux new-session -d -s tui-60 -x 60 -y 24 ...
$ tmux send-keys -t tui-60 -l '只回答两个字：好的'
$ tmux capture-pane -p -t tui-60

    Trilobite TUI 0.1.0 · http://127.0.0.1:64563（来源
    --port）
    会话 981504532ada4c04（新会话）· 输入 /help 查看命令

  █ › 只回答两个字：好的
    自检：任务复盘通过：已对照用户目标检查，本轮交付未发
    现明显缺口。
    好的

    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 64563 · 上下文 18906 tok
```

同一实例、同一轮里 120 列状态栏显示 `opencode/deepseek-v4.1-flash`，60 列只剩
`空闲 · 无 run · 端口 64563 · 上下文 18906 tok`：模型名被丢弃、状态/run/端口完整、无 `…`。

### 3.4 退出重开读回历史（真机）

```
$ tmux kill-session -t tui-120
$ tmux new-session -d -s tui-120 -x 120 -y 36 -c .../sidecar "...python -m tlb_agent.tui --port 64563 --resume"
$ tmux capture-pane -p -t tui-120

    Trilobite TUI 0.1.0 · http://127.0.0.1:64563（来源 --port）
    会话 5a7c42c091af4a4f（用 shell_exec 执行 echo tui-verify-ok，然后只回我）· 输入 /help 查看命令

  █ › 用 shell_exec 执行 echo tui-verify-ok，然后只回我输出
    tui-verify-ok

    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 64563
```

会话 id 与标题从磁盘读回，上一轮问答回放。注意：**只回放消息，不回放工具卡**
（会话文件存 messages，不存组件树）。

---

## 4 未验证项（如实标注，勿当通过）

1. **审批弹层真机可达性：未验证。** 当前 Host 处于 auto_review 档，实测三轮 run 的事件流里
   既没有 `auth_required` 也没有 `approval_decision`（120x36 抓屏中无「审批 ✓ 放行」行），
   因此弹层的真机路径本轮**无法触发**。弹层行为只有 `run_test` 覆盖
   （`test_auth_prompt_defaults_to_deny` / `test_approval_allow` / `test_approval_shows_full_long_command`）。
   未改 Host 档位、未改 `src-tauri/`。
2. **Ctrl-C 取消的真机路径：未验证。** 只有单测 `test_ctrl_c_cancel_writes_cancelled_status`
   （假客户端 + 会话文件 `run_status == "cancelled"`）。真机这轮没跑长任务来中断。
3. **`GET /chat/runs/{id}/events` 回放与 SSE 断线续读：本轮未取证**（未拉 run 事件 JSON）。
4. **A2UI `ui_surface` 真机降级渲染：本轮未取证**（只有单测 `test_render_ui_surface_downgraded_to_text`）。
5. **`python -m tlb_agent.tui` 之外的启动包装 / PyInstaller 收录：未验证。**
6. **agent 层噪声不属本轮范围**：抓屏中的「自检：任务复盘通过…」是 agent 事件（`reflection`）
   原样渲染，不是 TUI 渲染缺陷；按 B 的指示未改动。

---

## 5 复现方式

```sh
# 单测（自带 TRILOBITE_DATA_DIR 隔离，不打网络）
sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q

# 真机
PORT=$(grep -o '"port": [0-9]*' ~/.trilobite-dev/run/instance-receipt.json | head -1 | grep -o '[0-9]*')
cd sidecar && .venv/bin/python -m tlb_agent.tui --port "$PORT"
```
