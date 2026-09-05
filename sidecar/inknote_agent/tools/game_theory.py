"""OpenSpiel 博弈决策工具（按需可选依赖，需在 Settings 中启用「推理求解器」）。

工具列表：
  solve_with_openspiel — 沙箱执行 OpenSpiel 博弈求解代码，仅放行 `pyspiel` / `open_spiel.*` / `math` / `numpy`，
                         60s 超时兜底。代码必须按「建模 → 求解 → 解读」三段式编写，
                         详见 sidecar/skills/game-theory/SKILL.md。
  长任务请用 async_exec.start_openspiel_job / check_job / kill_job。

设计文档：docs/design/agent-game-theory-openspiel.md
"""

from __future__ import annotations

from langchain_core.tools import tool

from inknote_agent.solver_worker_client import run_solver_code

_EXEC_TIMEOUT_SECONDS = 60


@tool
def solve_with_openspiel(code: str) -> str:
    """在沙箱中执行 OpenSpiel 博弈求解代码（仅允许 import pyspiel / open_spiel / math / numpy，60s 超时兜底）。

    未安装时返回安装提示（请在 Settings →「推理求解器」中安装）。

    code 必须按「建模 → 求解 → 解读」三段式编写并用 print() 输出：
    1. 建模段：构造博弈（create_matrix_game / load_game），打印博弈结构与支付矩阵/状态
    2. 求解段：调用博弈求解算法（如 Nash / CFR / MCTS / Maximin），打印求解状态与收敛程度
    3. 解读段：打印纳什均衡策略分布、期望收益 (EV)、关键策略建议与决策理由

    本工具只暴露结构化求解过程，不负责最终转述——转述前必须说明"建模依据"和
    "均衡策略与 EV 分析"，不能只给抽象数额。

    适用场景：矩阵博弈纳什均衡、囚徒困境分析、扑克 GTO 策略、讨价还价谈判、拍卖机制比较、
              重复博弈策略演化、棋牌残局 MCTS 推演
    不适用：纯逻辑约束求解（用 Z3）、单决策者数理优化（用 OR-Tools）

    长耗时任务请改用 start_openspiel_job + check_job / kill_job。

    code: 要执行的 Python + OpenSpiel 代码，禁止 import 除 pyspiel / open_spiel / math / numpy 外的任何模块
    """
    result = run_solver_code("openspiel", code, _EXEC_TIMEOUT_SECONDS)
    if result.unavailable:
        return result.error or "推理求解器组件未安装"
    if result.timed_out:
        return (
            f"执行超时（{_EXEC_TIMEOUT_SECONDS}s）。建议在代码中减少算法迭代轮次或复杂度，"
            "而不是依赖外层强制中断；更长任务请改用 start_openspiel_job。"
        )
    if result.error:
        prefix = f"{result.output}\n" if result.output else ""
        return f"{prefix}执行错误: {result.error}"
    return result.output.strip() or "(无输出，请确保代码中用 print() 打印了建模摘要/求解状态/策略与 EV 解读)"


GAME_THEORY_TOOLS: list = [solve_with_openspiel]
