# A/B 接续、验收与流程重排修复

2026-10-30 BUILD/FIX。对应 `2026-10-30-companion-tui-route-audit.md` 的确认问题。代码 implemented；当前真实模型/原生长任务接续仍 experimental，须加载新 Host/sidecar 后验证。features.json 未改。

## 实现

### 写入回执与项目租约

- 新增持久回执待办 `companion_action_receipts`。动作完成后先记账，同 action_id 对 Host finish 最多重试三次；失败保留待办，由后续工具入口和目标 tick 有界对账。只重试完成回执，不重新执行工具或写入文件。
- 对已有 Host 账本中 **written 且仍持有租约** 的旧动作恢复完成回执，覆盖审计时遗留状态。不会按时间删除 executing 租约，不推断未知外部副作用已完成，不改变目标额度/授权或用户停止。
- 收口失败不会把已完成的正常工具主体改报成“写入失败”；取消时待办仍可恢复。实际工具主体异常保持原异常。
- Rust finish 使用 immediate 事务，先取得写事务再读取动作，避免 deferred 事务在 WAL 下读后升级写入立即失败。完成回执沿原幂等和 written 判定释放租约。

### B 的验收证据与验证复用

- A 事件先筛 tool_end 再取最近32条，保留原 run/seq，不被最后几百条文本/思考流挤掉。
- 同步提供有界命令/用途等输入信息；同名并行调用无法可靠配对时不猜命令归属。长输出保留头尾，以免 pytest 结论在尾部被裁掉。
- 旧任务 revision 的工具回执可用于调查，不能直接作为新版本完成证据。原流程版本检查仍保留。
- B 最近几个有工具结果的轮次可在监控轮之后继续作为历史证据进入上下文，避免最新复审无工具就把前轮验证换成空白。历史条目明确标记，不单独作为当前完成证据。
- A/B 共用验证规则：先核对相关文件/测试/环境变化再选择复测；保留必要的失败诊断、偶发红复测和最终独立验收，列用例名用 collect-only。没有缓存并重放任意 shell 输出，也没有强制跳过应执行的测试。

### 流程与持久任务图

- 完全相同的流程保存为 no-op：不新建版本、不打断原任务、不再公告或重开 completed。独立记录无变更请求的幂等结果，后续新版本发布后重试旧请求仍返回原回执，改同 key 的内容会拒绝。
- 真正修订流程时保留 completed 节点和旧验收证据，不再统一退回 evaluating。
- 对 revision>1 且已有计划的未复审流程，接续时先做一次有界“流程→持久任务图”复审；历史 v2 也会进入这条路径。派发工具和完成入口在复审完成前有相应门控。
- 复审可保留有效成果、只重开明确受影响的 completed 标准、取消过时未完成节点，并为新工作建立准确标题/验收/依赖；新节点和依赖重连、旧节点退休、流程复审回执在同一事务完成。
- 错误节点/依赖、跨范围、当前流程变化均拒绝并回滚；用户暂停、在途 A 和 interrupted 未对账任务不能被退休绕过。未完成对账的节点应先保留，随后走原恢复调查。
- 未把 TUI 的具体新路线硬编码进调度器，也未直接改写运行中的真实任务图。B 将依据已有证据，在新代码首次有效接续时复审并持久同步；模型语义判断仍需原生验证。

## 验证结果

- 写入回执/执行控制首轮：16 passed。
- 流程、及时派发及修复专项：29 passed。
- 后端组合：339 passed / 8 skipped，21.40s。
  `PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion*.py sidecar/tests/test_chat_run_supervisor.py sidecar/tests/test_chat_observer_discipline.py sidecar/tests/test_tools_catalog.py`
- 被跳过的工具桥已显式启用 `TLB_TEST_COMPANION_RUST_BRIDGE=1` 单独运行：8 passed。
- Rust 策略：15 passed / 1 ignored（ignored 是由 Python 启动的桥测试）。
  `cargo test -p tlb-tauri --lib --features source-runtime companion_policy::tests -- --test-threads=1`
- 最终补充禁止退休 interrupted 未对账节点后，两项新增测试文件：12 passed。覆盖回执断线/重启/取消、原写入只执行一次、旧 written 与正在 executing 区分、长 token 尾部、原始证据 seq/结果尾部、历史 B 验证、旧任务 revision、幂等无变更保存、选择性复审、依赖原子回滚、用户暂停与未对账保护。
- 对 12:16 捕获的真实账本副本调用修复后的 evidence：原 A run `168542f3…` 的53条回执进入有界窗口32条（修复前0条），最后原始 seq=5302 保留；24条历史B回执可供复核。仅操作临时副本。
- 新 Host `cargo build -p tlb-tauri --features source-runtime` 成功。既有 Rust unused/deprecated 等警告未顺手修改；后端有既有 Starlette/httpx 弃用警告。
- git diff --check 通过。未修改/提交正在执行任务的 TUI app.py、render.py、launcher、启动脚本或其测试。

一项既有派发竞态测试原来用完全相同正文“更新流程”模拟契约变化，已改成实际改变 approach，继续验证真正变更会挡住旧派发；新增 no-op 保存测试验证相同正文不会误停任务。

## 加载与原生验证

本轮未强制重启正在执行工作的实例，未手工删除真实租约、重放旧 A 结果或提高目标额度。需完整加载新版 Host 和 sidecar 后验证：

1. 旧 written 回执正常收口，后续编辑不再被该租约挡住；未知 executing 保留对账。
2. A 交付后 B 能引用工具证据核验成果，不因长回复丢失测试结果而重跑。
3. 流程修订后先公开一次计划复审，保留仍有效成果，取消或重排过时 Host 必经链，把新启动器等工作放入正确节点；任务图与实际派单一致。
4. 只有相关改动、失败、新标准或证据缺失时复测；检查真实模型是否仍有无价值重复。自动测试不代替此项长任务行为验收。
