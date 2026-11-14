# sidecar/tests/test_tools_catalog.py
from tlb_agent.tools.catalog import build_tools_catalog


def test_catalog_has_expected_groups():
    data = build_tools_catalog()
    ids = [g["id"] for g in data["groups"]]
    assert ids[0] == "core"
    # 应用控制已迁至按需包，不再有常驻的 app_control 组（REQ-235）。
    assert "app_control" not in ids
    for pid in ("app_navigation", "app_document", "app_agent", "app_settings"):
        assert f"pack:{pid}" in ids
    assert "auth_required" in ids
    for pid in ("academic", "media", "database"):
        assert f"pack:{pid}" in ids
    assert "conditional:science" in ids
    assert "conditional:zim" in ids
    assert "conditional:project" in ids


def test_app_control_lives_in_on_demand_packs():
    data = build_tools_catalog()
    nav = next(g for g in data["groups"] if g["id"] == "pack:app_navigation")
    assert nav["kind"] == "pack"
    names = {t["name"] for t in nav["tools"]}
    assert {
        "app_inspect",
        "open_view",
        "open_workspace_file",
        "open_settings_tab",
    }.issubset(names)
    inspect = next(t for t in nav["tools"] if t["name"] == "app_inspect")
    assert "on_demand" in inspect["badges"]

    # 需要打开文件的任务不必加载整个导航包；设置包同样自带只读检查。
    document = next(g for g in data["groups"] if g["id"] == "pack:app_document")
    assert {"app_inspect", "open_workspace_file"} <= {t["name"] for t in document["tools"]}
    settings = next(g for g in data["groups"] if g["id"] == "pack:app_settings")
    assert {"app_inspect", "open_settings_tab"} <= {t["name"] for t in settings["tools"]}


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


def test_companion_catalog_lists_contextual_tools_without_opening_user_state(monkeypatch):
    from tlb_agent.tools.goal_work import build_goal_work_tools
    def unexpected():
        raise AssertionError('settings inventory must not open companion state')
    monkeypatch.setattr('tlb_agent.core.companion_messages.get_companion_message_store', unexpected)
    data = build_tools_catalog()
    group = next(g for g in data['groups'] if g['id'] == 'conditional:companion')
    entries = {t['name']: t for t in group['tools']}
    assert {t.name for t in build_goal_work_tools('companion:b:goal:' + '0' * 32)} <= entries.keys()
    assert {'companion_task_status', 'companion_task_revise', 'companion_task_dispatch', 'companion_task_control', 'inspect_project', 'switch_project', 'read_project_file'} <= entries.keys()
    assert all(t['display_name'] != t['name'] and t['description'] and t['badges'] == ['conditional'] for t in entries.values())
    assert '自主 B' in entries['goal_source_variant']['description']
    assert 'read_file' in entries['read_project_file']['description']
    shared = next(g for g in data['groups'] if g['id'] == 'conditional:discovery')
    assert {'list_projects', 'suggest_project_binding', 'search_conversation_history', 'read_conversation_history'} == {t['name'] for t in shared['tools']}
