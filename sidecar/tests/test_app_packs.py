# sidecar/tests/test_app_packs.py
"""应用控制按需化：不自动预加载、低档位明确拒绝、四包合并后仍保持单一入口。"""

from tlb_agent.agents.research_agent import (
    _preloaded_pack_ids_for_tier,
    _set_request_tool_state,
    load_tool_pack,
)
from tlb_agent.tools.tool_packs import PACK_CATALOG, resolve_pack_id, tools_for_packs

APP_PACK = "app_control"
# 合并前的四个包，现在都重定向到 app_control。
MERGED_IDS = ("app_navigation", "app_document", "app_agent", "app_settings")


def test_app_control_is_never_auto_preloaded():
    for text in ("打开设置", "帮我做个 PPT", "切换 Agent 会话", "演示文稿翻到第 3 页"):
        matched = _preloaded_pack_ids_for_tier(text, "full")
        assert APP_PACK not in set(matched), f"{text} 不应自动挂载应用包"


def test_app_inspect_appears_once_in_the_pack():
    names = [tool.name for tool in PACK_CATALOG[APP_PACK].tools]
    assert names.count("app_inspect") == 1, "合并后 app_inspect 不应重复出现"
    # 合并前四个包各带一份，目录里同一个工具会被列四遍。
    assert len(names) == len(set(names)), "包内工具不应有重复"


def test_merged_pack_ids_resolve_to_app_control():
    for legacy in MERGED_IDS:
        assert resolve_pack_id(legacy) == APP_PACK
    assert resolve_pack_id("academic") == "academic"
    assert resolve_pack_id("不存在的包") == "不存在的包"


def test_low_tier_load_is_refused_instead_of_pretending_success():
    _set_request_tool_state(vault_path=".", tier="light")
    out = load_tool_pack.invoke({"pack_id": APP_PACK})
    assert "不可用" in out
    assert "已加载" not in out


def test_full_tier_load_binds_app_tools():
    _set_request_tool_state(vault_path=".", tier="full")
    out = load_tool_pack.invoke({"pack_id": APP_PACK})
    assert "已加载" in out
    names = {tool.name for tool in tools_for_packs([APP_PACK], tier="full")}
    assert {
        "app_inspect",
        "open_view",
        "open_workspace_file",
        "open_settings_tab",
        "document_control",
    } <= names


def test_legacy_pack_id_still_loads_the_merged_pack():
    _set_request_tool_state(vault_path=".", tier="full")
    out = load_tool_pack.invoke({"pack_id": "app_document"})
    assert "已加载" in out
    # 旧 id 与 app_control 装配出同一套工具，旧引用不会因合并而失效。
    assert tools_for_packs(["app_document"], tier="full") == tools_for_packs([APP_PACK], tier="full")


def test_legacy_ids_do_not_duplicate_catalog_entries():
    from tlb_agent.tools.tool_packs import build_pack_catalog

    catalog = build_pack_catalog(set())
    # 旧 id 若进了 keys()，目录（和设置页）里会出现重复的应用包。
    for legacy in MERGED_IDS:
        assert legacy not in catalog
    assert "app_control" in catalog


def test_low_tier_assembly_returns_no_app_tools():
    assert tools_for_packs([APP_PACK], tier="light") == []
    assert tools_for_packs([APP_PACK], tier="tiny") == []
    # 旧 id 同样受档位限制，不能靠别名绕过白名单。
    assert tools_for_packs(["app_settings"], tier="tiny") == []
