"""request_confirmation：模型主动请求人确认的入口（REQ-291）。

它和工具授权是两件事：授权按参数拦可识别的危险写法，确认由模型判断「这件事
该不该先问人」。本工具不执行任何操作，只把「打算做什么、为什么需要确认」交
出去；无人值守运行由 research_agent 转成 auth_required，再由 runtime 登记待办。
"""

from tlb_agent.tools.confirmation import request_confirmation
from tlb_agent.tools.registry import ALWAYS_ON_EXTRA


def test_registered_as_always_on() -> None:
    assert "request_confirmation" in {t.name for t in ALWAYS_ON_EXTRA}


def test_schema_has_three_fields() -> None:
    assert sorted(request_confirmation.args.keys()) == [
        "planned_action",
        "reason",
        "risk",
    ]


def test_description_lists_every_risk_kind() -> None:
    """类别清单写在描述里，模型靠它判断什么时候该叫停。"""
    desc = request_confirmation.description
    for kind in ("order", "payment", "delete", "settings", "send", "write_outside"):
        assert kind in desc


def test_description_forbids_text_only_stop() -> None:
    """「我在这里等你确认」这种纯文字不会通知到用户，必须在描述里排除掉。"""
    assert "等你确认" in request_confirmation.description


def test_invocation_has_no_side_effect_and_tells_model_to_stop() -> None:
    out = request_confirmation.invoke({
        "reason": "会真的下单并产生费用",
        "planned_action": "在 1688 下单 3 件",
        "risk": "order",
    })
    assert "提交订单或采购" in out
    assert "在 1688 下单 3 件" in out
    assert "等用户确认后再执行" in out



def test_only_unattended_runs_get_the_tool() -> None:
    """前台对话与内层委派都不该看到它，否则会打断正常流程。

    companion_loop 是日程触发与 B 伙伴自循环共用的来源，只有它保留这个工具。
    """
    from tlb_agent.agents.research_agent import _drop_unattended_only_tools

    tools = [request_confirmation]
    assert _drop_unattended_only_tools(tools, "companion_loop") is tools
    assert _drop_unattended_only_tools(tools, "user") == []
    assert _drop_unattended_only_tools(tools, "inner_a") == []
    assert _drop_unattended_only_tools(tools, "inner_b") == []
    assert _drop_unattended_only_tools(tools, "inner_b_recon") == []
