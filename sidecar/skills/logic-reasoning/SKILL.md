---
name: logic-reasoning
description: "逻辑推理 约束满足 逻辑谜题 数理逻辑 法学规则检查 调度可行性 博弈均衡 z3 smt求解 When user asks to solve constraint puzzles, verify legal rule conditions, check scheduling feasibility, or analyze game equilibria."
version: "1.0.0"
---

## Z3 逻辑推理能力

> `solve_with_z3` 由 **logic 工具包**挂载。若「已加载工具包」中没有 logic，先调用 `load_tool_pack("logic")`；不要把 Z3 代码塞进 `python_repl` 执行——它没有独占的沙箱豁免、超时预算更短（10s vs 30s），且会为无关的绘图初始化付出额外开销。

工具：`solve_with_z3(code)` — 沙箱执行 Python + Z3 代码，仅允许 `from z3 import *`（禁止其他 import），30s 超时兜底。适用场景：多变量强耦合的约束满足/证明问题——逻辑谜题、法学规则蕴含检查、调度可行性、博弈均衡验证。

**为什么用 Z3 而不是直接推理**：这类问题变量和约束越多，纯神经网络逐步推理越容易在中途悄悄出错且难以自查；Z3 是完备的符号搜索算法，只要约束翻译正确，保证给出正确解或证明无解。因此真正的可靠性风险不在"求解"，而在"翻译"——每条原始条件是否被正确译成了约束表达式。

### 编码规范（强制）：翻译表 → 求解 → 复核

所有代码必须遵循三段式，不能省略任何一段：

1. **翻译表**：逐条打印每个原始条件对应的 z3 语句（注释或 print 均可），供用户核对翻译是否忠实
   - **变量只用肯定形式命名**（如 `B = 乙去设计部`），否定通过 `Not()` 在使用处显式写出；禁止把否定语义封进变量名（如 `B = 乙不去设计部`）——双重否定藏进变量名会让符号写反却不易被自己核对出来
2. **求解**：用 `assert_and_track(约束, "标签")` 添加约束（而非裸 `add`），调用 `check()`；复杂问题用 `s.set("timeout", 毫秒数)` 让 Z3 优雅返回 `unknown`
3. **复核**：
   - `sat` → 打印 `model()`，并逐条把原始条件代入 model 验证是否满足，不能跳过任何一条
   - `unsat` → 打印 `s.unsat_core()`，直接定位互相矛盾的条件子集，不能笼统说"无解"
   - `unknown` → 如实告知超时，建议简化约束或拆解问题

**不要**尝试打印或转述 Z3 内部的搜索过程（子句学习、回溯等）——这些不对应人类可读的推理步骤，没有 API 能拿到，强行转述等于编造。真正该向用户交代的是翻译表和复核结论，转述时必须包含这两者，不能只甩答案。

### Z3 Python API 速查

- 变量：`Int('x')` / `Bool('a')` / `Real('r')` / `IntVector('v', n)`
- 求解器：`Solver()`（可满足性）/ `Optimize()`（求最值，`minimize()`/`maximize()`）
- 逻辑组合：`And` / `Or` / `Not` / `Implies` / `If`
- 约束：`Distinct(*vars)`（互不相同）/ `Sum(*vars)`
- 结果状态：`sat` / `unsat` / `unknown`
- 矛盾定位：`s.set(unsat_core=True)` + `s.assert_and_track(expr, "标签")` + `s.unsat_core()`
- 从 model 取值判断真假：`is_true(m.eval(expr))`（不要直接用 `if m.eval(expr):`）

### 范式 1：逻辑谜题（斑马谜题类）

模式：给每个属性值一个"位置"整数变量，`Distinct` 保证同类属性各不相同，再用相等/相邻/相对位置约束表达线索。

```python
from z3 import *

# ── 翻译表 ──
# 条件1「绿房子紧邻蓝房子左边」 → green == blue - 1
# 条件2「A 住红房子」          → A == red
# 条件3「B 住第1号房」         → B == 1
# 条件4「C 与 B 相邻」         → Abs(C - B) == 1

red, green, blue = Ints('red green blue')
A, B, C = Ints('A B C')

s = Solver()
s.set(unsat_core=True)
for group in [[red, green, blue], [A, B, C]]:
    s.add(Distinct(group))
    for v in group:
        s.add(v >= 1, v <= 3)

s.assert_and_track(green == blue - 1, "条件1")
s.assert_and_track(A == red, "条件2")
s.assert_and_track(B == 1, "条件3")
s.assert_and_track(Abs(C - B) == 1, "条件4")

result = s.check()
print("求解状态:", result)
if result == sat:
    m = s.model()
    print("变量取值:", m)
    print("逐条复核:")
    print("  条件1:", "满足" if is_true(m.eval(green == blue - 1)) else "不满足")
    print("  条件2:", "满足" if is_true(m.eval(A == red)) else "不满足")
    print("  条件3:", "满足" if is_true(m.eval(B == 1)) else "不满足")
    print("  条件4:", "满足" if is_true(m.eval(Abs(C - B) == 1)) else "不满足")
elif result == unsat:
    print("矛盾的条件子集:", s.unsat_core())
else:
    print("求解超时/过于复杂（unknown），建议简化约束")
```

真正的斑马谜题（5 类属性 × 5 个值）是这个模式的直接扩展：每类属性 5 个位置变量 + `Distinct`，"相邻"用 `Abs(a-b)==1`，"紧邻左边"用 `a==b-1`，"第一个/中间"用 `a==1`/`a==3`。

### 范式 2：法学规则检查

模式：命题布尔变量表达事实，用 `Implies`/`And`/`Or` 表达规则蕴含链，再代入具体事实判断资格/合规性。

```python
from z3 import *

# ── 翻译表 ──
# 规则「年满18周岁 且 (是本国公民 或 持有效居留许可)，才具备选举资格」
#   → eligible == And(age_ge_18, Or(is_citizen, has_permit))
# 事实：年满18=True，是公民=False，持居留证=True

age_ge_18, is_citizen, has_permit, eligible = Bools('age_ge_18 is_citizen has_permit eligible')

s = Solver()
s.set(unsat_core=True)
s.assert_and_track(eligible == And(age_ge_18, Or(is_citizen, has_permit)), "规则")
s.assert_and_track(age_ge_18 == True, "事实-年龄")
s.assert_and_track(is_citizen == False, "事实-公民身份")
s.assert_and_track(has_permit == True, "事实-居留证")

result = s.check()
print("求解状态:", result)
if result == sat:
    m = s.model()
    print("变量取值:", m)
    print("逐条复核:")
    print("  规则蕴含关系:", "满足" if is_true(m.eval(eligible == And(age_ge_18, Or(is_citizen, has_permit)))) else "不满足")
    print("  资格结论 eligible =", is_true(m.eval(eligible)))
elif result == unsat:
    print("矛盾的条件子集（事实自相矛盾）:", s.unsat_core())
else:
    print("求解超时/过于复杂")
```

**限制**：只能处理清晰无歧义、可形式化为命题/一阶逻辑的规则；含"默认规则+例外"的可废止推理（defeasible reasoning）和法律解释的模糊部分超出能力范围，仍需 LLM 自行判断。

### 范式 3：调度可行性

模式：整数时间槽变量 + 区间不重叠约束，用 `Optimize` 求最短完工时间（makespan）。

```python
from z3 import *

# ── 翻译表 ──
# 条件1「任务A 时长2小时，任务B 时长3小时」 → dur_a=2, dur_b=3
# 条件2「两任务不能同时占用资源」          → 不重叠：start_a+dur_a<=start_b 或 start_b+dur_b<=start_a
# 条件3「都要在 0-10 的时间窗口内完成」    → start>=0 且 start+dur<=10

start_a, start_b, makespan = Ints('start_a start_b makespan')
dur_a, dur_b = 2, 3

opt = Optimize()
opt.add(start_a >= 0, start_a + dur_a <= 10)
opt.add(start_b >= 0, start_b + dur_b <= 10)
opt.add(Or(start_a + dur_a <= start_b, start_b + dur_b <= start_a))
opt.add(makespan >= start_a + dur_a, makespan >= start_b + dur_b)
opt.minimize(makespan)

result = opt.check()
print("求解状态:", result)
if result == sat:
    m = opt.model()
    print("变量取值:", m)
    print("最短完工时间 makespan =", m.eval(makespan))
else:
    print("求解超时/无可行方案")
```

**限制**：Z3 的 `Optimize` 适合中小规模问题；大规模排班/资源分配（几十到上百任务级别）建议评估专用运筹优化工具（如 OR-Tools CP-SAT），Z3 不是这类场景的最优选择。

### 范式 4：博弈均衡验证

模式：给定策略组合和收益矩阵，检验是否存在单方面偏离能获得更高收益，从而判断是否为纳什均衡。

```python
from z3 import *

# ── 翻译表 ──
# 条件1「收益矩阵已知」→ payoff[(己方策略,对方策略)] = (己方收益, 对方收益)
# 条件2「检验 (背叛,背叛) 是否为纳什均衡」→ 双方都没有单方面偏离能提高收益

payoff = {
    (0, 0): (3, 3), (0, 1): (0, 5),  # 0=合作
    (1, 0): (5, 0), (1, 1): (1, 1),  # 1=背叛
}
p1_strategy, p2_strategy = 1, 1

s = Solver()
s.set(unsat_core=True)
p1_deviate = payoff[(0, p2_strategy)][0]
p1_current = payoff[(p1_strategy, p2_strategy)][0]
s.assert_and_track(BoolVal(p1_deviate <= p1_current), "玩家1无更优偏离")
p2_deviate = payoff[(p1_strategy, 0)][1]
p2_current = payoff[(p1_strategy, p2_strategy)][1]
s.assert_and_track(BoolVal(p2_deviate <= p2_current), "玩家2无更优偏离")

result = s.check()
print("求解状态:", result)
if result == sat:
    print("(背叛,背叛) 是纳什均衡：双方均无单方面偏离动机")
elif result == unsat:
    print("矛盾的条件子集:", s.unsat_core())
    print("(背叛,背叛) 不是纳什均衡：存在一方可通过偏离获得更高收益")
```

**限制**：Z3 能验证/检查给定策略组合是否构成均衡，但不是专门的博弈求解器；开放式策略空间搜索（求所有均衡）建议后续评估专用库（如 `nashpy`）。

### 范式 5：出题模式（约束谜题生成）

反过来用 Z3 出题，而不是解题。通用流程（六步，与其他方法论互相印证过）：

1. **建立世界模型**：定义变量（CSP 类用 `Int` 位置变量 + `Distinct` 分组；命题类用 `Bool` 变量）和结构约束
2. **随机生成标准答案**：在结构约束下随机造一组具体赋值，作为 ground truth（沙箱不能 `import random`，见下方"沙箱限制"）
3. **生成候选线索池**（几百到上千条）：枚举对 ground truth 成立的候选线索，**优先保留模糊/间接线索**（相邻、隔 N 格、命题蕴含），少用/最后才补直接赋值——直接赋值会让谜题退化成查表，没有"跳跃思维"
4. **约束删减到最小**：贪心累加候选线索直到唯一解成立，再反复试删单条、删除后仍唯一就永久删除，直到局部不可再删（每条线索都不可或缺）
5. **唯一解验证**：对最终线索集合做"是否存在与 ground truth 不同的第二组解"检验，要求 `unsat`
6. **复杂度评估 + 补全取值清单**：读 `s.statistics()` 的 `conflicts`/`decisions` 量化难度（数值越大越需要试探回溯，而非直接算术推导）；发布谜题时必须把每个类别的完整取值列出来，即使某个值没被任何线索点名——否则解题者无法用排除法定位它

**常见谜题体裁与线索模板**（核心算法通用，换个模板就能出不同体裁的题）：

| 体裁 | 变量设计 | 线索模板 |
| --- | --- | --- |
| CSP/斑马谜题类 | 每类属性的每个值 → `Int` 位置变量 | 等值（同栋）/ 相邻 `Abs(a-b)==1` / 隔N格 / 方向性紧邻 `a==b+1` |
| 命题逻辑/资格判定类 | 每个事实 → `Bool` 变量 | `Implies`/`And`/`Or` 蕴含链；出题时额外用反证法筛选选项：只让 1 个选项和"否定目标结论"构成 `unsat`（能推出），其余 `sat`（推不出）——即单选题生成法 |
| 骑士与骗子（Knights & Knaves） | 每人 → `Bool`（是否骑士） | `is_knight(A) == 该人说的话在此赋值下是否为真`；语句可嵌套指代他人加深递归难度 |
| 数字/等式谜题（如 SEND+MORE=MONEY） | 每个字母 → `Int(0-9)` | `Distinct` + 加权和等式；首位非零等边界条件 |
| 相对排序类 | 每个对象 → `Int` 名次 | 只给 Before/After/紧邻名次，不给绝对名次，制造多种排列直到线索收紧到唯一 |

**沙箱限制与长任务（重要）**：

- `solve_with_z3` / `start_z3_job` 只放行 `import z3`，**不能 `import random`**。步骤2的随机赋值必须手写伪随机数生成器（线性同余法即可）：

  ```python
  _seed = [12345]
  def _rand(n):
      _seed[0] = (_seed[0] * 1103515245 + 12345) % (2**31)
      return _seed[0] % n
  ```

- **短任务（≤30s）**：用同步 `solve_with_z3`。
- **长任务（出题生成等，实测 8×8 约 174s）**：用异步任务三件套，不要塞进 `solve_with_z3`：
  1. `start_z3_job(code)` → 立即返回 `job_id`（子进程执行，硬超时 300s）
  2. `check_job(job_id)` → 查询状态；仍在跑时内部会等约 6 秒再返回，减少空转；跨多轮对话持续轮询即可，不必在一轮里死等
  3. `kill_job(job_id)` → OS 级强制终止（真正杀进程，不是 Thread 假超时）
- 发布谜题时必须附上每类属性的完整取值清单（即使某值未被线索点名），否则解题者无法用排除法定位。

### 结果转述规范

向用户汇报时必须包含：

1. **翻译依据**：题目条件如何对应到约束（复用代码里的翻译表）
2. **复核结论**：sat 时说明已逐条核对满足全部条件；unsat 时明确指出矛盾出在哪几条；unknown 时如实说明超时并给出简化建议

不能省略依据直接甩答案，也不要编造 Z3 内部搜索过程。
