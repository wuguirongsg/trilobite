"""Z3 逻辑推理工具（按需可选依赖，需在 Settings 中启用「推理求解器」）。

工具列表：
  solve_with_z3 — 沙箱执行 Z3 求解代码，仅放行 `import z3`（无其他导入权限），
                  30s 超时兜底。代码必须按「翻译表 → 求解 → 复核」三段式编写，
                  详见 sidecar/skills/logic-reasoning/SKILL.md。
  长任务请用 async_exec.start_z3_job / check_job / kill_job。

设计文档：docs/design/agent-logic-reasoning-z3.md
"""

from __future__ import annotations

from langchain_core.tools import tool

from inknote_agent.solver_worker_client import run_solver_code

_EXEC_TIMEOUT_SECONDS = 30


@tool
def solve_with_z3(code: str) -> str:
    """在沙箱中执行 Z3 求解代码（仅允许 `from z3 import *`，30s 超时兜底）。

    未安装时返回安装提示（请在 Settings →「推理求解器」中安装）。

    code 必须按「翻译表 → 求解 → 复核」三段式编写并用 print() 输出（完整规范和
    可运行范式见 `logic-reasoning` 技能文档）：
    1. 顶部先 `from z3 import *`，然后逐条打印每个原始条件对应的 z3 约束语句
    2. 用 assert_and_track 添加约束（而非裸 add），调用 check()；复杂问题建议
       s.set("timeout", 毫秒数) 让 Z3 优雅返回 unknown 而不是被外层强制中断
    3. sat 时打印 model 并逐条复核原始条件是否满足；unsat 时打印 unsat_core()
       定位矛盾的条件子集；unknown 时如实说明超时，建议简化约束

    本工具只暴露上述结构化过程，不负责最终转述——向用户转述结果前必须依据这些
    结构化信息说明"翻译依据"和"复核结论"，不能只给答案。

    长耗时任务（出题生成等）请改用 start_z3_job + check_job / kill_job。

    code: 要执行的 Python + Z3 代码，禁止 import 除 z3 外的任何模块
    """
    result = run_solver_code("z3", code, _EXEC_TIMEOUT_SECONDS)
    if result.unavailable:
        return result.error or "推理求解器组件未安装"
    if result.timed_out:
        return (
            f"执行超时（{_EXEC_TIMEOUT_SECONDS}s）。若问题本身复杂，建议在代码中对 Solver 调用 "
            'set("timeout", 毫秒数) 让 Z3 主动返回 unknown 并给出诊断，'
            "而不是依赖外层强制中断；更长任务请改用 start_z3_job。"
        )
    if result.error:
        prefix = f"{result.output}\n" if result.output else ""
        return f"{prefix}执行错误: {result.error}"
    return result.output.strip() or "(无输出，请确保代码中用 print() 打印了翻译表/求解状态/复核结果)"


LOGIC_TOOLS: list = [solve_with_z3]
