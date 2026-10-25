# R02：B 查询 A 状态与消息/并发收口

日期：2026-10-25。状态：implemented（自动化）；原生真模型组合验证仍归 R11。

## 实施

- 新增 `companion_task_status`，仅由可信 `inner_b` 运行挂载；tiny/light/full 及项目/工具包重绑共用入口，仍受请求 allowlist 限制。A 和主对话不挂载。
- 省略 task_id 返回最近最多5个任务；指定 task_id 返回最近3条公开A回报（每条2000字）、最近一次运行和最近8个公开工具/生命周期事件。任务状态、运行状态、回报来源和版本分别呈现，不生成完成百分比。
- 数据来自持久任务/消息/run/event，SQLite只读事务内校验归属。目标会话按可信链接限定当前goal/phase，兼容原parent为home的旧任务；普通对话排除自主目标任务。旧阶段和跨目标task_id拒绝。
- 不返回隐藏思考、工具参数、原始工具结果或原始错误。公开A回报仍只是待核验陈述；查询不取消/唤醒A、不消费消息。停止自主运行后，用户仍可查询。

## C01–C04核对

| 项 | 本轮确认 | 剩余验收 |
| --- | --- | --- |
| C01 | 现有Host来源签发、双消息流、幂等/游标/恢复回归继续通过 | 真机来源/列表隔离组合归R11，不据Python自动化改变旧总项 |
| C02 | 独立A/B运行槽、任务作用域、A运行中B答复；无项目工具桥已由R01补齐 | 原生并发/项目隔离归R11；旧“沿用父项目”不恢复 |
| C03 | 可信触发信封、B完整ReAct/回复/派发/等待、A回复抄送 | 真模型分工与原生多轮归R11 |
| C04 | progress/question/result往返与唤醒、用户答复续原任务、完成run恢复不重跑测试通过 | 持续公开进度目前为A阶段回报和工具事件；没有新增隐藏思考摘要，非无限运行或费用预算 |

## 自动验证

- 新查询测试5通过：有界/只读/公开字段、跨目标/阶段拒绝、旧home链接投影、B专属工具装配/allowlist、停止后人工查询、持久恢复不重放。
- 消息/B/A/运行槽/目标会话/查询组合67通过。
- `PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion*.py sidecar/tests/test_run_workspace_context.py sidecar/tests/test_chat_admission.py`：215 passed，6个显式跨语言测试默认skip。
- `cargo test --manifest-path src-tauri/Cargo.toml companion -- --nocapture`：17 passed，1 ignored（跨语言夹具）。
- 本轮无UI改动，未启动真实模型或读写用户运行库。R03的在途取消/修订不由本项代替。
