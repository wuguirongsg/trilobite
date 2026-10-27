# 伙伴状态读取 500 修复

日期：2026-10-27。状态：implemented，接口回归通过；运行中的 Python sidecar 需重启加载。features 不变。

## 原因

实际 sidecar 日志在 21:18–21:22 连续记录 `/internal/companion/desire` HTTP 500，异常链为 `get_desire → goal_state → GoalDecisionStore.snapshot`，末尾为 `AttributeError: 'dict' object has no attribute 'append'`。

`snapshot()` 的外层 `result` 用于累积决定列表，内层却又用 `for result in group` 遍历候选评测。评测组非空时，外层列表被单条评测字典覆盖，随后 `result.append(data)` 抛错。旧测试只提供空的 evaluations，没有覆盖该分支；归档记录仍需在状态中显示，因此旧候选也会触发。

实际用户库只读确认存在 validated 候选，baseline/candidate 两组均为列表。没有修改真实数据库、目标开关、批准或历史。

## 修复及证据

- 内层变量改为 `evaluation`，保留外层结果列表、4000 字符输出裁剪和候选公开字段边界；没有用异常吞噬隐藏故障。
- 新增 validated/failed 两种有评测结果的接口回归，覆盖全局 home 和按目标会话的状态读取；同时核对多个决定保留、输出裁剪、before/after 不泄露、数据库原评测不被改写。
- 新测试在修复前两项均复现 500；修复后提案/决定/按目标启停/会话组合 66 passed。
- 将实际用户候选的 manifest 只读取出，放入临时测试库，通过新的 Python 进程调用真实 FastAPI 路由，HTTP 200、目标数量 2、validated 与 baseline/candidate 信息保留。未启动模型或执行真实目标，临时库已清理。
- git diff --check 通过。只改 Python 和测试，不需要重建 Rust 或前端。

## 加载与复测

重启 Python sidecar，或完整重启开发应用后，再查看目标管理/目标会话状态。目标、任务、历史和评测保留，无需清库。自动测试不是已运行原生进程完成热更新的证明。
