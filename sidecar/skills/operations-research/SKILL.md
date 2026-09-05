---
name: operations-research
description: "运筹优化 最优化 线性规划 整数规划 混合整数 约束规划 排班调度 班次优化 资源分配 背包装箱 cp-sat ortools lp mip When user asks to optimize resource allocation, solve linear or integer programming, scheduling, or bin packing problems."
version: "1.0.0"
---

# OR-Tools 运筹优化技能

## 概述

`solve_with_ortools` 工具在沙箱中执行 OR-Tools 代码，支持两类求解器：

- **CP-SAT**（`ortools.sat.python.cp_model`）：整数约束规划，适合排班/调度/装箱/分配
- **LP/MIP**（`ortools.linear_solver.pywraplp`）：线性规划与混合整数规划，适合生产/预算/投资优化

沙箱仅允许 `import ortools.*` 和 `import math`，60 秒超时；大规模问题用 `start_ortools_job` 后台执行。

---

## 三段式编码规范

所有代码必须按以下三段式结构编写，每段都要有 `print()` 输出：

```
建模段  →  求解段  →  解读段
```

### 1. 建模段：声明变量 + 添加约束 + 打印摘要

```python
from ortools.sat.python.cp_model import CpModel, CpSolver

model = CpModel()

# 声明变量
# CP-SAT 变量必须是整数，用 new_int_var(lb, ub, name)
x = model.new_int_var(0, 100, "x")
y = model.new_int_var(0, 100, "y")

# 添加约束并打印摘要
model.add(x + y <= 80)
print("[约束] x + y ≤ 80")
model.add(2 * x + y >= 60)
print("[约束] 2x + y ≥ 60")
```

### 2. 求解段：设置目标 + 求解 + 打印状态

```python
# 设置目标函数（最大化/最小化）
model.maximize(3 * x + 2 * y)
print("[目标] 最大化 3x + 2y")

# 求解器参数（强制要求：在 macOS / 沙箱环境下必须设 num_search_workers = 1 防止死锁！）
solver = CpSolver()
solver.parameters.num_search_workers = 1
solver.parameters.max_time_in_seconds = 30.0

status = solver.solve(model)
status_name = solver.status_name(status)
print(f"[求解状态] {status_name}")
```

### 3. 解读段：打印最优值 + 验证约束

```python
from ortools.sat.python.cp_model import OPTIMAL, FEASIBLE

if status in (OPTIMAL, FEASIBLE):
    xv = solver.value(x)
    yv = solver.value(y)
    print(f"[最优解] x={xv}, y={yv}")
    print(f"[目标值] {3*xv + 2*yv}")
    # 逐条验证
    print(f"[验证] x + y = {xv+yv} ≤ 80: {'✓' if xv+yv <= 80 else '✗'}")
    print(f"[验证] 2x + y = {2*xv+yv} ≥ 60: {'✓' if 2*xv+yv >= 60 else '✗'}")
else:
    print("[无解] 约束不可满足，请检查建模")
```

---

## LP/MIP 范式

```python
from ortools.linear_solver import pywraplp

solver = pywraplp.Solver.CreateSolver("GLOP")  # LP: GLOP；MIP: SCIP 或 CBC

# 连续变量（LP）
x = solver.NumVar(0, solver.infinity(), "x")
# 整数变量（MIP）
n = solver.IntVar(0, 10, "n")

# 约束
ct = solver.Constraint(0, 100, "c1")
ct.SetCoefficient(x, 1)
ct.SetCoefficient(n, 5)
print("[约束] x + 5n ≤ 100")

# 目标
objective = solver.Objective()
objective.SetCoefficient(x, 2.5)
objective.SetCoefficient(n, 10)
objective.SetMaximization()
print("[目标] 最大化 2.5x + 10n")

status = solver.Solve()
if status == pywraplp.Solver.OPTIMAL:
    print(f"[最优解] x={x.solution_value():.2f}, n={n.solution_value():.0f}")
    print(f"[目标值] {solver.Objective().Value():.2f}")
else:
    print("[求解失败] 状态:", status)
```

---

## 排班调度范式（CP-SAT）

```python
from ortools.sat.python.cp_model import CpModel, CpSolver, OPTIMAL, FEASIBLE

# 场景：3 名员工，7 天，每天需要 1 人值班，每人最多连续值班 3 天
num_workers = 3
num_days = 7

model = CpModel()

# 决策变量：shifts[w][d] = 1 表示员工 w 在第 d 天值班
shifts = {}
for w in range(num_workers):
    for d in range(num_days):
        shifts[(w, d)] = model.new_bool_var(f"shift_w{w}_d{d}")

# 约束 1：每天恰好 1 人值班
for d in range(num_days):
    model.add_exactly_one([shifts[(w, d)] for w in range(num_workers)])
    print(f"[约束] 第 {d+1} 天恰好 1 人值班")

# 约束 2：每人每周最多值班 3 天
for w in range(num_workers):
    model.add(sum(shifts[(w, d)] for d in range(num_days)) <= 3)
    print(f"[约束] 员工 {w+1} 最多值班 3 天")

solver = CpSolver()
solver.parameters.num_search_workers = 1
status = solver.solve(model)

if status in (OPTIMAL, FEASIBLE):
    print("\n[排班结果]")
    for d in range(num_days):
        for w in range(num_workers):
            if solver.value(shifts[(w, d)]):
                print(f"  第 {d+1} 天：员工 {w+1}")
else:
    print("[无解]")
```

---

## 场景分工：OR-Tools vs Z3

| 问题类型 | 推荐工具 |
|---------|---------|
| "最优安排是什么" / "最小化成本" | OR-Tools (CP-SAT / LP) |
| "是否可行" / "是否矛盾" / "能否推出" | Z3 |
| 先验证可行再求最优 | Z3 验证 → OR-Tools 优化 |

---

## 注意事项

1. **CP-SAT 只支持整数变量**，浮点数需先乘以缩放因子（如 × 100）再转回
2. **大规模问题务必设置 `max_time_in_seconds`**，避免沙箱 60s 硬超时
3. **V1 不开放路由模块（VRP/TSP）**，告知用户该限制
4. **安装要求**：需在 Settings →「推理求解器」中安装 ortools 后方可使用
