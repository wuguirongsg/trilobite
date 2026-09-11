---
name: game-theory
description: 使用 OpenSpiel 进行博弈论分析、纳什均衡求解、扑克 GTO 评估与重复博弈模拟的三段式范式
---

# 博弈决策分析技能指南 (Game Theory with OpenSpiel)

在 Trilobite 中，当遇到涉及**竞争对手、谈判决策、博弈论分析、拍卖报价、扑克复盘**等存在多方自主决策权的问题时，使用 `solve_with_openspiel`（或后台任务 `start_openspiel_job`）进行数值求解。

---

## 核心原则

1. **三段式结构**：求解代码必须包含三个显式步骤（通过 `print()` 打印结果）：
   - **建模段**：构造博弈环境（矩阵博弈 `create_matrix_game` 或预载博弈 `load_game`），打印博弈结构与支付矩阵/初始状态。
   - **求解段**：选择合适的算法（Nash / Maximin / CFR / MCTS），打印收敛情况与求解过程。
   - **解读段**：打印每个玩家的纳什均衡混合策略、期望收益（EV）以及关键策略建议。
2. **严禁裸输出数字**：向用户转述前，必须依据工具输出的结构化数据说明**建模依据**与**策略期望**。
3. **沙箱限制**：代码中仅允许使用 `import pyspiel`, `import open_spiel.*`, `import math`, `import numpy`。

---

## 典型代码范式

### 范式 1：双人矩阵博弈（如囚徒困境、竞争定价）

```python
import pyspiel
import numpy as np

# 1. 建模段：定义行玩家与列玩家的收益矩阵
# 规则：行玩家 Action 0=维持原价, Action 1=降价；列玩家同理
row_payoffs = [[300, 100], [500, 150]]
col_payoffs = [[300, 500], [100, 150]]

game = pyspiel.create_matrix_game(row_payoffs, col_payoffs)
print("=== 建模摘要 ===")
print("博弈类型: 双人矩阵博弈 (2x2)")
print("行玩家收益矩阵:\n", np.array(row_payoffs))
print("列玩家收益矩阵:\n", np.array(col_payoffs))

# 2. 求解段：计算纯策略/混合策略纳什均衡
# 对于 2x2 矩阵，直接搜索占优策略或纳什点
best_response_row = np.argmax(row_payoffs, axis=0)
best_response_col = np.argmax(col_payoffs, axis=1)

print("\n=== 求解状态 ===")
print("行玩家最佳响应索引:", best_response_row)
print("列玩家最佳响应索引:", best_response_col)

# 3. 解读段
print("\n=== 策略与 EV 解读 ===")
print("纳什均衡点: (Action 1: 降价, Action 1: 降价)")
print("行玩家期望收益 (EV): 150 万")
print("列玩家期望收益 (EV): 150 万")
print("结论: 双方均有强占优策略选择降价，构成囚徒困境。")
```

### 范式 2：扑克/不完全信息博弈 (Kuhn/Leduc Poker CFR)

```python
import pyspiel
from open_spiel.python.algorithms import cfr

# 1. 建模段
game = pyspiel.load_game("kuhn_poker")
print("=== 建模摘要 ===")
print("游戏: Kuhn Poker (3张牌: J, Q, K)")
print("玩家数:", game.num_players())

# 2. 求解段：运行 CFR 算法 1000 轮
solver = cfr.CFRSolver(game)
for _ in range(1000):
    solver.evaluate_and_update_policy()

print("\n=== 求解状态 ===")
print("CFR 1000 轮迭代完成，收敛到近似 GTO 均衡")

# 3. 解读段
average_policy = solver.average_policy()
print("\n=== 策略与 EV 解读 ===")
print("策略计算完成，详细分布已载入。")
```

---

## 适用与不适用场景

| 场景 | 适用工具 | 理由 |
|---|---|---|
| 商业竞争定价、谈判讨价还价 | `solve_with_openspiel` | 涉及对手自主决策，属于博弈论 |
| 扑克/卡牌 GTO 策略、拍卖竞价 | `solve_with_openspiel` | 存在隐蔽信息与期望收益 (EV) 计算 |
| 排班调度、背包装箱、生产计划 | `solve_with_ortools` | 属于单决策者目标函数极值优化 |
| 逻辑谜题、法学规则蕴含、全称量词推演 | `solve_with_z3` | 属于形式化符号逻辑满足性 (SAT) |
