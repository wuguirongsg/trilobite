# sidecar/tests/test_tools_catalog.py
from tlb_agent.tools.catalog import build_tools_catalog


def test_catalog_has_expected_groups():
    data = build_tools_catalog()
    ids = [g["id"] for g in data["groups"]]
    assert ids[0] == "core"
    assert ids[1] == "app_control"
    assert "auth_required" in ids
    for pid in ("academic", "media", "database"):
        assert f"pack:{pid}" in ids
    assert "conditional:science" in ids
    assert "conditional:zim" in ids
    assert "conditional:project" in ids


def test_app_control_group_contains_perception_and_navigation_tools():
    data = build_tools_catalog()
    group = next(g for g in data["groups"] if g["id"] == "app_control")
    assert group["name"] == "应用感知与操作"
    assert group["kind"] == "always_on"
    names = {t["name"] for t in group["tools"]}
    expected = {
        "get_app_state",
        "get_app_config",
        "open_view",
        "open_workspace_file",
        "open_settings_tab",
        "open_autonomy_panel",
    }
    assert expected.issubset(names)
    config_tool = next(t for t in group["tools"] if t["name"] == "get_app_config")
    assert "always_on" in config_tool["badges"]
    assert "required" in config_tool["badges"]


def test_core_contains_file_tools_and_load_tool_pack():
    data = build_tools_catalog()
    core = next(g for g in data["groups"] if g["id"] == "core")
    names = {t["name"] for t in core["tools"]}
    for name in (
        "list_dir",
        "read_file",
        "search_files",
        "write_file",
        "edit_file",
    ):
        assert name in names
    # 应用感知与控制工具已独立分组，不再混入核心工具
    for app_tool in (
        "get_app_state",
        "get_app_config",
        "open_view",
        "open_workspace_file",
        "open_settings_tab",
        "open_autonomy_panel",
    ):
        assert app_tool not in names
    for gone in (
        "list_notes",
        "read_note",
        "search_notes_text",
        "create_note",
        "edit_note",
        "analyze_note",
        "transform_note",
        "create_handwriting_note",
    ):
        assert gone not in names
    assert "load_tool_pack" in names
    assert "load_skill" in names
    assert "create_plan" in names
    assert "submit_analysis_checkpoint" in names
    assert "submit_analysis_outline" in names
    assert "mark_analysis_step" in names
    read = next(t for t in core["tools"] if t["name"] == "read_file")
    assert "always_on" in read["badges"]
    assert "required" in read["badges"]


def test_auth_group_has_shell_global():
    data = build_tools_catalog()
    auth = next(g for g in data["groups"] if g["id"] == "auth_required")
    names = {t["name"] for t in auth["tools"]}
    assert "shell_exec_global" in names
    assert "read_file" not in names


def test_database_pack_has_query():
    data = build_tools_catalog()
    pack = next(g for g in data["groups"] if g["id"] == "pack:database")
    names = {t["name"] for t in pack["tools"]}
    assert "query_database" in names
    assert pack["kind"] == "pack"
    assert all("on_demand" in t["badges"] for t in pack["tools"])


def test_high_privilege_on_shell_exec():
    data = build_tools_catalog()
    core = next(g for g in data["groups"] if g["id"] == "core")
    shell = next(t for t in core["tools"] if t["name"] == "shell_exec")
    assert "high_privilege" in shell["badges"]
    assert "required" not in shell["badges"]
