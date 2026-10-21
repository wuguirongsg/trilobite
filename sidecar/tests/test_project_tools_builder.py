"""feat-121/122：project tool builder 与只读工具单元测试（mock Host）。"""

import json
from types import SimpleNamespace

from tlb_agent.tools.project_tools import (
    ConversationProjectBinding,
    ModelCapabilities,
    ProjectFocusScope,
    ResolvedProjectScope,
    _search_snapshot,
    append_project_tools,
    build_unbound_project_discovery_tools,
    build_project_tools,
    capabilities_for_tier,
)


def test_capabilities_stub_by_tier():
    assert capabilities_for_tier("tiny").project == "read"
    assert capabilities_for_tier("light").project == "delegated_write"
    assert capabilities_for_tier("full").project == "proposal"


def test_no_binding_returns_no_tools():
    tools = build_project_tools(
        None,
        None,
        ModelCapabilities(tier="full", project="proposal"),
        session_id="s1",
    )
    assert tools == []


def test_unbound_chat_removes_workspace_tools_but_keeps_shell_and_discovery(monkeypatch):
    import tlb_agent.tools.project_tools as pt

    monkeypatch.setattr(
        pt,
        "resolve_scope_for_session",
        lambda _session_id: ResolvedProjectScope("s1", None, None, "none"),
    )
    base = [
        SimpleNamespace(name=name)
        for name in [
            "list_dir", "read_file", "search_files", "write_file", "edit_file",
            "search_workspace_semantic", "open_workspace_file", "shell_exec",
            "shell_exec_global", "web_search", "get_current_time",
        ]
    ]
    names = {tool.name for tool in append_project_tools(base, session_id="s1", tier="full")}
    assert not {
        "list_dir", "read_file", "search_files", "write_file", "edit_file",
        "search_workspace_semantic", "open_workspace_file",
    } & names
    # shell 工具的 cwd 不隐式取项目工作区，未绑定时保留；是否授权仍由可信根与命令
    # 分类策略逐次判定（见 shell_policy.shell_global_needs_auth）。
    assert {"shell_exec", "shell_exec_global"} <= names
    assert {"web_search", "get_current_time", "list_projects", "suggest_project_binding"} <= names


def test_unbound_discovery_tools_return_summaries_and_only_suggest_after_exact_id(monkeypatch):
    import tlb_agent.tools.project_tools as pt

    calls = []

    def fake_discovery(**kwargs):
        calls.append(kwargs)
        return {
            "projects": [{
                "id": "p1", "title": "Trilobite", "kind": "code", "goal": "Agent",
                "status": "active", "stage": "development", "updatedAt": "now",
            }],
            "total": 1,
        }

    monkeypatch.setattr(pt.host_client, "list_project_discoveries", fake_discovery)
    tools = {tool.name: tool for tool in build_unbound_project_discovery_tools()}
    listed = json.loads(tools["list_projects"].invoke({"query": "trilo", "limit": 5}))
    assert listed["projects"][0]["title"] == "Trilobite"
    assert listed["untrusted_project_data"] is True
    assert calls[0]["offset"] == 0
    suggested = json.loads(tools["suggest_project_binding"].invoke({
        "project_id": "p1", "reason": "用户要求修改代码",
    }))
    assert suggested["project"]["id"] == "p1"
    assert suggested["requires_user_confirmation"] is True
    assert calls[-1]["project_id"] == "p1"


def test_only_global_b_home_can_inspect_project_structure_without_binding(monkeypatch):
    import tlb_agent.tools.project_tools as pt

    monkeypatch.setattr(pt, "resolve_scope_for_session",
                        lambda session_id: ResolvedProjectScope(session_id, None, None, "none"))
    inspected = []

    def inspect(project_id, session_id):
        inspected.append((project_id, session_id))
        return {"project": {"id": project_id}, "requirements": [], "tasks": []}

    def read_file(project_id, session_id, path, offset):
        inspected.append((project_id, session_id, path, offset))
        return {"kind": "file", "content": "fn main() {}"}

    monkeypatch.setattr(pt.host_client, "inspect_companion_project", inspect)
    monkeypatch.setattr(pt.host_client, "read_companion_project_file", read_file)
    home = {tool.name: tool for tool in append_project_tools([], session_id="companion:b:home", tier="full")}
    ordinary = {tool.name for tool in append_project_tools([], session_id="companion:b:one", tier="full")}
    assert "inspect_project" in home
    assert "read_project_file" in home
    assert "suggest_project_binding" not in home
    assert "inspect_project" not in ordinary
    assert "read_project_file" not in ordinary
    assert json.loads(home["inspect_project"].invoke({"project_id": "p1"}))["project"]["id"] == "p1"
    assert json.loads(home["read_project_file"].invoke({
        "project_id": "p1", "path": "src/main.rs", "offset": 2,
    }))["content"] == "fn main() {}"
    assert inspected == [("p1", "companion:b:home"), ("p1", "companion:b:home", "src/main.rs", 2)]


def test_legacy_bound_home_retains_global_discovery(monkeypatch):
    import tlb_agent.tools.project_tools as pt

    binding = ConversationProjectBinding(vault_id="p1", project_id="p1", binding_version=1)
    monkeypatch.setattr(pt, "resolve_scope_for_session",
                        lambda session_id: ResolvedProjectScope(session_id, binding, None, "conversation"))
    monkeypatch.setattr(pt, "build_project_tools", lambda *_args, **_kwargs: [])
    names = {tool.name for tool in append_project_tools([], session_id="companion:b:home", tier="full")}
    assert {"list_projects", "inspect_project", "read_project_file"} <= names


def test_bound_session_gets_readonly_and_proposal_tools():
    binding = ConversationProjectBinding(vault_id="v1", project_id="p1")
    focus = ProjectFocusScope(material_ids=["m1"], scope_revision=2)
    tools = build_project_tools(
        binding,
        focus,
        ModelCapabilities(tier="full", project="proposal"),
        session_id="s1",
    )
    names = {t.name for t in tools}
    assert {
        "get_project_map",
        "search_project_items",
        "read_project_items",
        "get_project_whiteboard_flow",
        "update_project_overview",
        "add_project_requirements",
        "create_project_tasks",
        "update_project_requirement",
        "update_project_task",
    } <= names
    # REQ-23 已退役提案审批通道：proposal 档改为直连落库工具，不再是变更提案工具。
    assert "propose_project_changes" not in names
    assert "get_project_change_status" not in names


def test_tiny_bound_gets_map_search_read():
    binding = ConversationProjectBinding(vault_id="v1", project_id="p1")
    tools = build_project_tools(
        binding,
        ProjectFocusScope(),
        ModelCapabilities(tier="tiny", project="read"),
        session_id="s1",
    )
    names = {t.name for t in tools}
    assert names == {
        "get_project_workspace_summary",
        "get_project_map",
        "search_dev_log",
        "search_project_items",
        "read_project_items",
        "get_project_whiteboard_flow",
    }


def test_light_gets_delegated_status_not_proposal():
    binding = ConversationProjectBinding(vault_id="v1", project_id="p1")
    tools = build_project_tools(
        binding,
        ProjectFocusScope(),
        ModelCapabilities(tier="light", project="delegated_write"),
        session_id="s1",
    )
    names = {t.name for t in tools}
    assert "update_assigned_task_status" in names
    assert "append_dev_log" in names
    assert "propose_project_changes" not in names
    assert "add_project_requirements" not in names
    assert "create_project_tasks" not in names


def test_search_snapshot_filters_and_paginates():
    snap = {
        "materials": [
            {"id": "m1", "title": "Alpha paper", "tags": ["ml"]},
            {"id": "m2", "title": "Beta notes", "tags": []},
        ],
        "contextItems": [{"id": "c1", "title": "Alpha context", "typeKey": "claim"}],
        "tasks": [{"id": "t1", "title": "Write alpha", "status": "todo"}],
        "deliverables": [{"id": "ch1", "title": "Intro", "children": []}],
        "whiteboards": [{"id": "w1", "name": "Flow A"}],
        "scopeRevision": 3,
    }
    page1 = _search_snapshot(snap, "alpha", None, cursor=0, limit=2)
    assert page1["total"] == 3
    assert page1["count"] == 2
    assert page1["truncated"] is True
    assert page1["next_cursor"] == 2
    assert page1["untrusted_project_data"] is True

    mats_only = _search_snapshot(snap, "alpha", ["materials"], cursor=0, limit=10)
    assert mats_only["total"] == 1
    assert mats_only["items"][0]["kind"] == "material"


def test_read_allows_items_outside_focus(monkeypatch):
    binding = ConversationProjectBinding(vault_id="v1", project_id="p1")
    focus = ProjectFocusScope(material_ids=["m1"], context_ids=["c1"], scope_revision=4)
    tools = build_project_tools(
        binding,
        focus,
        ModelCapabilities(tier="light", project="delegated_write"),
        session_id="s1",
    )
    read = next(t for t in tools if t.name == "read_project_items")

    def fake_material(project_id, material_id, session_id, page=None, max_chars=None):
        return {
            "id": material_id,
            "kind": "material",
            "content": "hello",
            "page": page,
            "maxChars": max_chars,
        }

    def fake_focus(project_id, kind, item_id, session_id):
        return {"kind": kind, "id": item_id, "content": {"body": "ctx"}}

    monkeypatch.setattr(
        "tlb_agent.tools.project_tools.host_client.get_material_content",
        fake_material,
    )
    monkeypatch.setattr(
        "tlb_agent.tools.project_tools.host_client.get_focus_item_content",
        fake_focus,
    )

    raw = read.invoke(
        {
            "refs": [
                {"kind": "material", "id": "m1"},
                {"kind": "material", "id": "m2"},
                {"kind": "context", "id": "c1"},
            ]
        }
    )
    data = json.loads(raw)
    assert data["scopeRevision"] == 4
    assert data["items"][0]["id"] == "m1"
    assert data["items"][1]["id"] == "m2"
    assert "code" not in data["items"][1]
    assert data["items"][2]["id"] == "c1"


def test_read_batch_limit_for_tiny():
    binding = ConversationProjectBinding(vault_id="v1", project_id="p1")
    tools = build_project_tools(
        binding,
        ProjectFocusScope(material_ids=["m1", "m2", "m3"]),
        ModelCapabilities(tier="tiny", project="read"),
        session_id="s1",
    )
    read = next(t for t in tools if t.name == "read_project_items")
    raw = read.invoke(
        {
            "refs": [
                {"kind": "material", "id": "m1"},
                {"kind": "material", "id": "m2"},
                {"kind": "material", "id": "m3"},
            ]
        }
    )
    data = json.loads(raw)
    assert data["code"] == "batch_too_large"


def test_get_project_workspace_summary_returns_profile_and_guidance(monkeypatch):
    binding = ConversationProjectBinding(vault_id="v1", project_id="p1")
    tools = build_project_tools(
        binding,
        ProjectFocusScope(),
        ModelCapabilities(tier="full", project="proposal"),
        session_id="s1",
    )
    summary_tool = next(t for t in tools if t.name == "get_project_workspace_summary")

    class FakeHost:
        @staticmethod
        def get_project_snapshot(project_id, session_id):
            return {
                "project": {"id": "p1", "title": "My Code Engine", "path": "/path/to/repo"},
                "workspaceProfile": {
                    "rootPath": "/path/to/repo",
                    "workspaceType": "code",
                    "indicators": ["Cargo.toml"],
                    "keyFiles": ["Cargo.toml", "src/main.rs"],
                    "topStructure": ["Cargo.toml", "src/"],
                },
            }

    import tlb_agent.tools.project_tools as pt
    monkeypatch.setattr(pt, "host_client", FakeHost)

    raw = summary_tool.invoke({})
    data = json.loads(raw)
    assert data["projectId"] == "p1"
    assert data["workspaceType"] == "code"
    assert data["rootPath"] == "/path/to/repo"
    assert "Cargo.toml" in data["indicators"]
    assert "代码工程项目" in data["actionGuidance"]


def test_update_project_overview_calls_host(monkeypatch):
    binding = ConversationProjectBinding(vault_id="v1", project_id="p1")
    tools = build_project_tools(
        binding,
        ProjectFocusScope(),
        ModelCapabilities(tier="full", project="proposal"),
        session_id="s1",
    )
    update_tool = next(t for t in tools if t.name == "update_project_overview")

    called_kwargs = {}

    class FakeHost:
        @staticmethod
        def update_project_overview(project_id, session_id, **kwargs):
            called_kwargs["project_id"] = project_id
            called_kwargs["session_id"] = session_id
            called_kwargs.update(kwargs)
            return {
                "project": {
                    "id": project_id,
                    "title": kwargs.get("title"),
                    "kind": kwargs.get("kind"),
                    "goal": kwargs.get("goal"),
                    "stage": kwargs.get("stage"),
                },
                "untrusted_project_data": True,
            }

    import tlb_agent.tools.project_tools as pt
    monkeypatch.setattr(pt, "host_client", FakeHost)

    res_raw = update_tool.invoke({
        "title": "Trilobite Core",
        "kind": "code",
        "goal": "Build autonomous agent",
        "stage": "development",
        "description": "Autonomous evolving AI agent workspace",
    })
    res = json.loads(res_raw)
    assert res["project"]["title"] == "Trilobite Core"
    assert res["project"]["kind"] == "code"
    assert called_kwargs["project_id"] == "p1"
    assert called_kwargs["session_id"] == "s1"
    assert called_kwargs["goal"] == "Build autonomous agent"
    assert "已成功更新项目总览设定" in res["message"]
