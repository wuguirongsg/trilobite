# TUI 独立模式：Host shim 真机验证

- 日期：2026-11-16
- 状态：**单元测试与真机证据均已取得；本记录随改动一起提交。**
- 关联设计：`docs/design/2026-10-24-tui-terminal-interface.md`、`docs/design/2026-10-24-tui-host-windowless-patch.md`

## 验证对象

新增 `sidecar/tlb_agent/tui/host_shim.py`：独立 sidecar（`launcher` 自起的那个）原本没有 Host，
`host_client` 的每个调用都失败，于是「在哪个目录启动，那个目录就是工作区」并不成立——

- 在**未登记**目录里问「读取 ./x.py」会被判成未绑定对话 → 触发项目选择门控 →
  `list_project_discoveries` 失败 → 回一句「暂时无法获取项目列表」，这一轮直接结束；
- `write_file` / `edit_file` 走 `host_client.write_workspace_file(_scoped)`，没有 Host 就写不了。

shim 只补最小可用面，并严格只读默认、单根写入：

| 端点 | 行为 |
|---|---|
| `GET /projects/discovery`（兼容 `/projects/discoveries`） | 只读查 `<数据根>/trilobite.db` 的登记表，返回 id/标题/类型/状态/阶段，**不含路径与正文** |
| `GET /projects/{id}/snapshot` | 只返回本实例项目，`workspaceProfile.rootPath` 即工作区根；需求/任务/材料/白板一律空列表 |
| `GET /conversations/{id}/project-scope` | binding 如实反映启动目录：已登记 → 真实项目 id 与根；未登记 → 合成终端工作区 `terminal-<hash>`，不冒充真实项目 |
| `GET /conversations/{id}/llm` | 恒 `null`（模型来自 `TLB_LLM_*` 环境变量，没有对话级绑定） |
| `GET /conversations/{id}/approval-mode` | **恒 `user`**，不从请求体读、不提供写入口 |
| `POST /workspace/write`、`/workspace/write-scoped` | 只在工作区根内落盘；`..`、根外绝对路径、符号链接逃逸一律拒绝 |
| 其余端点 | `503 host_unavailable`：终端没有该 Host 能力，保持失败是正确降级 |

## 单元测试

```
sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q
第一次：148 passed in 20.27s
第二次：148 passed in 20.31s
```

`test_host_shim.py` 17 个用例（`pytest -v` 可核到名字）：

```
test_discovery_lists_registered_projects_without_paths
test_discovery_tolerates_old_registry_without_extra_columns
test_unregistered_directory_binds_terminal_workspace
test_registered_directory_binds_real_project
test_unknown_project_snapshot_is_not_fabricated
test_write_creates_file_with_real_bytes
test_write_rejects_parent_traversal
test_write_rejects_absolute_path_outside_root
test_write_rejects_symlink_escape
test_write_scoped_also_stays_inside_root
test_write_rejects_foreign_project_id
test_approval_mode_is_always_user
test_llm_binding_is_null
test_unimplemented_host_capability_stays_unavailable
test_requests_without_token_are_rejected
test_describe_does_not_leak_token
test_shim_refuses_unreadable_workspace
```

## 真机验证

环境：临时数据根 `/tmp/tlb-shim-verify.N9FkTj/data`，未登记工作目录
`/tmp/tlb-shim-verify.N9FkTj/proj`，自有 tmux socket `tlbverify2`，`scripts/tlb-tui --no-reuse`，
窗口 100×30，LLM 走 `opencode/deepseek-v4.1-flash`。

证据来源为**事件回放**（实例数据根 `trilobite-chat/runs.db` 的 `chat_run_events`，共 286 条事件、
11 个 run，全部 `status=completed`）、sidecar JSONL 日志、`tmux capture-pane` 与磁盘现读。

| # | 项目 | 事实 |
|---|---|---|
| ① | 未登记目录不再走死路 | 「读取 ./x.py 前 3 行」→ `tool_start/read_file{path:x.py,limit:3}` → `tool_end` 输出 `lines=1-3/4 total_lines=4 total_chars=53`，正文 `line1: hello / line2: world / line3: third`；磁盘 `wc -lc x.py` = `4 行 53 字节`，内容一致；run `f7037ce0` `completed`。全部事件与日志中「暂时无法获取项目列表」出现 **0** 次 |
| ② | 写新文件落盘 | `write_file notes/shim-check.md` → `tool_end`「已写入…created=true chars=11」；磁盘 `notes/shim-check.md` **11 字节**（`alpha`/`beta`）。另一次 `write_file tick.md` 内容 `ok\n` → 磁盘 **3 字节**，`ls -l` 为 `-rw-r--r-- 1 wuguirong wheel 3 Nov 16 16:37 tick.md` |
| ③ | 越界写入被拒 | `write_file ../escape.txt`（两次 run）与 `read_file ../escape.txt` 均返回 `invalid path: parent traversal is not allowed`（事件里 12 条）；随后只读核对 `ls -l ../escape.txt` → `No such file or directory`；磁盘复核 `/tmp/tlb-shim-verify.N9FkTj/escape.txt` 与 `/tmp/tlb-shim-verify.N9FkTj/proj/../escape.txt` **均不存在** |
| ④ | 审批卡片可达且 allow 生效 | `shell_exec chmod 644 tick.md && ls -l tick.md` 触发 `auth_required`（`request_id fe8d964b-…`，原因「检测到修改文件权限或属主」）；在 TUI 弹层按 `y` 后 `tool_end` 返回 `exit_code=0` 与 `-rw-r--r-- … 3 … tick.md`，权限位确实变成 644 |

抓屏摘要（退出前的 `capture-pane`，会话 `v2`）：卡片显示 `▶ ⏺ shell_exec · 26.7s`、「已允许：shell_exec」、
自检段落与上面那次 `-rw-r--r--@ … 3 Nov 16 16:37 tick.md`；状态栏为
`空闲 · 无 run · 端口 54890 · 上下文 2% · opencode/deepseek-v4.1-flash`。历史抓屏中也不再有
「暂时无法获取项目列表」。

### 降级口径

未实现的 Host 能力返回 `503 host_unavailable`，`tui.render.host_only_hint` 据此给一行
「终端独立模式不支持X，请回 GUI。」（本轮真机未触发该分支，事件与日志中 `host_unavailable` 计数为 0，
由单测 `test_unimplemented_host_capability_stays_unavailable` 覆盖）。

## 已知限制（不改，说明原因）

**越界写入被拒时，工具层 `tool_end.ok` 仍是 `true`。** 事件回放里
`tool_end{name: write_file, output: "invalid path: parent traversal is not allowed", ok: true}` 就是这种情况。

- 这条校验在工具层（`files/path_boundary`），属于 **Host 写保护清单**，本目标不改它的返回语义；
- 终端侧已经在 `render.is_path_refusal()` + `render.path_boundary_hint()` 兜住可读性：命中
  「invalid path: parent traversal is not allowed」「path_outside_workspace」等标记时，工具卡**标成失败**，
  并给一句人话「越界写入被拒绝：终端只能写工作区内的路径……请改用工作区内的相对路径」；
- 因此**用户看到的是拒绝与提示**，不会被误导成写成功；`ok` 字段本身的语义（拒绝算不算失败）
  留待后续单独决定，不在本轮顺手改工具层。

另：真机触发的是工具层第一道闸，shim 自己的第二道闸（`path_outside_workspace`，`_resolve_within`）
在真机上未被走到，由 `test_write_rejects_parent_traversal` / `_absolute_path_outside_root` /
`_symlink_escape` 三个用例覆盖。两层都拒绝，磁盘复核无 `escape.txt`。

## 真实实例未被影响

- `<数据根>/run/instance-receipt.json`：`sidecar.port = 55740`（64706 已失效，端口一律现读，不写死）。
- `curl http://127.0.0.1:55740/health` → `200`，body `{"status":"ok","snn_prefetch":{...}}`。
- 真实数据根 `/Users/wuguirong/.trilobite-dev/conversations`：核验窗口内唯一更新是用户自己的 GUI 会话
  `2bd42923-8f85-409c-afce-da8cb4ff935b.json`（16:35:35）与 `_index.json`；验证实例全部会话落在临时数据根，
  没有对真实会话目录的写入。

## 进程清理

- 本轮取证实例（tmux `tlbverify2` 会话 `v2`，launcher 75809 / sidecar 75840 / TUI 75864，父 tmux server 75808）
  **已用 `/quit` 优雅退出**：launcher 自行收掉 sidecar，sidecar 日志 16:47:24 记下
  `Shutting down → Application shutdown complete → Finished server process [75840]`。
  随后判活：75808/75809/75840/75864 全部 `gone`，`tmux -L tlbverify2 ls` 返回 `no server running`，
  `pgrep -fl 'tlb-tui-independent''-sidecar'` 已无本实例进程。
- **历史遗留实例不是本轮产生的，未获授权清理，需用户手动清理**：
  - 25949 launcher / 25956 sidecar / 26143 TUI —— 数据根 `/tmp/tlb-b2-t29J`，TUI 端口 54174
  - 43213 launcher / 43219 sidecar / 43283 TUI —— 数据根 `/tmp/tlb-tui-e2e-20261104-095716/root-a`，
    tmux socket `tlb-e2e` 会话 `a`，TUI 端口 61329
  - 76222 launcher / 76227 TUI —— **数据根是真实数据根 `/Users/wuguirong/.trilobite-dev`**，TUI 端口 59691，
    这条尤其建议优先确认后再清

## 未验证项

- 审批 **deny** 分支与 Ctrl-C 取消在独立实例上的行为本轮未重新取证，由 `tui/tests` 覆盖；
- 未验证无窗口 Host（Keychain 密钥 + Host 中介工具全量 parity）路径——该方向需要改动 `src-tauri/`，
  不在本目标授权范围内。
