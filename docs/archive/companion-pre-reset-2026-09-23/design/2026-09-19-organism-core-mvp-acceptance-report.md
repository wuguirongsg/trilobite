# OrganismCore V1 MVP 验收报告

- 日期：2026-09-19
- 状态：**待用户验收**（executor 不自评通过）
- 关联需求：REQ-ORG-RECOVERY、REQ-ORG-PARTICIPATION、REQ-ORG-MVP-VERIFY
- 设计依据：`docs/design/2026-09-12-organism-core-v1.md` §12.3（L275）、§14（L317）、§15（L332/L356）
- 代码分支：`feat/conversational-analysis`

> **纪律声明**：本报告如实覆盖成功与失败，不挑选成功 seed；不声称统计优越性（该 gate 不含）；
> 不把「接入 SNN」等同于「SNN 必要性」。真机杀进程验收由用户执行。

---

## 1. 本轮完成的三项

### 1.1 restart-recovery（REQ-ORG-RECOVERY）

**实现**：`service.py` 新增 `_recover_interrupted()` / `_retry_interrupted()` 启动恢复编排；
`store.py` 持久化 Decision 的 `eligibility` 与 `input_snapshot`，使重启后可判定「本 episode 是否已学习」。

**行为**：

| 场景 | 行为 |
|---|---|
| 重启时发现 `running` 状态的 episode | 恢复为 `interrupted`，不留在 running |
| 只读动作（SAMPLE / COMPARE / REVISIT） | 允许按原 episode 重试**一次** |
| INVESTIGATE | **不自动重试**（非幂等） |
| 已学习 / 已有 probe 的 episode | 不重试 |
| 恢复后迟到的结果 | 直接丢弃，不重复结算 |
| checkpoint 缺失或哈希不匹配 | 退回上一个健康 checkpoint |
| 没有真实结果 | **绝不产生 LP**（reward 不虚构） |
| 重复投递同一结果 | `updates.episode_id UNIQUE` 阻止重复加权 |

**测试证据**：`tests/test_organism_recovery.py`，15 个用例全通过：

```
test_restart_marks_running_episode_interrupted
test_interrupted_episode_is_not_left_running
test_idempotent_action_is_queued_for_retry
test_investigate_is_never_retried
test_already_learned_episode_is_never_retried
test_episode_with_existing_probe_is_never_retried
test_retry_executes_exactly_once
test_late_result_is_discarded_after_recovery
test_restart_without_previous_episodes_is_a_noop
test_paused_flag_survives_restart_with_recovery
test_corrupt_checkpoint_falls_back_to_previous
test_recovery_is_idempotent_across_two_restarts
test_all_idempotent_actions_are_retryable[sample|compare|revisit]
```

### 1.2 participation-verification（REQ-ORG-PARTICIPATION）

**实现**：新增 `participation.py`，把已有反事实重算能力（`learning.distribution`，不推进真实网络）
组装为纯函数验证工具；`service.verify_participation(episode_id)` 暴露接口。

**唯一合法通过标准**（§14 L317）：
> 因果链 `输入状态 → 脉冲 → 选择分布 → 采样动作 → 工具执行`，**删除脉冲输入后分布有变化**。
> **显示脉冲波形本身不算通过。**

**测试证据**：`test_organism_participation.py`（14 例）+ `test_organism_participation_service.py`（7 例），
全通过。含 `test_participation_is_not_shown_by_raster_alone`（显式编码「波形不算通过」）
与 `test_verify_participation_does_not_advance_network` / `does_not_mutate_weights`（验证不产生副作用）。

### 1.3 mvp-verify（REQ-ORG-MVP-VERIFY）

本报告即该需求产出。

---

## 2. 实验发行配置

| 项 | 实测 | 结论 |
|---|---|---|
| 可选依赖组 | `sidecar/pyproject.toml` L41：`organism = ["torch>=2.14,<3", "snntorch>=1.0,<2"]` | ✅ 可选，非默认 |
| 缺依赖行为 | `policy.py` L32/47、`snn_policy.py` L57 抛 `OrganismDependencyError` | ✅ 不静默用规则冒充 SNN |
| lifecycle | 缺依赖时 `lifecycle=unavailable` + `reason` 字段 | ✅ 显示 unavailable 而非崩溃 |
| 本机依赖 | torch 2.14.0 / snntorch 1.0.0 均已安装 | SNN 测试**未被跳过** |

---

## 3. 实验室闭环对照（真实数据，10 seed）

`lab_loop.run_comparison(seed, max_probes=60)`，四种策略：learned / frozen / linear / random。

| seed | learned mean_reward | frozen | linear | random | learned policy_delta |
|---|---|---|---|---|---|
| 1 | 0.0436 | 0.0436 | 0.0472 | **0.0607** | 0.0165 |
| 2 | 0.0506 | 0.0506 | 0.0529 | **0.0550** | 0.0255 |
| 3 | **0.0590** | 0.0590 | 0.0530 | 0.0334 | 0.0406 |
| 7 | 0.0454 | 0.0454 | **0.0571** | 0.0430 | 0.0185 |
| 11 | 0.0465 | 0.0465 | 0.0580 | **0.0613** | 0.0198 |
| 42 | 0.0355 | 0.0355 | 0.0474 | **0.0493** | 0.0091 |
| 99 | 0.0561 | 0.0561 | **0.0576** | 0.0470 | 0.0204 |
| 123 | **0.0594** | 0.0594 | 0.0592 | 0.0440 | 0.0207 |
| 777 | 0.0481 | 0.0445 | 0.0516 | **0.0576** | 0.0187 |
| 2024 | 0.0691 | 0.0690 | **0.0701** | 0.0669 | 0.0301 |

**全部 40 次运行 success=true，无失败 seed。**

### 诚实的结论

1. **learned 的 mean_reward 并不稳定优于 random**（10 seed 中 random 有 5 次最优，linear 3 次，learned 2 次）。
2. **learned 与 frozen 的轨迹高度接近**——两者 visits 分布多数 seed 完全一致，说明当前 60 probe 预算内，
   在线学习对**行为**的短期影响有限。**这是本 MVP 的真实边界，不粉饰。**
3. **但 learned 的 `policy_delta` 稳定大于 0**（0.009～0.041），而 frozen / random 恒为 0 —— 这证明
   **读出层确实在更新**，即「学习机制在运行」。这与「学习产生了更优行为」是两回事，不可混淆。
4. `linear` 策略表现稳健（多次最优），提示**线性读出本身可能已足够**——SNN 的必要性仍未被证明，
   与设计规格「暂不承诺证明 SNN 优于所有其他模型」一致。

**本 gate 不判定统计优越性**。上述数据仅证明：闭环可运行、可复现、学习机制在动。

---

## 4. 真实工作区模式

- 真实模式**仅验收「参与」与「行为可追溯」**：SNN 输出参与选择、产生真实 episode、证据可打开。
- **不声称已测到学习**（§15 L356）。
- workspace adapter 为**只读**：无写、无 shell、无网络，scope 白名单逐步校验。

---

## 5. 测试总览

| 范围 | 结果 |
|---|---|
| organism / autonomy 相关测试 | **241 passed**（全绿） |
| 本轮新增测试 | **35 passed**（recovery 15 + participation 21） |
| sidecar 全量 | **833 passed / 7 failed** |
| 7 个失败 | **pre-existing**，用 `git stash` 取基线核实为改动前同样失败 |

7 个 pre-existing 失败清单（与本轮无关，供后续单独处理）：
`test_deep_analysis_executor.py`、`test_deep_analysis_tool.py`（2 例）、
`test_epub_import.py`、`test_logic_routing.py`、`test_paths.py`、`test_skills_loader.py`。

---

## 6. 遗留与已知妥协

1. **训练信号方差大**：`ReadoutLearner` 仍是单样本 REINFORCE，样本效率低——这是后续
   「分布监督（Brier/CE）」升级的动机，**不在本轮范围**。
2. **槽位轮换清空记忆**：V1 已知妥协，长程连续性弱。
3. **MVP 无预算强制**：只有 90s 单操作超时，无总量护栏（`budget_ledger` 预留未启用）。
4. **`evals/organism-v1/` 目录尚未建立**：固定评测配置仍待补。

---

## 7. 请用户执行的真机验收清单

executor 只做 pytest 级验证；以下**真机杀进程**验收需用户执行（§15.4 L332）：

- [ ] **动作投递前杀进程** → 重启后该 episode 显示 `interrupted`，不重复执行
- [ ] **结果到达后杀进程** → 重启后不重复训练、不重复计费
- [ ] **checkpoint 前后杀进程** → 不把已取消动作重新执行
- [ ] 在真实工作区面板确认：SNN 选对象 → 产生真实 episode → 证据可打开
- [ ] 确认缺依赖场景：未装 organism 依赖组时面板显示 `unavailable` 而非崩溃

验收通过后，请回复告知，我再执行 `git commit` 收口与 `append_dev_log` 留痕。
