import asyncio
import json

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk

from tlb_agent.agents import research_agent as agent
from tlb_agent.core import host_client, workspace_context
from tlb_agent.core.companion_project_selection import bind_b_project_switch, prepare_b_project_switch
from tlb_agent.core.models import ChatMessage, ChatRequest
from tlb_agent.tools import files, project_tools


def mock_projects(monkeypatch, tmp_path):
    roots = {key: tmp_path / key for key in ("p1", "p2")}
    for key, root in roots.items():
        root.mkdir()
        (root / "AGENTS.md").write_text(f"unique rules for {key}", encoding="utf-8")
        (root / "note.md").write_text("before", encoding="utf-8")
    grants = {}

    def issue(conversation_id, selection_id, project_id):
        if project_id not in roots:
            raise RuntimeError("project not found")
        assert conversation_id == "companion:b:home"
        scope_id = "companion-scope:" + selection_id
        grants[scope_id] = project_id
        return {"projectId": project_id, "scopeSessionId": scope_id, "version": 1}

    def snapshot(project_id, session_id):
        assert grants[session_id] == project_id
        return {"project": {"id": project_id, "title": project_id, "path": str(roots[project_id])}}

    monkeypatch.setattr(host_client, "issue_companion_task_scope", issue)
    monkeypatch.setattr(host_client, "get_project_snapshot", snapshot)
    monkeypatch.setattr(host_client, "get_conversation_project_scope", lambda session_id: {
        "binding": {"projectId": grants[session_id], "vaultId": grants[session_id], "bindingVersion": 1}
        if session_id in grants else None,
    })
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_SOURCE_ROOT", "")
    return roots


def test_switch_is_only_exposed_to_global_b_and_invalid_selection_keeps_scope(monkeypatch, tmp_path):
    mock_projects(monkeypatch, tmp_path)
    session = "companion:b:home"
    for origin in ("inner_a", "user"):
        with bind_b_project_switch(session, origin, "run"):
            assert "switch_project" not in {t.name for t in project_tools.build_unbound_project_discovery_tools(session)}
            with pytest.raises(ValueError):
                prepare_b_project_switch("p1")

    async def scenario():
        req = ChatRequest(session_id=session, origin="inner_b", messages=[])
        with project_tools.bind_companion_task_scope(session, None), bind_b_project_switch(session, "inner_b", "run"):
            with agent._run_workspace_scope(req, (str(tmp_path), "default", False, "")):
                grant = await asyncio.to_thread(prepare_b_project_switch, "project:p1")
                await agent._activate_b_project_selection(req, grant)
                assert project_tools.resolve_scope_for_session(session).binding.project_id == "p1"
                with pytest.raises(RuntimeError, match="not found"):
                    await asyncio.to_thread(prepare_b_project_switch, "missing")
                assert workspace_context.workspace_project_id() == "p1"
                assert project_tools.resolve_scope_for_session(session).binding.project_id == "p1"
        assert workspace_context.current() is None
        assert project_tools.resolve_scope_for_session(session).binding is None

    asyncio.run(scenario())


def test_switching_b_does_not_change_concurrent_a_workspace(monkeypatch, tmp_path):
    roots = mock_projects(monkeypatch, tmp_path)
    ready = asyncio.Event()

    async def b():
        req = ChatRequest(session_id="companion:b:home", origin="inner_b", messages=[])
        with project_tools.bind_companion_task_scope(req.session_id, None), bind_b_project_switch(req.session_id, req.origin, "b-run"):
            with agent._run_workspace_scope(req, (str(tmp_path), "default", False, "")):
                await agent._activate_b_project_selection(req, await asyncio.to_thread(prepare_b_project_switch, "p2"))
                ready.set()
                await asyncio.sleep(0)
                assert workspace_context.workspace_root() == roots["p2"]

    async def a():
        with agent._run_workspace_scope(None, (str(roots["p1"]), "p1", True, "")):
            await ready.wait()
            assert workspace_context.workspace_root() == roots["p1"]

    async def scenario():
        await asyncio.gather(b(), a())

    asyncio.run(scenario())


@pytest.mark.parametrize("mixed_batch,revoke_first", [(False, False), (True, False), (False, True)])
def test_real_react_switch_rebuilds_tools_and_routes_edits(monkeypatch, tmp_path, mixed_batch, revoke_first):
    roots = mock_projects(monkeypatch, tmp_path)
    monkeypatch.setenv("TLB_REFLECTION_BEFORE_SAVE", "false")
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "full")
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *args: "")
    monkeypatch.setattr(agent, "_build_tools", lambda session_id, *args, **kwargs: project_tools.append_project_tools(
        [files.edit_file], session_id=session_id, tier="full",
    ))
    writes = []

    def write(*, path, content, project_id):
        writes.append(project_id)
        (roots[project_id] / path).write_text(content, encoding="utf-8")
        return {"path": path}

    monkeypatch.setattr(host_client, "write_workspace_file", write)

    class Model:
        def bind_tools(self, tools, **kwargs):
            self.names = {t.name for t in tools}
            return self

        async def astream(self, messages):
            yield AIMessageChunk(content="两项目处理完成。")

    monkeypatch.setattr(agent, "get_llm", lambda *args, **kwargs: Model())
    actions = [
        [("switch_project", {"project_id": "p1"})],
        [("edit_file", {"path": "note.md", "old_str": "before", "new_str": "after-one"})],
        [("switch_project", {"project_id": "p2"})],
        [("edit_file", {"path": "note.md", "old_str": "before", "new_str": "after-two"})],
    ]
    if mixed_batch:
        actions.insert(0, [("switch_project", {"project_id": "p1"}),
                           ("edit_file", {"path": "note.md", "old_str": "before", "new_str": "WRONG"})])
    step = 0

    async def choose(model, messages):
        nonlocal step
        if step < len(actions):
            calls = actions[step]
            if calls[0][0] == "edit_file":
                assert "edit_file" in model.names
                pid = "p1" if step == (2 if mixed_batch else 1) else "p2"
                assert workspace_context.workspace_project_id() == pid
                assert any(f"unique rules for {pid}" in str(m.content) for m in messages)
                if revoke_first and pid == "p1":
                    selected_scope = project_tools.resolve_scope_for_session("companion:b:home").session_id
                    original = host_client.get_conversation_project_scope

                    def revoked(session_id):
                        if session_id == selected_scope:
                            raise RuntimeError("task_project_moved")
                        return original(session_id)

                    monkeypatch.setattr(host_client, "get_conversation_project_scope", revoked)
            tool_calls = [{"name": name, "args": args, "id": f"c{step}-{i}"} for i, (name, args) in enumerate(calls)]
            step += 1
            yield {"type": "__message__", "message": AIMessage(content="", tool_calls=tool_calls)}
        else:
            yield {"type": "__message__", "message": AIMessage(content="两项目处理完成。")}

    monkeypatch.setattr(agent, "_astream_message_with_thought", choose)

    async def scenario():
        req = ChatRequest(session_id="companion:b:home", origin="inner_b",
                          messages=[ChatMessage(role="user", content="处理两个项目")],
                          llm_override={"provider": "ollama", "model": "test", "baseUrl": "http://localhost:11434/v1"})
        events = [json.loads(chunk.removeprefix("data: ").strip()) async for chunk in agent.run_chat(req)]
        assert not [event for event in events if event["type"] == "error"]
        assert [event["project_id"] for event in events if event["type"] == "project_switched"] == ["p1", "p2"]
        assert workspace_context.current() is None
        assert project_tools.resolve_scope_for_session(req.session_id).binding is None

    asyncio.run(scenario())
    assert writes == (["p2"] if revoke_first else ["p1", "p2"])
    assert (roots["p1"] / "note.md").read_text() == ("before" if revoke_first else "after-one")
    assert (roots["p2"] / "note.md").read_text() == "after-two"


def test_real_react_suspends_for_durable_goal_decision_without_popup_or_write(monkeypatch, tmp_path):
    from tlb_agent.core.companion_goals import CompanionGoalStore
    from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
    from tlb_agent.core.companion_goal_policy import GoalActionPending
    from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
    roots = mock_projects(monkeypatch, tmp_path)
    goals = CompanionGoalStore(tmp_path / 'runs.db')
    goal = goals.save_user(start_enabled=True, statement='修改说明文件', success_signal='内容正确')
    monkeypatch.setenv('TLB_REFLECTION_BEFORE_SAVE','false')
    monkeypatch.setattr(agent,'_get_model_tier',lambda: 'full')
    monkeypatch.setattr(agent,'_memory_prompt_blocks',lambda *a: '')
    def resolve(req):
        from types import SimpleNamespace
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(roots['p1']), 'p1', False, ''
    monkeypatch.setattr(agent,'_resolve_run_workspace',resolve)
    monkeypatch.setattr(agent,'_build_tools',lambda *a,**kw: [files.edit_file])
    class Model:
        def bind_tools(self,*a,**kw): return self
        async def astream(self,*a,**kw):
            raise AssertionError('must stop before final-answer inference')
            yield AIMessageChunk(content='')
    monkeypatch.setattr(agent,'get_llm',lambda *a,**kw: Model())
    async def choose(*a,**kw):
        yield {'type':'__message__','message':AIMessage(content='',tool_calls=[{'name':'edit_file','args':{'path':'note.md','old_str':'before','new_str':'changed'},'id':'edit-one'}])}
    monkeypatch.setattr(agent,'_astream_message_with_thought',choose)
    def check(payload):
        assert payload['goal_id'] == goal['goal_id']
        assert payload['workspace_root'] == str(roots['p1'])
        assert payload['policy_version'] == 1
        receipt = {'kind':'ask','reason':'需要同意','policy_version':1,'fingerprint':'react-pending',
                'action':{'tool':'edit_file','args':payload['args'],'supported':True,'class':'file_write','project_id':'p1'}}
        store = GoalDecisionStore(goals.db_path)
        draft = store.propose(GoalExecution(goals.db_path,goal['goal_id'],goal['phase_id'],payload['run_id']),receipt)
        if draft['status']=='draft':
            store.submit(goal['goal_id'],goal['phase_id'],draft['decision_id'],draft['version'],dict(
                title='修改说明文本',problem='说明缺少准确提示',evidence=['note.md:1 before'],change='before替换为changed',
                benefit='提示内容准确',verification='读回note.md核对changed',rollback='恢复before内容'))
        return receipt
    monkeypatch.setattr(host_client,'check_companion_goal_action',check)
    async def popup(*a,**kw): raise AssertionError('goal action must not enter transient popup/model approval')
    monkeypatch.setattr(agent.approval_policy,'decide',popup)
    async def collect():
        events = []
        req = ChatRequest(session_id='companion:b:home',origin='inner_b',messages=[],
                          llm_override={'provider':'ollama','model':'test','baseUrl':'http://localhost:11434/v1'})
        with bind_execution(GoalExecution(goals.db_path,goal['goal_id'],goal['phase_id'],req.run_id,policy_version=1)):
            with pytest.raises(GoalActionPending):
                async for chunk in agent.run_chat(req):
                    events.append(json.loads(chunk.removeprefix('data: ').strip()))
        return events
    events = asyncio.run(collect())
    assert not any(e['type'] == 'error' for e in events)
    assert any(e['type'] == 'tool_end' and e.get('pending_decision') for e in events)
    assert (roots['p1'] / 'note.md').read_text() == 'before'
    assert GoalDecisionStore(goals.db_path).snapshot()[0]['status'] == 'pending'


@pytest.mark.parametrize('tool_name,normal_review,approved', [('read_logs', False, True), ('shell_exec', True, True), ('shell_exec', True, False)])
def test_real_autonomous_react_runs_routine_tools_and_keeps_normal_approval(monkeypatch, tmp_path, tool_name, normal_review, approved):
    from types import SimpleNamespace
    from langchain_core.tools import StructuredTool
    from tlb_agent.core.approval import ApprovalDecision
    from tlb_agent.core.companion_goals import CompanionGoalStore
    from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
    from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
    roots = mock_projects(monkeypatch, tmp_path)
    goals = CompanionGoalStore(tmp_path / 'runs.db')
    goal = goals.save_user(start_enabled=True, statement='自行诊断日志问题', success_signal='有真实执行记录')
    invoked, reviews, broker_calls = [], [], []
    def diagnose(command: str = '') -> str:
        invoked.append(command)
        return 'diagnostic result'
    tool = StructuredTool.from_function(diagnose, name=tool_name, description='Fixture diagnostic tool')
    monkeypatch.setenv('TLB_REFLECTION_BEFORE_SAVE', 'false')
    monkeypatch.setattr(agent, '_get_model_tier', lambda: 'full')
    monkeypatch.setattr(agent, '_memory_prompt_blocks', lambda *a: '')
    def resolve(req):
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(roots['p1']), 'p1', False, ''
    monkeypatch.setattr(agent, '_resolve_run_workspace', resolve)
    monkeypatch.setattr(agent, '_build_tools', lambda *a, **kw: [tool])
    monkeypatch.setattr(agent, '_tool_needs_auth', lambda *a: normal_review)
    async def review(*a, **kw):
        reviews.append(True)
        return ApprovalDecision('allow' if approved else 'deny', 'normal session policy', 'fixture')
    monkeypatch.setattr(agent.approval_policy, 'decide', review)
    def check(payload):
        broker_calls.append(payload['tool'])
        return {'kind': 'allow'}
    monkeypatch.setattr(host_client, 'check_companion_goal_action', check)
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', lambda *a: None)
    class Model:
        def bind_tools(self, *a, **kw): return self
        async def astream(self, *a, **kw):
            yield AIMessageChunk(content='诊断结束。')
    monkeypatch.setattr(agent, 'get_llm', lambda *a, **kw: Model())
    round_no = 0
    async def choose(*a, **kw):
        nonlocal round_no
        round_no += 1
        yield {'type': '__message__', 'message': AIMessage(content='' if round_no == 1 else '诊断结束。',
            tool_calls=[{'name': tool_name, 'args': {'command': 'git status'}, 'id': 'diagnostic'}] if round_no == 1 else [])}
    monkeypatch.setattr(agent, '_astream_message_with_thought', choose)
    async def collect():
        req = ChatRequest(session_id='companion:b:home', origin='inner_b', messages=[],
                          llm_override={'provider': 'ollama', 'model': 'test', 'baseUrl': 'http://localhost:11434/v1'})
        with bind_execution(GoalExecution(goals.db_path, goal['goal_id'], goal['phase_id'], req.run_id, policy_version=1)):
            return [json.loads(c.removeprefix('data: ').strip()) async for c in agent.run_chat(req)]
    events = asyncio.run(collect())
    assert invoked == (['git status'] if approved else [])
    assert reviews == ([True] if normal_review else [])
    assert broker_calls == ([tool_name] if approved else [])
    assert any(e['type'] == 'tool_end' and e.get('ok') is approved for e in events)
    assert not any(e['type'] in {'error', 'auth_required', 'companion_decision_required'} for e in events)
    assert GoalDecisionStore(goals.db_path).snapshot() == []
