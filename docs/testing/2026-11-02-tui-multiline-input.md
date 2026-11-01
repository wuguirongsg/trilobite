# TUI 多行输入与粘贴（节点 d62221ca）实测记录

日期：2026-11-02　执行：A（伙伴智能体）　仓库：`/Users/wuguirong/sourceCode/trilobite`

改动前基线（B 本轮核实）：`git status --short` 仅 `?? .commandcode/`；TUI 16 个文件已在 main；
`pytest sidecar/tlb_agent/tui/tests -q` 连跑 2 次均 83 passed。
**本次实测的 HEAD 是 `81c4747`**（任务书里写的 `1d77e68` 与当前仓库不符，以真实 `git rev-parse` 为准）。

## 1. 改了什么（只动输入区，不碰相邻代码）

`sidecar/tlb_agent/tui/app.py`（+76 行）：

- 新增 `LINE_BREAK`（`U+E000`，私有区单字符）作为"输入行里的换行"，屏幕显示为 `↵`。
  用 1 字符对 1 字符替换，**光标下标与渲染列宽都不偏移**（`cell_len("\n")==0`，若直接显示
  换行或换成更长的标记会让光标错位）。
- 新增 `MultilineInput(Input)`：
  - `Shift+Enter` → 插入换行、不提交（`prevent_default()` 跳过父类、`stop()` 阻止冒泡到 App
    的 `enter→submit` 绑定）；
  - 行尾反斜杠 + `Enter` → 反斜杠换成换行、不提交，**反斜杠不进正文**；
  - `Paste` 事件（bracketed paste）→ 整段进同一个值（`\r\n`/`\r` 归一化、尾部空行丢弃），
    不再像 textual 原生 `Input._on_paste` 那样只取 `splitlines()[0]`；
  - 覆写 `_value` 只改渲染：`↵` 标记，单行、无边框、1 行高（沿用原内联输入外观）。
- `compose()` 里 `Input` → `MultilineInput`（仍是 `id="prompt"`，CSS 未改）。
- `on_input_submitted()` 提交前 `expand_line_breaks(raw)` 还原真换行；运行中回填仍用原始值
  （否则回填会把换行写坏）。

CSS 未动：`#prompt { height: 1; border: none; }`、输入行不 dock、`#stream-filler` 等全部保持原样。

## 2. 单测（`sidecar/tlb_agent/tui/tests/test_app.py`，run_test + pilot 真按键注入）

```
$ ./sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -v \
    -k "multiline or shift_enter or backslash or bracketed"
test_app.py::test_shift_enter_inserts_newline_without_submit PASSED
test_app.py::test_backslash_enter_inserts_newline_and_drops_backslash PASSED
test_app.py::test_bracketed_paste_three_lines_submits_once_with_full_body PASSED
test_app.py::test_multiline_message_wraps_without_breaking_layout PASSED
4 passed, 83 deselected
```

断言要点（不是纯函数测试）：

- Shift+Enter：`pilot.press("shift+enter")` 后 `client.sent == []`（没提交）、值里是行分隔符、
  `render_line(0).text == "第一行↵第二行"`、`prompt.region.height == 1`；再按 Enter 才提交，
  正文为 `"第一行\n第二行"`。
- 反斜杠：`pilot.press("backslash")` + `pilot.press("enter")` → 值为 `a<LB>b`、`"\\" not in value`、
  无提交；再 Enter 提交正文 `"a\nb"`。
- 粘贴：`prompt.post_message(events.Paste("第一行\n第二行\n第三行"))` → 值三行完整、无提交；
  一次 `enter` 后 `len(client.sent) == 1`、最后一条消息内容 `== "第一行\n第二行\n第三行"`、
  `.user-msg` 只挂 1 个、`app.session.last_user_text()` 同一条三行正文。
- 布局：四行粘贴发出后输入行仍 1 行高、下沿不越过状态栏、user 消息高度按行数增长且不超出屏宽。

## 3. 全量回归（连跑 2 次）

```
$ ./sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q
87 passed in 6.21s
$ ./sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q
87 passed in 6.17s
```

83 → 87（新增 4 个），0 failed。

回归红线：

```
$ grep -n '_pending_tools\|dock: bottom\|noqa' sidecar/tlb_agent/tui/app.py
（无输出）
```

## 4. tmux 真机（80x24，独立实例，临时数据根）

环境：textual 8.2.8；tmux 3.6a；macOS 走 textual `LinuxDriver`（会请求 kitty 键盘协议
`\x1b[>15u` 与 bracketed paste `\x1b[?2004h`）。

```
SESS=tui-ml-1793547283
ROOT=/tmp/tlb-tui-ml-1793547283          # 临时数据根，绝不碰真实 run/sidecar.port
tmux new-session -d -s "$SESS" -x 80 -y 24 -c /Users/wuguirong/sourceCode/trilobite
tmux send-keys -t "$SESS" "TLB_API_KEY=dummy-tlb-ml-test ./scripts/tlb-tui --no-reuse --data-root $ROOT" Enter
```

启动后画面（独立 sidecar 端口 62338，与 GUI 实例 57437 无关）：

```
    Trilobite TUI 0.1.0 · http://127.0.0.1:62338（来源 --port）
    会话 eba55889249443ee（新会话）· 输入 /help 查看命令
    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 62338
```

### 4.1 bracketed paste 三行（原始字节注入，等同终端粘贴）

```
PAYLOAD=$(printf '\033[200~第一行\n第二行\n第三行\033[201~')
tmux send-keys -t "$SESS" -H $(printf '%s' "$PAYLOAD" | od -An -v -tx1 | tr -s ' \n' ' ')
```

粘贴后（**未**回车，内容是一整段、单行显示、`↵` 标出换行）：

```
    › 第一行↵第二行↵第三行
  空闲 · 无 run · 端口 62338
```

回车后（**1 条 user 消息、三行完整、1 个 run**）：

```
  █ › 第一行
  █ 第二行
  █ 第三行
    正在运行 · Ctrl-C 取消
    › 给主智能体发消息（/ 命令，? 帮助）
  started · run 2c627745 · 端口 62338 · 上下文 2%
```

回合结束后（真实模型回话，也印证三行完整送达）：

```
  █ › 第一行
  █ 第二行
  █ 第三行
    已收到三行内容，依次是「第一行」「第二行」「第三行」，换行都保留完好，
    多行输入没有问题。
  空闲 · 无 run · 端口 62338 · 上下文 2% · opencode/deepseek-v4.1-flash
```

落盘会话（`~/.trilobite-dev/tui/sessions/eba55889249443ee.json`）：

```
user 条数: 1
   '第一行\n第二行\n第三行'
```

即：**1 个 run / 1 条 user 消息 / 正文真换行三行**（不是三次 send）。

### 4.2 行尾反斜杠 + Enter（真按键）

```
tmux send-keys -l -t "$SESS" 'a' ; tmux send-keys -l -t "$SESS" '\' ; tmux send-keys -t "$SESS" Enter
```

```
    › a↵
  空闲 · 无 run · 端口 62338
```

换行插进去了、**没有提交**（仍是"无 run"），反斜杠本身没进正文。

### 4.3 Shift+Enter（kitty 协议编码注入）

```
tmux send-keys -l -t "$SESS" 'b'
tmux send-keys -t "$SESS" -H $(printf '\033[13;2u' | od -An -v -tx1 | tr -s ' \n' ' ')
```

```
    › a↵b↵
  空闲 · 无 run · 端口 62338
```

同样只插换行、不提交。

### 4.4 退出与清理（C-d）

```
tmux send-keys -t "$SESS" C-d
P="tlb-tui-independent-"; P="${P}sidecar"; pgrep -fl "$P"
（空：无残留）

ls -l /tmp/tlb-tui-ml-1793547283/run/
-rw-r--r--  tui-sidecar.log          # 只有日志，没有 tui-sidecar.port
```

- 本次独立 sidecar 端口 62338：`curl -m 2` → `curl_exit=7`（连接被拒）= 进程已停；
- 真实数据根端口文件未被覆盖：`cat ~/.trilobite-dev/run/sidecar.port` → `57437`；
- GUI 实例只读核对仍存活：`curl -s http://127.0.0.1:57437/health` → `{"status":"ok",...}`；
- 本次自建的 tmux 会话已用 `tmux kill-session -t "$SESS"` 关掉（只关自己创建的）。

## 5. 未验证 / 已知缺口（如实记录）

1. **真实终端的 Shift+Enter 是否可达，取决于终端是否发送 kitty 键盘协议编码**（`ESC[13;2u`）。
   textual 在 macOS 上会请求该协议（`LinuxDriver`），但终端必须支持：kitty / WezTerm / Ghostty /
   iTerm2（需开启对应选项）可以，**macOS Terminal.app 不支持**——在那里 Shift+Enter 与 Enter
   同码（`\r`），会被当成提交。本次只验证了"收到该编码时的行为"（4.3），**没有**在真终端里
   按物理 Shift+Enter 验证过。不依赖终端的路径是 `\` + Enter 与整段粘贴（两者都真机验过）。
2. **`--data-root` 不作用于 TUI 自己的会话落盘**：`tui/__main__.py` 用 `SessionStore()`（默认根），
   所以本次 tmux 跑的测试会话写到了真实数据根的 `tui/sessions/eba55889249443ee.json`。
   这是既有行为，本次**未修改**（不在本节点范围内），仅如实记录；未触碰 `run/sidecar.port`。
3. 多行正文在对话区是**顶格续行**（只有首行带 `› ` 前缀），没有做悬挂缩进——不影响布局，
   但也不是 Claude Code 那种对齐；未改（避免顺手改相邻渲染代码）。
4. 未跑：Windows / 非 tmux 终端 / 真 iTerm2 的 bracketed paste；未做超长粘贴（数百行）的
   性能与滚动验证。

## 6. 复现命令速查

```sh
cd /Users/wuguirong/sourceCode/trilobite
./sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q          # 87 passed
grep -n '_pending_tools\|dock: bottom\|noqa' sidecar/tlb_agent/tui/app.py    # 无输出
```
