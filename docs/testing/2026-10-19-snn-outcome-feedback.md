# SNN 执行后奖惩验证（2026-10-19）

状态：implemented / experimental。用户要求实际执行后根据本轮结果奖励有效动作、处罚无效动作，并持续纠正。真实模型评价质量、长期保持与跨措辞泛化仍待用户实测，features 不变。

## 行为

- 任务产生可用答复后，当前会话模型额外做一次无工具复盘（最多15秒），参考原任务、SNN结果摘录、答复及最多8条后续工具结果。每个动作必须完整返回 -1/0/+1、理由和可核对引用。
- 奖惩经严格解析后持久化。0、格式错误、引用不符、超时、取消、暂停或关闭期间的结果不自动处罚；同run重复复盘不再次入队。源checkpoint/修订改变时标 stale。
- Rust新增 reinforce：重放执行当时的观察与实际分支，带符号 log-policy 梯度调整64维脉冲读出，L2调整量最多0.02；隐藏层和循环连接不动。不以宿主分数或路由开关冒充权重训练。
- 冻结种子回放、未被纠正在线示范及额外候选检查均保留原有正确步骤，且每个非零信用概率按方向变化，才晋升新checkpoint；冲突/无变化/回放退化保留原权重。
- 负面反馈立即持久暂缓同工作区/完整同任务的执行，逐步启用检查也会检查暂缓状态。对应旧在线示范 superseded，不再作为错误正例阻挡后续纠正；审计和冻结种子不删。新独立示范通过审查、训练、晋升后才解除暂缓。
- 暂缓标记独立于权重，回退/暂停不会清除。权重候选若通过负面更新则移除对应自动执行许可；重启恢复排队任务，复盘中崩溃仅标中断。权重回退会暂停学习。
- 界面区分建议奖惩、等待训练、当前版本已应用、已离开版本和拒绝；奖惩更新纳入训练次数，但不增加独立示范或习惯条数。原SNN结果筛选与历史正文不重放机制保留。

## 证据

后端160 passed：现有SNN、chat run、并发/模型池、压缩/上下文回归135项，加新增25项反馈测试。新测试覆盖逐项/中立/引用与schema拒绝、重复run、暂停/关闭/再开启修订、超时/取消、模型过期、回放退化/无权重变化拒绝、旧在线示范失效和新独立教学恢复、实际run_chat先答复后复盘与下一轮执行拦截。

真实Rust子进程、真实种子checkpoint、隔离临时数据库：

| 独立实验 | 原动作概率 | 反馈后概率 | 旧冻结回放 | 结果 |
|---|---:|---:|---:|---|
| 奖励+1 | 0.9999680519 | 0.9999693632 | 70/70 → 70/70 | 权重变化，晋升、持久化与回退通过 |
| 处罚-1 | 0.9999680519 | 0.9999666214 | 70/70 → 70/70 | 权重变化、移除许可、晋升与回退通过 |

这是分数归一化后的动作概率，不是正确率；种子对该动作已很确信，所以单次变化很小。初始未归一化梯度在该状态受f32精度影响而未测得变化，门控正确拒绝；采用有界归一化方向后两方向均通过。未降低检查要求。

主要命令（工作区绝对路径的 SNN_TEST_WORKER 指向 target/release/act，SNN_TEST_CHECKPOINT 指向 .build/snn-prefetch/policy.json）：

```sh
rtk proxy env SNN_TEST_WORKER=... SNN_TEST_CHECKPOINT=... sidecar/.venv/bin/python -m pytest sidecar/tests/test_snn_feedback.py -q
rtk proxy cargo test --manifest-path experiments/snn-evidence/Cargo.toml --locked
rtk proxy cargo clippy --manifest-path experiments/snn-evidence/Cargo.toml --locked --all-targets -- -D warnings
rtk proxy pnpm --filter ui exec vitest run src/components/settings/SettingsSnnTab.test.tsx src/components/agent/convStorage.test.ts src/components/agent/chatRunClient.test.ts src/components/agent/MessageBubble.test.tsx
rtk proxy pnpm --filter ui build
```

Rust7单元+1进程集成通过，strict Clippy通过。前端96项通过（设置14/历史15/chat17/消息50）；TypeScript及生产构建通过，日志 `.build/snn-prefetch/credit-ui-build.log`。现有Starlette/Browserslist/jszip/chunk警告保留。Impeccable detector返回[]。

截图使用纯组件模拟记录，未连接用户状态API，不代表用户实际训练。宽1280浅色/窄600暗色均无水平溢出，奖惩理由/状态可读：

![模拟数据的奖惩区域](assets/snn-credit/detail-dark.png)

完整夹具截图：`assets/snn-credit/wide-light.png`、`assets/snn-credit/narrow-dark.png`。预览文件、临时服务与有效标签已清理。

## 实际生效与限制

已构建并将新增reinforce组件复制至开发版 `.build/snn-prefetch/reinforce`，现有工具契约/检查点兼容。未重启用户主应用，未把测试轨迹写进用户在线库；完整重启后使用新sidecar。测试中的大模型判断均模拟，未新增外部LLM测试请求，不能证明真实教师评价正确。

一次有SNN执行的正常任务现在通常多一次前置筛选和一次结束复盘。复盘证据有界，不能证明语义正确或用户满意；最终答复不是独立事实来源。只调整读出层、按精确任务/工作区暂缓，自动替代动作参数、跨轮用户显式反馈、拓扑扩容仍planned。当前已发送上下文不能撤回，后续历史继续剔除SNN正文。长期是否减少无用调用需要真实样本验证。
