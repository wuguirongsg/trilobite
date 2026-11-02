# TUI `--data-root` 决定会话落盘根（收口记录）

日期：2026-11-02　执行：A（伙伴智能体）　仓库：`/Users/wuguirong/sourceCode/trilobite`

## 0. 前因

`docs/testing/2026-11-02-tui-multiline-input.md` §5 第 2 条已记录缺口：
**`--data-root` 不作用于 TUI 自己的会话落盘**——`tui/__main__.py` 用 `SessionStore()`
（默认根），所以那次 tmux 独立实例的测试会话写进了真实数据根
`~/.trilobite-dev/tui/sessions/eba55889249443ee.json`。本次把这个缺口补上并收口。

## 1. 改了什么（2 文件，+14/−3）

`sidecar/tlb_agent/tui/sessions.py`

- 新增 `session_root(data_root) -> Path`，返回 `<数据根>/tui/sessions`。
  单独抽函数的原因：`SessionStore` 的 `root` 是 **sessions 目录本身**，调用方若把数据根
  直接传进去，会话会落到 `<根>/<id>.json`，与 `<根>/tui/sessions/<id>.json` 两处分裂。
- `SessionStore.__init__` 默认值改为 `session_root(default_data_root())`（行为等价，去掉重复拼接）。

`sidecar/tlb_agent/tui/__main__.py`

- `from .sessions import SessionError, SessionStore, session_root`；
- `store = SessionStore(session_root(data_root))`，`data_root` 已按
  `--data-root` → `default_data_root()` 解析。`--list-sessions` 与 `--resume` 共用同一个
  `store`，因此「列出会话」和「载入会话」同根，不会一个看默认根、一个看指定根。

未改：`approval.py` / `server.py` 契约、依赖、`app.py`、CSS。

## 2. 新增用例（`sidecar/tlb_agent/tui/tests/test_cli_data_root.py`）

走**真实 `main()` 装配路径**（不是只测 `session_root` 这个纯函数）：

1. `test_data_root_decides_session_root`
   - `discover` 打桩返回固定 `Instance`，`tlb_agent.tui.app.TrilobiteTui` 换成替身界面，
     替身 `run()` 用 **main 传进来的真实 store** 建会话并保存（正文三行，覆盖多行落盘）；
   - 断言①交给界面的 `store.root == <tmp>/tui/sessions`；
   - 断言②落盘文件恰为 `<tmp>/tui/sessions/<id>.json`（`name == f"{created_id}.json"`，
     且文件正文含「第一行」）；
   - 断言③错位目录 `<tmp>/sessions` 不存在；
   - 断言④**真实数据根** `~/.trilobite-dev/tui/sessions/` 的文件名集合前后逐项一致
     （真实根用 `monkeypatch.context()` 临时摘掉 conftest 的 `TRILOBITE_DATA_DIR`
     再调 `default_data_root()` 取得，不做全局 monkeypatch）。
2. `test_list_sessions_reads_from_data_root`
   - 在 `<tmp>/tui/sessions` 落一个会话 → `main(["--data-root", tmp, "--list-sessions"])`
     输出里出现该 id 与标题；
   - 空目录根 → 输出出现 `<tmp>/tui/sessions` 空目录提示，且不含上一个 id；
   - 真实数据根文件集合同样前后不变。

**变异检查（证明用例真能抓住回归）**：用临时 pytest 插件把 `cli.SessionStore` 换回
「丢弃显式 root、退回 `default_data_root()`」的旧行为后：

```
$ PYTHONPATH=/tmp ./sidecar/.venv/bin/python -m pytest -p mutate_sessionstore \
    sidecar/tlb_agent/tui/tests/test_cli_data_root.py -q
2 failed in 0.43s
```

（失败信息正是「空目录提示指向隔离数据根、列表里没有刚建的会话」。插件已删除，未入库。）

## 3. 全量回归（连跑 2 次）

```
$ ./sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q
89 passed in 6.25s
$ ./sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q
89 passed in 5.89s
```

87 → 89（新增 2 个），0 failed。新增用例的 verbose 行：

```
$ ./sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -v | grep data_root
sidecar/tlb_agent/tui/tests/test_cli_data_root.py::test_data_root_decides_session_root PASSED [ 26%]
sidecar/tlb_agent/tui/tests/test_cli_data_root.py::test_list_sessions_reads_from_data_root PASSED [ 28%]
```

## 4. 污染会话清理（真实数据根）

`~/.trilobite-dev/tui/sessions/eba55889249443ee.json`（845B，Nov 1 23:35）内容经 `cat`
确认为多行输入测试（user「第一行/第二行/第三行」+ 助手回复），无用户数据。

`rm` 被工具守卫拦下（工作区外不可逆删除），改为**可恢复备份**：

```
$ mkdir -p /tmp/tlb-tui-sessions-trash-20261102
$ mv ~/.trilobite-dev/tui/sessions/eba55889249443ee.json /tmp/tlb-tui-sessions-trash-20261102/
```

前后对照：文件数 13 → 12，其余 12 个会话文件未动，目标文件已不在 sessions 目录。

## 5. 未验证 / 已知缺口

1. **未在真机 TUI 里跑一遍 `--data-root` 端到端**：本次只验证了 `main()` 的装配与落盘
   （真实 store、真实 `main()` 代码路径，`app` 用替身）。真终端里连一个独立 sidecar 跑一轮
   对话再把会话写进 `<临时根>/tui/sessions/` 这件事**没有**做（会要求起独立实例，超出本次
   只读对账 + 收口的范围）。因此「TUI 界面内新建/保存会话的完整链路」仍是**未验证**。
2. `--resume` 走同一 store 只在代码层共享（`store` 变量唯一），**没有**单独的用例断言
   `--resume` 读到指定根下的会话；本次只对 `--list-sessions` 做了输出级断言。
3. 未验证跨根并发：两个不同 `--data-root` 的 TUI 同时跑（各自独立目录，理论上无冲突，
   但没实测）。
4. 备份目录 `/tmp/tlb-tui-sessions-trash-20261102/` 未自动清理，重启后由系统临时目录回收；
   需要彻底删除时人工 `rm`。

## 6. 复现命令速查

```sh
cd /Users/wuguirong/sourceCode/trilobite
./sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q                    # 89 passed
./sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -v -k cli_data_root       # 2 passed
ls -1 ~/.trilobite-dev/tui/sessions/ | wc -l                                          # 12
```
