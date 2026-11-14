# sidecar/tests/test_app_packs.py
"""应用控制按需化：不自动预加载、低档位明确拒绝、共享工具单例。"""

from tlb_agent.agents.research_agent import (
    _preloaded_pack_ids_for_tier,
    _set_request_tool_state,
    load_tool_pack,
)
from tlb_agent.tools.tool_packs import PACK_CATALOG, tools_for_packs

APP_PACKS = ("app_navigation", "app_document", "app_agent", "app_settings")


def test_app_packs_are_never_auto_preloaded():
    for text in ("打开设置", "帮我做个 PPT", "切换 Agent 会话", "演示文稿翻到第 3 页"):
        matched = _preloaded_pack_ids_for_tier(text, "full")
        assert matched & set(APP_PACKS) == set(), f"{text} 不应自动挂载应用包"


def test_app_inspect_is_one_instance_across_all_packs():
    instances = {
        id(tool)
        for pack_id in APP_PACKS
        for tool in PACK_CATALOG[pack_id].tools
        if tool.name == "app_inspect"
    }
    assert len(instances) == 1, "四个包必须共享同一个 app_inspect 实例"


def test_low_tier_load_is_refused_instead_of_pretending_success():
    _set_request_tool_state(vault_path=".", tier="light")
    out = load_tool_pack.invoke({"pack_id": "app_navigation"})
    assert "不可用" in out
    assert "已加载" not in out


def test_full_tier_load_binds_app_tools():
    _set_request_tool_state(vault_path=".", tier="full")
    out = load_tool_pack.invoke({"pack_id": "app_navigation"})
    assert "已加载" in out
    names = [tool.name for tool in tools_for_packs(["app_navigation"], tier="full")]
    assert "app_inspect" in names
    assert "open_view" in names


def test_low_tier_assembly_returns_no_app_tools():
    assert tools_for_packs(["app_navigation"], tier="light") == []
    assert tools_for_packs(["app_settings"], tier="tiny") == []
