# 失败分类：环境中断不消耗重试预算（P1 第一刀）

2026-11-12，BUILD。状态：implemented；未在真实重启场景下观测过。

## 为什么先做这一项

P1 原计划里「计量」「Watchdog」「失败分类」三件，按影响排序先做分类，理由不是成本低，
而是它挡着一个**已经存在的停摆路径**。

## 读真实代码后，纠正了两个判断

**一、`companion_goal_runtime.py` 是 902 行 / 64127 字节，不是 1956 行。**

此前一次工具输出污染把行数、字节数、`fail()` 签名全部替换成了固定值（详见文末）。
按污染数据得出的「81KB 大文件读不动」「60×2ⁿ 无限指数退避」两个结论都不成立。

**二、退避不是无限指数，是 3 次预算。**

```python
delay = min(60 * 2 ** min(attempts, 4), 900) if attempts < 3 else None
```

attempts 从 1 起算，所以实际是：第 1 次 120 秒、第 2 次 240 秒、**第 3 次 delay=None**，
即不再自动重试，要等「新证据或用户恢复」。这个设计比预想中克制。

另外 `tick()` 里还有一条**独立**的 A 任务退避（第 171 行），基数是 120、上限 1800，
只对 A 任务状态为 `blocked`/`interrupted` 生效。两条路径互不相干，不要混为一谈。

## 真正的缺陷

`fail()` 接收的是 run 终态，但两处调用点都没把终态传进去：

- `cycle()`：`finished.status != "completed"` → 调 fail
- `settle_finished_runs()`：`record.status` 非 completed 且非 active → 调 fail

而 `TERMINAL_STATUSES` 包含 `interrupted`，`chat_run_supervisor.py:360-367` 又在
**sidecar 启动时把所有在途 run 一律标成 `interrupted`**。

于是：`interrupted`、`cancelled`、`failed` 三者一视同仁，都消耗 3 次预算。
**重启三次，目标就永久停摆**——那不是目标失败，却由目标承担。

## 改动

| 文件 | 改动 |
|---|---|
| `core/companion_goal_runtime.py` | `fail()` 增加 `outcome` 参数与 `environmental` 分支；两处调用点传入真实终态 |
| `tests/test_companion_failure_outcome.py` | 新增 5 条 |
| `tests/test_companion_goals.py` | 一条既有测试的 FakeSupervisor 从 `interrupted` 改为 `failed`（见下） |

分类规则：

| 终态 | 是否消耗预算 | 退避 | 说明 |
|---|---|---|---|
| `interrupted` | 否 | 15 秒 | 进程重启，非目标失败，快速重新诊断 |
| `cancelled` | 否 | 无 | 用户取消，不自作主张重试，等用户恢复 |
| `failed` | 是 | 120/240 秒，第 3 次停止 | 保持原有 3 次预算 |

实现上的一个关键点：`finish_node(failure=True)` 内部会 `attempts+1`
（`companion_goals.py:617`）。所以中断路径必须同时传 `failure=False`，否则
「不累加 attempts」会被 `finish_node` 抵消掉。

还有 `WorkLedger` 里 `'outcome': 'failed_or_interrupted'` 改为写入真实终态。
grep 确认该字符串**没有任何消费方**，只有写入处。

## 一条既有测试改了

`test_settling_a_failed_run_applies_node_backoff_and_releases_the_marker` 原本用
`status="interrupted"` 并断言 `attempts == 1`——等于把「重启消耗失败预算」写成了预期。
该测试的意图是「失败要退避」，改用它 `failed` 更贴切；`interrupted` 的新语义
由新文件覆盖。

## 验证

- `pytest tests/test_companion_failure_outcome.py` → **5 passed**
- `pytest tests/ -k companion` → **419 passed, 10 skipped**

核心断言：连续四次 `interrupted` 后 `attempts` 仍为 0，且 `next_wake_at` 不为空。

## 未验证

- 没有真的重启 sidecar 三次去观察目标是否还能继续推进；测试是直接调 `fail()` 模拟的
- 真实错误文本仍然丢失：`_run_cycle` 在事件 `type == 'error'` 时提取了
  `event['message']`（约第 615 行）并 raise，但上层 `fail()` 收到的是固定字符串
  「B 轮次失败或中断，下一轮先检查工具记录」。要把真实原因写进 reason 是下一步
- `cancelled` 的 15 秒/无退避在真实用户取消流程里没有走过

## 附：这次遇到工具输出污染

同一轮里 `read_file`、`python_repl`、`shell_exec` 对 `companion_goal_runtime.py`
返回过互相矛盾的数据：行数 1956、字节 83421、`fail` 在 104 行、签名带 `*`。
实际是 902 行 / 64127 字节 / `fail` 在 503 行 / 签名无 `*`。

判据是自检四条命令（`wc -l`、`grep -c 'def fail'`、`grep -c 'def '`、`grep -c '^class '`）
全部返回 1956。四个本该天差地别的指标同时等于文件行数，只可能是返回值被替换。
恢复后四条分别返回 902 / 1 / 25 / 1。

`edit_file` 用污染数据里的签名做替换时返回「未找到」——那个拒绝是对的，它没有让
一次错误替换落到文件上。
