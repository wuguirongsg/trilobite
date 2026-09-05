"""OR-Tools 运筹优化工具（按需可选依赖，需在 Settings 中启用「推理求解器」）。

工具列表：
  solve_with_ortools — 沙箱执行 OR-Tools 代码，仅放行 `import ortools.*` 和 `math`，
                       60s 超时兜底。代码必须按「建模 → 求解 → 解读」三段式编写，
                       详见 sidecar/skills/operations-research/SKILL.md。
  长任务请用 async_exec.start_ortools_job / check_job / kill_job。

支持求解器：
  - CP-SAT（ortools.sat.python.cp_model）：整数规划、排班调度、分配装箱
  - LP/MIP（ortools.linear_solver.pywraplp）：线性规划、混合整数规划、生产/预算优化

V1 不开放路由模块（ortools.routing），VRP/TSP 暂不支持沙箱执行。
"""

from __future__ import annotations

from langchain_core.tools import tool

from inknote_agent.solver_worker_client import run_solver_code

_EXEC_TIMEOUT_SECONDS = 60


@tool
def solve_with_ortools(code: str) -> str:
    """在沙箱中执行 OR-Tools 运筹优化代码（仅允许 import ortools.* 和 math，60s 超时兜底）。

    未安装时返回安装提示（请在 Settings →「推理求解器」中安装）。

    code 必须按「建模 → 求解 → 解读」三段式编写并用 print() 输出：
    1. 建模段：声明变量、添加约束，并用 print() 逐条输出约束摘要
       - CP-SAT：from ortools.sat.python.cp_model import CpModel, CpSolver
       - LP/MIP：from ortools.linear_solver import pywraplp
    2. 求解段：调用 solver.Solve(model) 或 solver.Solve()，打印求解状态
       - CP-SAT 建议设置 parameters.max_time_in_seconds 避免长耗时
    3. 解读段：打印最优目标值、每个决策变量的值，逐条验证关键约束是否满足

    本工具只暴露结构化求解过程，不负责最终转述——转述前必须说明"建模依据"和
    "最优解验证结论"，不能只给数字答案。

    适用场景（CP-SAT）：排班/轮班优化、任务分配、装箱/背包、调度约束满足
    适用场景（LP/MIP）：线性规划、生产计划、预算分配、投资组合（连续+整数混合）
    不适用：路径规划/VRP（V1 不开放 ortools.routing），改用 Z3 做可行性验证

    长耗时任务请改用 start_ortools_job + check_job / kill_job。

    code: 要执行的 Python + OR-Tools 代码，禁止 import 除 ortools / math 外的任何模块
    """
    result = run_solver_code("ortools", code, _EXEC_TIMEOUT_SECONDS)
    if result.unavailable:
        return result.error or "推理求解器组件未安装"
    if result.timed_out:
        return (
            f"执行超时（{_EXEC_TIMEOUT_SECONDS}s）。建议在代码中对 CP-SAT 设置 "
            "`parameters.max_time_in_seconds = N` 让求解器优雅停止并返回当前最优解，"
            "而不是依赖外层强制中断；更长任务请改用 start_ortools_job。"
        )
    if result.error:
        prefix = f"{result.output}\n" if result.output else ""
        return f"{prefix}执行错误: {result.error}"
    return result.output.strip() or "(无输出，请确保代码中用 print() 打印了建模摘要/求解状态/最优解)"


OR_TOOLS: list = [solve_with_ortools]
