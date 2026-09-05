"""OpenSpiel 博弈求解工具与路由单元测试。"""

from __future__ import annotations

import pytest
from inknote_agent.tools.game_theory import solve_with_openspiel
from inknote_agent.tools.sandbox_common import (
    build_openspiel_builtins,
    check_solver_installed,
)
from inknote_agent.tools.tool_packs import is_game_theory_candidate, match_pack_ids


def test_openspiel_installation_check():
    # 测试未安装/或已安装时的解包提示表现
    res = check_solver_installed("pyspiel")
    if res is not None:
        assert "open-spiel" in res or "pyspiel" in res
        assert "Settings" in res


def test_openspiel_sandbox_builtins():
    builtins_dict = build_openspiel_builtins()
    assert "__import__" in builtins_dict
    assert "math" in builtins_dict

    # 验证非法 import 被拒绝
    custom_import = builtins_dict["__import__"]
    with pytest.raises(ImportError, match="沙箱仅允许 import pyspiel"):
        custom_import("os")


def test_game_theory_routing():
    # 显式关键词触发
    assert "game_theory" in match_pack_ids("帮我用 OpenSpiel 分析纳什均衡")
    assert "game_theory" in match_pack_ids("德州扑克 GTO 概率计算")
    assert "game_theory" in match_pack_ids("拍卖博弈期望收益 EV")

    # 隐式语义触发（决策目标 + 对抗线索）
    assert is_game_theory_candidate("面对竞争对手降价，我们应该怎么制定报价策略？")
    assert "game_theory" in match_pack_ids("面对竞争对手降价，我们应该怎么制定报价策略？")

    # 定性分析不触发
    assert not is_game_theory_candidate("分析这个架构的优缺点")
