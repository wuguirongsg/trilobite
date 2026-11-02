# TUI 命令系统与工具卡间距（节点 c9893831）

日期：2026-11-02 · 工作区 `/Users/wuguirong/sourceCode/trilobite` · 起始 HEAD `550f2c9`

本批只做五件事：①工具卡之间不留空行；②命令清单单一来源；③输入 `/` 弹候选；
④新增 `/model`；⑤新增 `/setting`。**不做** a5419a9b 的五项真机取证
（真实对话工具卡/审批 allow+deny/Ctrl-C cancelled/退出清理/--resume 读回）。

## 0 起始核对（原文）

```text
$ git rev-parse --short HEAD
550f2c9
$ git status --short
?? .commandcode/
?? docs/architecture/2026-11-02-companion-long-run-assessment.md

$ sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q
89 passed in 6.14s

$ grep -n -A6 '\.tool-card {' sidecar/tlb_agent/tui/app.py
159:.tool-card {
160-    margin: 0 0 1 0;
161-    border-top: none;
162-    border-left: solid $secondary 40%;
163-    padding: 0 0 0 1;
164-}

$ grep -n 'def _run_command\|def _print_help' sidecar/tlb_agent/tui/app.py
648:    def _run_command(self, raw: str) -> None:
671:    def _print_help(self) -> None:
```

空行来源确认是 `.tool-card` 的 `margin-bottom: 1`（`padding` 只有左侧 1，`border-top` 已是 none）。

## 1 改动清单

| 文件 | 改动 |
| --- | --- |
| `sidecar/tlb_agent/tui/commands.py`（新） | `Command` + `COMMANDS` 唯一定义处；`lookup()` / `candidates()` / `help_text()` |
| `sidecar/tlb_agent/tui/settings.py`（新） | `<数据根>/tui/settings.json` 读写（theme / show_thoughts / model，**无密钥**），读侧全容错 |
| `sidecar/tlb_agent/tui/app.py` | 工具卡 `margin: 0`；`#cmd-menu` 候选面板；`/` 补全（↑↓/Enter/Esc）；`/model`；`/setting`；分派与 `/help` 改由 `COMMANDS` 生成；`/status` 增模型与主题 |
| `sidecar/tlb_agent/tui/client.py` | `start_run(..., llm_override=)`：选中模型时随请求下发 |
| `sidecar/tlb_agent/tui/sessions.py` | `Session.llm_override` 落盘/读回（会话级模型绑定） |
| `sidecar/tlb_agent/tui/tests/test_commands.py`（新） | 13 条用例，见下 |
| `sidecar/tlb_agent/tui/tests/test_app.py` | `FakeClient.start_run` 增加 `llm_override` 形参（签名同步，无断言放宽） |

### ① 工具卡间距

`.tool-card { margin: 0 0 1 0 }` → `margin: 0`；`padding: 0 0 0 1`（只有左侧内边距）与
`border-left` 细线保留，不加四边框。另在注释里记下 `Collapsible` 默认带 `padding-bottom: 1`，
本类已用 `padding` 简写归零。

**标题顺序未改**：GUI 最新口径是「描述在前、工具名浅灰小字在后」，但 `tool_start` 事件只带
`name` + `input`（`research_agent.py:3262/3282/3388`），没有独立的描述字段；把 `input` 摘要
提到标题前面会推翻既有已验收行为（`test_streaming_text_and_tool_card` 明确断言
`path=a.md not in title`、标题不长成一段话）。按任务给的口径「改动成本高可只做间距」，
本批只做间距，标题顺序留待事件里补描述字段后再对齐。

### ② 命令清单单一来源

```text
$ grep -rn 'handlers = {' sidecar/tlb_agent/tui/*.py
(无)
$ grep -rn '"/help ' sidecar/tlb_agent/tui/*.py
(无)
$ grep -n 'lookup(token)' sidecar/tlb_agent/tui/app.py
795:        command = lookup(token)
```

`_run_command` 用 `lookup(token)` → `getattr(self, command.handler)(argument)`，handler 可同步可
`async`（分派侧 `asyncio.iscoroutine` 判定）；`/help` 正文由 `commands.help_text()` 生成；
输入 `?` 也映射到 `/help`（不再另存一份命令名）。`test_commands_single_source` 与
`test_every_command_handler_exists` 守这条。

### ③ `/` 补全

触发规则只有一条：**以 `/` 开头且还没有空格**（`commands.candidates()`）。删掉斜杠、或开始写
参数（出现空格）时立即关闭。菜单是 `#composer` 里输入行**上方**的一个 `Static`
（`#cmd-menu`，无边框、无底色、`max-height: 8`），输入行仍是「单行内联、随流滚动、无方框」；
没有重新引入 `dock: bottom`。

按键语义（`TrilobiteTui.command_menu_key`）：

- `↑`/`↓`：循环移动高亮；
- `Enter`：**执行**高亮那条命令；`usage` 是 `<id>` 这类必带参数的命令（目前只有 `/resume`）
  只把 `/resume ` 补进输入行、不执行——空参数会载入最近会话，回车即换会话太容易误触；
- `Esc`：关掉菜单，输入行里已敲的字保留。

### ④ `/model`

- 清单读 `<数据根>/config.json` 的 `llm_profiles`，**只取 provider / model / base_url**；
  界面只打印 `provider/model`，任何界面文本与 `settings.json` 都不含密钥（有用例断言）。
- `config.json` 缺失或没有 profiles 时退化为当前 `TLB_LLM_*` 一项；`/model provider/model`
  永远可手输兜底。
- 选中后写进 `Session.llm_override = {provider, model, baseUrl}`（落会话文件，重开记得住），
  并随每轮 `POST /chat/runs` 下发 `llm_override`；服务端 `ChatRequest.llm_override`
  （`core/models.py:85`）→ `prepare_run_llm` / `effective_llm_settings` 生效，**不需要新端点、
  不需要重启 sidecar**。
- `/model default` 清除覆盖；`/status` 增 `模型：` 一行（本会话 / 全局配置）。

### ⑤ `/setting`

- 三项：`model`（转 `/model`）、`theme`（textual 8.2.8 内置 21 个主题，`App.theme`）、
  `thoughts`（是否折叠显示思考过程，只影响显示）。
- 写入 `<数据根>/tui/settings.json`（`{"theme","show_thoughts","model"}`，**无密钥**），
  启动时 `on_mount` 读回并应用主题；主题名已不存在（textual 升级改名）时静默忽略。
- 不引入新依赖、不改服务端。

## 2 测试

```text
$ sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q     # 连跑 2 次
102 passed in 8.62s
102 passed in 8.73s
```

新增用例（`-v` 点得到，13 条，基线 89 → 102）：

```text
test_commands.py::test_commands_single_source PASSED
test_commands.py::test_every_command_handler_exists PASSED
test_commands.py::test_candidates_trigger_rules PASSED
test_commands.py::test_slash_menu_opens_and_closes_with_input PASSED
test_commands.py::test_slash_menu_enter_runs_and_escape_closes PASSED
test_commands.py::test_model_selection_sends_llm_override PASSED
test_commands.py::test_model_default_resets_override PASSED
test_commands.py::test_model_catalog_falls_back_to_env PASSED
test_commands.py::test_setting_theme_persists_and_is_read_back PASSED
test_commands.py::test_setting_thoughts_toggles_and_persists PASSED
test_commands.py::test_setting_lists_items PASSED
test_commands.py::test_tool_card_margin_is_zero PASSED
test_commands.py::test_css_has_no_docked_composer PASSED
```

红线回归：`grep -rn 'dock: bottom' sidecar/tlb_agent/tui/ --include=*.py` 只命中用例文档串与
`assert "dock: bottom" not in CSS`；`grep -n noqa sidecar/tlb_agent/tui/app.py` 为空。

## 3 真机（独立 sidecar + 自有 tmux socket）

命令（唯一后缀 `1102140028`，socket `tlbc-1102140028` / `tlbc-1102140028b`，100x30）：

```text
tmux -L tlbc-1102140028 new-session -d -s tui -x 100 -y 30 \
  "cd /Users/wuguirong/sourceCode/trilobite && ./scripts/tlb-tui --no-reuse --data-root /tmp/tlb-tui-cmd-1102140028"
```

### 3.1 一轮真实对话，两张工具卡上下相邻、中间无空行（①）

输入「请依次调用 get_current_time 和 calculator（算 123*456）…」，抓屏：

```text
    Trilobite TUI 0.1.0 · http://127.0.0.1:57882（来源 --port）
    会话 a7d6fc92653745aa（新会话）· 输入 /help 查看命令

  █ › 请依次调用 get_current_time 和 calculator（算 123*456），然后一句话告诉我结果
  │  ▶ ⏺ get_current_time · 0.0s
  │  ▶ ⏺ calculator · 0.0s
    自检：任务复盘通过：已对照用户目标检查，本轮交付未发现明显缺口。
    当前时间是 2026-11-02 14:01:19，123×456 = 56088。


  │  ▶ 思考过程 49 段
```

两张卡是**紧邻的两行**（`get_current_time` 行下一行就是 `calculator`），中间没有空行；
`│` 是保留的左侧细线，卡片仍是单行折叠标题（无四边框）。

### 3.2 输入 `/` 弹候选 / 退格删掉斜杠即关（③）

输入 `/` 后：

```text
    › /help  显示本帮助
      /new  新建会话
      /sessions  列出本机 TUI 会话
      /resume <id>  载入会话（省略 id 取最近一个）
      /status  当前实例 / 会话 / run / 模型
      /model [n|name]  查看或切换本会话模型
      /setting [item]  设置：model / theme / thoughts
      /cancel  取消进行中的回合（等同 Ctrl-C）
    › /
```

（`max-height: 8` 截到 8 行；`›` 标出当前高亮项。输入行仍是单行 `› /`。）

按一次 `BSpace` 删掉斜杠后，候选整块消失，输入行回到占位符：

```text
    › 给主智能体发消息（/ 命令，? 帮助）
  空闲 · 无 run · 端口 57882 · 上下文 2% · opencode/deepseek-v4.1-flash
```

### 3.3 `/model`：退化路径 → profiles 清单 → 选中 → `/status`（④）

无 `config.json` 时（退化到 `TLB_LLM_*`）：

```text
    当前：opencode/deepseek-v4.1-flash（全局）
    可用模型（/model <序号> 选择）：
     1) opencode/deepseek-v4.1-flash
    /model default 恢复全局配置
```

随后往临时根写入**只含 llm_profiles、不含任何密钥**的 `config.json`（3 个 provider），
再 `/model`：

```text
    当前：opencode/deepseek-v4.1-flash（全局）
    可用模型（/model <序号> 选择）：
     1) deepseek/deepseek-flash
     2) glm/glm-5.3-flash
     3) kimi/kimi-k2.6
    /model default 恢复全局配置
```

`/model 2` 与 `/status`：

```text
    本会话模型 → glm/glm-5.3-flash（下一轮生效；/model default 恢复全局）
    …
    run：无 · 状态：空闲
    模型：glm/glm-5.3-flash（本会话）
    主题：textual-dark
```

**override 真的下发到后端**：选完 glm 后再发一句，状态栏的模型字段变成 `glm/glm-5.3-flash`
（来自服务端 `inference_config` 事件），同时该轮因临时环境没有 glm 的 key 而失败：

```text
  █ › 说一句话
    运行失败：Error code: 401 - {'error': {'message': 'Incorrect API key provided: …
  空闲 · 无 run · 端口 57882 · 上下文 15% · glm/glm-5.3-flash
```

（这条 401 是**故意**的探针：它证明 `llm_override` 已生效到 provider 选择这一步；错误里被
上游打码的片段本文档不复述。）

### 3.4 `/setting`：主题切换前后（⑤）

切前（`/setting` 列表）：

```text
    设置（写入 <数据根>/tui/settings.json，不含任何密钥）：
      model     glm/glm-5.3-flash（本会话）   → /setting model 或 /model
      theme     textual-dark（共 21 个内置主题）   → /setting theme
      thoughts  显示思考过程：开   → /setting thoughts on|off
```

`/setting theme 3` 之后：

```text
    界面主题 textual-dark → atom-one-dark（已写入
    /tmp/tlb-tui-cmd-1102140028/tui/settings.json）
    …
    模型：glm/glm-5.3-flash（本会话）
    主题：atom-one-dark
```

`settings.json` 内容（无密钥）：

```json
{
  "theme": "atom-one-dark",
  "show_thoughts": true,
  "model": "glm/glm-5.3-flash"
}
```

主题**确实换了**（不只是打印一行字）：`tmux capture-pane -p -e` 的首行 SGR 背景色

```text
切换前：033 [ 4 8 ; 2 ; 1 8 ; 1 8 ; 1 8 m      （textual-dark  #121212）
切换后：033 [ 4 8 ; 2 ; 4 0 ; 4 4 ; 5 2 m      （atom-one-dark #282c34）
```

### 3.5 重开读回设置（⑤ 的启动读回）

用同一临时根重开（socket `tlbc-1102140028b`，端口 60469），`/status`：

```text
    数据根：/tmp/tlb-tui-cmd-1102140028
    run：无 · 状态：空闲
    模型：全局配置
    主题：atom-one-dark
```

首行 SGR 背景同样是 `48;2;40;44;52`，说明 `settings.json` 在 `on_mount` 被读回并应用。
（这一轮跑的是加了「`/model default` 后清空上一轮模型名」那处小修的最终代码，所以
`模型：全局配置` 而不是上一轮遗留的 `glm/…（全局）`。）

## 4 退出后断言（本批验收要求）

```text
$ pgrep -fl tlb-tui-cmd-1102140028      # 标记用字符串拼接，避免自匹配
(空)
$ ls -la /tmp/tlb-tui-cmd-1102140028/run
-rw-r--r--  1 wuguirong  wheel  0  Nov  2 14:09 tui-sidecar.log      # 没有 tui-sidecar.port
$ curl -s -m 3 http://127.0.0.1:59691/health
{"status":"ok","snn_prefetch":{"enabled":true,"ready":true,"adapter":"snn-prefetch-v3"}}
$ ls -1 ~/.trilobite-dev/tui/sessions/ | wc -l
13
```

- 临时根 `run/` 只剩空的 `tui-sidecar.log`，`tui-sidecar.port` 已随退出删除；
- GUI Host 的 59691 全程未被附着、重启或 kill，`/health` 仍 ok；真实数据根
  `run/sidecar.port` 仍是 59691；
- 真实 `~/.trilobite-dev/tui/sessions/` 文件数 **13**（本批开工前实测也是 13，未增减）。
  任务书里写的基线是 12，与实际不符——按实测记录，差异不在本批产生。

## 5 未验证 / 已知限制

1. **工具卡标题顺序未对齐 GUI**（描述在前、工具名浅灰在后）：`tool_start` 事件没有描述字段，
   改标题需先给事件补字段，否则会推翻已验收的「标题不长成一段话」。本批只做间距。
2. `/model` 选中后的成功链路未在真机跑通：临时环境没有 glm/kimi 的 key，只有 opencode 有；
   成功链路靠 `test_model_selection_sends_llm_override`（断言 `llm_override` 出现在
   `start_run` 的 payload 里）+ 真机 `inference_config` 回显证明，**未验证「换模型后成功出正文」**。
3. `/setting` 只做了 `theme` / `thoughts` 的真机操作；`/setting model` 走的是 `/model` 同一路径，
   真机未单独点过。
4. 状态栏（右下角）显示的仍是**上一轮实际**模型，`/status` 显示的是**下一轮生效**的绑定；
   两者语义不同，界面上未加区分提示（`/model default` 后已不会出现「旧模型（全局）」的自相矛盾）。
5. 本批**不做** a5419a9b 的五项：真实对话工具卡之外的审批 allow+deny、Ctrl-C cancelled、
   退出清理的启动器打印、`--resume` 读回上一轮正文。
6. 一次流程瑕疵：修正测试里 3 处边框断言时用了 `python3 - <<EOF` 直接改文件（违反「改工作区
   必须用 edit_file」的纪律），改动结果已用 `grep -n 'border_top\[0\]'` 复核确认。
