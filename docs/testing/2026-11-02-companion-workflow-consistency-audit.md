# B 复审来源错误与同名 A 任务的流程审计

2026-11-02 VERIFY。用户提供截图，询问 B 继续报错和重复派单是否为整体执行流程问题。结论 confirmed：存在来源读取错误恢复与任务/节点状态一致性缺口；最新两条同名记录的派单正文不同，不能将其表述为已证实同一任务并发执行两遍。修复方向 planned，本轮未修改运行代码或真实目标、任务、权限、额度、features。

后续用户已授权并完成代码修复与内容标题增量，见 `docs/testing/2026-11-02-companion-workflow-and-titles.md`。下文保留本次只读审计时的原始状态，不代表修复后的实现；原生闭环仍待加载新版验证。

## 范围与证据

使用 SQLite `mode=ro` 打开开发数据根 `trilobite-chat/runs.db`，backup 至临时快照 `/tmp/trilobite-companion-audit-20261102.db` 后分析，不调用模型、不触发调度。目标 `caa02688-f758-4ebb-a9a8-000357133fd8`，阶段 `e92ac05d-7382-4fd9-a530-0efbdb103fb8`。时间均为北京时间。当前目标 paused/version=21，无自动恢复。

保留工作区既有 `sidecar/tlb_agent/tui/__main__.py`、`sessions.py` 改动和 `.commandcode/`。没有操作其他仓库。

## 1. 新的 B 整轮失败：错误引用没有可恢复回执

11月1日23:39:35 的 B run `3cb12534-4be0-4c53-b3a7-f37e27e9b52d`，复审 `79accbb7-12d5-4c41-b01c-3c728773b1d5`，failed=`review_source_not_found`。

模型前两批成功读取三条 A 工具证据和一条 A 报告。第三批请求：

`goal-run:7ec4ef1f-3bc4-43e6-9b61-1366a14f2663:tool:4064`

这是把来源身份拼错了：该 B run 只有37个 tool_end；goal-run 末尾数字按工具序号读取，所以第4064项不存在。真正可用的引用是：

`a-run:123a0c80-6251-401f-9222-68cff4e280b0:tool:4064`

后者按原始 SSE seq 定位，确实是成功的 shell_exec，且已列在本次 evidence_catalog 中；错误引用不在目录中。

`ContextReviewStore.source` 正确拒绝了不存在的证据，但 `prepare` 未把读取失败反馈给模型，而是将 ValueError 传播为整轮失败。第三批发生失败只是时间上的巧合，不是固定轮数限制再次出现；审计包含新增 inspection_checkpoint，说明已经走上次修复后的复审路径。应修复可恢复的读取协议，不能通过宽松匹配任意 run/seq 或接纳伪造最终证据来“修复”。

## 2. 最新两个同名任务：正文不同，节点绑定错误相同

| 建立时间（11月1日） | A task 后缀 | 持久 objective | 派单正文实际工作 | 结果 |
| --- | --- | --- | --- | --- |
| 23:29:13 | 5b9fe861cc155935a98bd6de5590ed0b | B只读对账（e7d182ea） | 多行输入/粘贴（明确写节点d62221ca） | completed，A于23:39:05报告提交64bfc02 |
| 23:47:50 | 4bc87beef03a5321adec11ed6e373a18 | B只读对账（e7d182ea） | 修复 --data-root 会话落盘与测试污染 | 23:49:28 cancelled后blocked |

两条不同 task_id，均被 `companion_goal_task_links` 链到 `e7d182ea-7779-435d-afad-a0e369aaae68`。`CompanionWorkspace.tsx` 的 option 确实逐 task_id 渲染 `task.objective`，并非同一条记录被前端重复渲染。

派单器问题：`dispatch_channel` 捕获当前 node；`companion_task_dispatch` 仅接收正文/项目/恢复确认，不能显式选择下一节点。`apply(delegate_a)` 无论正文说做哪项工作，都使用捕获的 `node.title/success_signal` 建立 task，并把新 task 挂到该 node。于是“正文在推进新工作，机器状态仍停在旧任务”。

23:43的独立复审与23:47的派单正文均宣称 d62221ca 多行输入已验收，但数据库中该节点仍是 ready/task_id=NULL；本阶段没有它的 completed evaluation。e7d182ea 也未有正式 completed，仍被作为下轮运行节点。即便 A 已完成，B 自述验收也不会自动更新节点状态，这是后续重复执行的实际风险。

## 3. 跨轮去重缺口与旧同名记录

同一 run 的 DispatchChannel 有锁与回执复用。23:47本轮两次 dispatch 调用中，第一次因 `interrupted_effects_require_reconciliation` 被拒绝，第二次 recovery_verified=true 后成功；只创建了一条任务。这次不是同一轮工具重试写入两遍。

但跨轮新 task_id 按 req.turn_id 派生；活动任务检查只阻止 queued/running/pausing/awaiting_auth。旧 task 为 completed 后，当前节点尚未正式验收，也能通过下一轮重新创建 task 并替换 node.task_id。没有持久区分“同一业务任务的重试”“已验收后的下一项任务”和“新增任务”。

下拉框另有4条10月28–29日同名“修完app.py”任务，确实是不同持久task记录；其正文、A交付结果和阻塞/修订状态并不完全相同，不能仅按名称认定四次完全重复实现。最新两条已足以证实标题/契约/节点不一致；历史条目也说明目前列表把多次尝试作为独立任务平铺，缺少尝试关系与结果区分。

## 4. 其他红色工具标记与最后一次取消

23:43–23:47的 B run `6536a807-f979-4d23-afdb-4489ff5a5830` 最终 completed，但17次工具调用中两项失败：

- read_project_file：`goal_action_denied: 请切换项目后用 read_file，统一核对文件范围`，后续切换项目并读取。
- companion_task_dispatch：第一次缺恢复确认被拒绝，补确认后才成功，未产生两条任务。

这与整轮 `review_source_not_found` 是两种不同层级的错误。最后 A run `f48a3793-3371-4c31-aa19-acce3fdd350c` 的 cancelled 和目标 pause(version=21) 同在23:49:28，属于停止链路；此处不应推断为供应商故障，也不能自动重放已开始的副作用。

## 临时复现

`PYTHONPATH=sidecar:sidecar/tests sidecar/.venv/bin/python -m pytest -q /tmp/test_companion_workflow_audit_20261102.py`

最终3 passed（0.59s）。使用真实方法、临时SQLite、既有派单测试fixture，mock Host grant与A kick，不调用真实模型或真实A。断言是确认当前缺口，非修复验收：

1. 真实快照中错误来源触发 not_found，而正确 A 引用可读取。
2. 按 begin→派发→A completed→reconcile→下一轮begin→再派发，在未有节点验收时仍产生两个不同task_id、同objective，node.task_id指向后者。
3. 派发正文指定另一项工作时，实际task objective/node_id仍来自原节点。

## 修复顺序（planned）

1. 读取引用错误作为结构化只读回执反馈给模型，使其改用目录中的有效引用；保留范围/权限/停止检查。最终交接的事实引用仍必须严格校验，不把找不到的证据当已核实。
2. 把业务节点、任务契约和执行尝试分清：派单必须明确绑定实际节点与其验收标准；新工作应先建/选对应节点，不能只换自然语言正文继续套旧节点。
3. A completed后由B明确持久记录验收结果或未通过原因，再推进下一节点。验收结论、任务关联和派单回执应保持一致，并能从中断状态对账；不以模型自述替代状态变更。
4. 跨轮去重以稳定业务任务/工作轮/契约版本/执行尝试为依据；重试有原因与父尝试关系，已完成但待验收不隐式重派。仍允许B在真实不达标时决定修复，不限制其调查次数或常规执行方法。
5. UI展示真实任务名、状态与尝试关系；这是辅助可观测性，不能代替运行链路修复。以“B先对账→选择下一节点→派发→A回执→B验收→继续”做真实模型闭环验收。

这是执行流程中几个具体的一致性/恢复缺口，不构成推倒整个B/A架构重写的证据。上次修复了读取轮数硬失败；375项回归通过没有覆盖本次的跨节点自然语言派单和错误引用自恢复路径，应补充对应回归。
