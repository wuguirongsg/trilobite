# sidecar/tests/test_tools_catalog.py
from tlb_agent.tools.catalog import build_tools_catalog


def test_catalog_has_expected_groups():
    data = build_tools_catalog()
    ids = [g["id"] for g in data["groups"]]
    assert ids[0] == "core"
    # 应用控制按需加载（REQ-235），且原四个包已合并为单组 pack:app_control。
    assert "app_control" not in ids
    assert "pack:app_control" in ids
    for legacy in ("app_navigation", "app_document", "app_agent", "app_settings"):
        assert f"pack:{legacy}" not in ids, "合并后旧的四组不应再出现在目录里"
    assert "auth_required" in ids
    for pid in ("academic", "media", "database"):
        assert f"pack:{pid}" in ids
    assert "conditional:science" in ids
    assert "conditional:zim" in ids
    assert "conditional:project" in ids


def test_app_control_pack_carries_every_frontend_tool_once():
    data = build_tools_catalog()
    group = next(g for g in data["groups"] if g["id"] == "pack:app_control")
    assert group["kind"] == "pack"
    assert 'load_tool_pack("app_control")' in group["description"]
    tools = group["tools"]
    names = [t["name"] for t in tools]
    assert {
        "app_inspect",
        "open_view",
        "open_workspace_file",
        "open_settings_tab",
        "document_control",
    } <= set(names)
    # 合并前 app_inspect 出现在四个包里，目录里会被列四遍。
    assert len(names) == len(set(names)), "同一工具不应在包内重复"
    assert all("on_demand" in t["badges"] for t in tools)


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


def test_voice_assistant_tools_are_listed_in_catalog():
    from tlb_agent.voice import read_tools as voice_tools

    data = build_tools_catalog()
    voice_groups = [g for g in data['groups'] if g['id'].startswith('conditional:voice')]
    assert [g['id'] for g in voice_groups] == ['conditional:voice', 'conditional:voice_pack']
    core, packs = voice_groups
    core_names = {t['name'] for t in core['tools']}
    pack_names = {t['name'] for t in packs['tools']}
    listed = core_names | pack_names

    # 语音会话能调用的工具必须全量列出（含 shell_exec、python_repl 这类与主 Agent 同名、
    # 通过语音按需包挂载的工具），不能只列「语音专属」那部分。
    assert listed == set(voice_tools.ARGUMENTS), '语音可调用工具与设置目录不一致'
    assert set(voice_tools.VOICE_CORE_TOOLS) <= core_names
    assert not (core_names & pack_names), '核心与按需包不应重复列出同一工具'
    assert {'shell_exec', 'python_repl', 'shell_exec_global'} <= pack_names
    assert {'start_observation', 'query_observation', 'speak_text'} <= core_names
    assert all(
        t['display_name'] and t['display_name'] != t['name'] and t['description']
        for g in voice_groups
        for t in g['tools']
    )
    assert all(t['badges'] == ['conditional'] for t in core['tools'])
    assert all(t['badges'] == ['conditional', 'on_demand'] for t in packs['tools'])


def test_catalog_tools_all_have_display_name_and_description():
    import re
    from pathlib import Path

    meta = Path(__file__).resolve().parents[2] / 'ui' / 'src' / 'components' / 'agent' / 'toolMeta.ts'
    keyed = set(re.findall(r'^\s+([a-z0-9_]+):\s*"agent\.tools\.actions\.', meta.read_text(encoding='utf-8'), re.M))
    # 第三方 MCP 工具是运行期注册进来的（名称与描述由服务方声明），不参与静态可读名检查。
    entries = [
        t
        for g in build_tools_catalog()['groups']
        if g.get('source') != 'mcp'
        for t in g['tools']
    ]
    unnamed = [
        t['name'] for t in entries
        if t['name'] not in keyed and not (t.get('display_name') and t['display_name'] != t['name'])
    ]
    assert unnamed == [], f'工具缺少可读显示名: {unnamed}'
    undescribed = [t['name'] for t in entries if not (t.get('description') or '').strip()]
    assert undescribed == [], f'工具缺少描述: {undescribed}'
