"""Opt-in Python tool → Rust broker tests, using only temporary data.

TLB_TEST_COMPANION_RUST_BRIDGE=1 enables the actual Cargo test adapter. Only
HTTP transport/finish delivery is substituted: scope, tool invocation, SQLite
schema, Rust deserialization and action reservation are production code.
"""
import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from tlb_agent.core import host_client, workspace_context
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_messages import CompanionMessageStore

pytestmark = pytest.mark.skipif(
    os.environ.get('TLB_TEST_COMPANION_RUST_BRIDGE') != '1',
    reason='opt-in Rust/Python tool bridge: set TLB_TEST_COMPANION_RUST_BRIDGE=1',
)


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    cargo = shutil.which('cargo')
    assert cargo, 'Cargo is required for the explicitly enabled bridge tests'
    repo = Path(__file__).resolve().parents[2]
    path = tmp_path / 'runs.db'
    messages = CompanionMessageStore(path)
    CompanionDesireStore(path).control('resume')
    goals = CompanionGoalStore(path)
    calls, finishes = [], []

    def transport(endpoint, payload, **_kwargs):
        if endpoint == '/companion/goal-actions/finish':
            finishes.append(payload)
            return {'ok': True}
        assert endpoint in {'/companion/goal-actions/check', '/companion/goal-actions/write'}
        number = len(calls)
        request = tmp_path / f'request-{number}.json'
        response = tmp_path / f'response-{number}.json'
        # Fixed temporary workspace owned by this fixture, never a model path.
        root = tmp_path / 'project'
        request.write_text(json.dumps({'db_path': str(path), 'root': str(root.resolve()) if root.is_dir() else None,
                                      'operation': 'write' if endpoint.endswith('/write') else 'check', 'request': payload}))
        result = subprocess.run(
            [cargo, 'test', '--manifest-path', str(repo / 'src-tauri/Cargo.toml'), '--lib',
             'companion_policy::tests::python_goal_action_bridge', '--', '--ignored', '--exact'],
            cwd=repo, env={**os.environ, 'TLB_TEST_GOAL_BRIDGE_REQUEST': str(request),
                           'TLB_TEST_GOAL_BRIDGE_RESPONSE': str(response)},
            capture_output=True, text=True, timeout=180,
        )
        assert result.returncode == 0, (result.stdout + result.stderr)[-4000:]
        assert response.is_file(), 'the Rust adapter did not execute'
        receipt = json.loads(response.read_text())
        if endpoint.endswith('/check'):
            calls.append((payload, receipt))
        return receipt

    monkeypatch.setattr(host_client, '_post', transport)
    return messages, goals, calls, finishes


def task(bridge, project_id=None):
    messages, goals, _, _ = bridge
    goal = goals.save_user(start_enabled=True, statement='核对公开研究结果', success_signal='结果可验证', project_id=project_id)
    node = goals.add_plan(goal['goal_id'], 1, [{'key': 'calculate', 'title': '计算公开数据',
        'success_signal': '计算结果准确', 'project_id': project_id}], [], '研究计划', set())[0]
    goals.begin(goal['goal_id'], 1, node['node_id'], 'research-run')
    cid = conversation_id(goal['goal_id'])
    messages.create_task(task_id='research-a', conversation_id=cid, objective=node['title'],
        success_signal=node['success_signal'], project_id=project_id, binding_version=1 if project_id else None,
        origin='desire', desire_id=goal['goal_id'], goal_source='user')
    goals.link_task(goal, node['node_id'], 'research-a')
    messages.set_task_status(cid, 'research-a', 'running', allowed=('queued',))
    return GoalExecution(goals.db_path, goal['goal_id'], goal['phase_id'], 'research-run',
                         node['node_id'], 'research-a', policy_version=1, goal_version=1,
                         control_version=CompanionDesireStore(goals.db_path).state()['control_version'], task_revision=1), cid


def invoke(scope, cid, root, *, workspace_project=None, args=None):
    from tlb_agent.agents.research_agent import _invoke_tool_with_parent_policy, calculator
    token = workspace_context.set_run_workspace(root=root, project_id=workspace_project or 'default',
                                                 bound=workspace_project is not None)
    try:
        with bind_execution(scope):
            return asyncio.run(_invoke_tool_with_parent_policy(
                calculator, args or {'expression': '2+2'}, session_id=cid))
    finally:
        workspace_context.reset_run_workspace(token)


@pytest.mark.parametrize('project_id', [None, 'project-1'])
def test_real_a_tool_passes_rust_gate_with_or_without_a_project(bridge, tmp_path, project_id):
    scope, cid = task(bridge, project_id)
    assert invoke(scope, cid, tmp_path, workspace_project=project_id) == '4'
    _, goals, calls, finishes = bridge
    payload, receipt = calls[0]
    assert payload['task_id'] == scope.task_id and payload['node_id'] == scope.node_id
    assert payload['project_id'] == (project_id or 'default')
    assert receipt['kind'] == 'allow' and receipt['action']['class'] == 'tool'
    assert finishes == [{'action_id': payload['action_id'], 'ok': True}]
    with goals.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM companion_goal_action_usage').fetchone()[0] == 1
        row = conn.execute('SELECT action_json FROM companion_goal_broker_actions').fetchone()
        action = json.loads(row[0])
        assert action['execution_task_id'] == scope.task_id
        assert action['execution_run_id'] == scope.run_id


@pytest.mark.parametrize('read_only',[False,True])
def test_b_goal_management_uses_the_real_host_gate_without_widening_a_tools(bridge,tmp_path,monkeypatch,read_only):
    from tlb_agent.agents.research_agent import _invoke_tool_with_parent_policy
    from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
    from tlb_agent.core.companion_autonomy import CompanionAutonomyController
    from tlb_agent.core.models import ChatRequest
    from tlb_agent.tools.companion_goal import GoalTurn,bind_goal_turn,build_companion_goal_tools
    a_scope,cid=task(bridge)
    messages,goals,calls,_=bridge
    if read_only:
        with goals.connect() as conn:
            conn.execute("UPDATE companion_goal_nodes SET access_mode='read_only' WHERE node_id=?",(a_scope.node_id,))
    runtime=CompanionAutonomyController(CompanionDesireStore(goals.db_path),messages).goal_runtime
    supervisor=ChatRunSupervisor(goals.db_path)
    monkeypatch.setattr('tlb_agent.core.companion_goal_runtime.get_chat_supervisor',lambda:supervisor)
    goal=goals.goal(a_scope.goal_id);node=goals.nodes(a_scope.goal_id)[0]
    req=ChatRequest(session_id=cid,messages=[],run_id=a_scope.run_id)
    scope=replace(a_scope,task_id=None,task_revision=None)
    turn=GoalTurn(runtime,req,goal,node,[],runtime.context_payload(goal,node,[]))
    token=workspace_context.set_run_workspace(root=tmp_path,project_id='default',bound=False)
    try:
        with bind_execution(scope),bind_goal_turn(turn):
            fn=next(t for t in build_companion_goal_tools(cid) if t.name=='goal_finish')
            result=asyncio.run(_invoke_tool_with_parent_policy(fn,{'action':'wait','reason':'等待A结果'},session_id=cid))
        assert json.loads(result)['action']=='wait'
        assert calls[-1][0]['tool']=='goal_finish' and calls[-1][0]['task_id'] is None
        assert calls[-1][1]['kind']=='allow'
        # Even an exclusive A cannot impersonate a B management tool at the Host.
        forged={**calls[-1][0],'action_id':'forged-a-management','task_id':a_scope.task_id,
                'task_revision':a_scope.task_revision}
        denied=host_client.check_companion_goal_action(forged)
        assert denied['kind']=='deny' and 'b_management_tool_requires_b' in denied['reason']
    finally:
        workspace_context.reset_run_workspace(token)


@pytest.mark.parametrize('forgery', ['node', 'workspace_project', 'argument_project'])
def test_unbound_a_cannot_turn_default_bucket_into_another_project_grant(bridge, tmp_path, forgery):
    scope, cid = task(bridge)
    args = {'expression': '2+2'}
    if forgery == 'node':
        scope = replace(scope, node_id='another-node')
    elif forgery == 'argument_project':
        args['project_id'] = 'project-2'
    with pytest.raises(ValueError, match='goal_task_scope_inactive'):
        invoke(scope, cid, tmp_path, args=args,
               workspace_project='project-2' if forgery == 'workspace_project' else None)
    _, goals, calls, finishes = bridge
    assert calls[0][1]['kind'] == 'deny'
    assert finishes == []
    with goals.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM companion_goal_action_usage').fetchone()[0] == 0


def test_stopped_or_revised_goal_never_reaches_the_host_or_tool(bridge, tmp_path):
    scope, cid = task(bridge)
    messages, goals, calls, finishes = bridge
    CompanionDesireStore(messages.db_path).control('pause')
    with pytest.raises(ValueError, match='goal_autonomy_stopped'):
        invoke(scope, cid, tmp_path)
    CompanionDesireStore(messages.db_path).control('resume')
    goals.save_user(goal_id=scope.goal_id, version=1, statement='已修订研究方向', success_signal='新验收')
    with pytest.raises(ValueError, match='goal_phase_inactive'):
        invoke(scope, cid, tmp_path)
    assert calls == [] and finishes == []


@pytest.mark.parametrize('role', ['b', 'a'])
def test_real_user_goal_file_tool_writes_own_python_through_rust_without_a_proposal(bridge, tmp_path, role):
    from tlb_agent.agents.research_agent import _invoke_tool_with_parent_policy
    from tlb_agent.tools.files import write_file
    from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
    root = tmp_path / 'project'
    (root / 'sidecar/tlb_agent').mkdir(parents=True)
    (root / 'src-tauri').mkdir()
    scope, cid = task(bridge, project_id='project-1')
    messages, goals, calls, finishes = bridge
    if role == 'b':
        with goals.connect() as conn:
            conn.execute("UPDATE companion_tasks SET status='completed' WHERE task_id=?", (scope.task_id,))
        scope = replace(scope, task_id=None, task_revision=None)
    # Production ChatRunSupervisor schema, running worker fixture (no model).
    from tlb_agent.core.chat_run_supervisor import _SCHEMA
    with goals.connect() as conn:
        conn.executescript(_SCHEMA)
        conn.execute("INSERT INTO chat_runs(run_id,conversation_id,turn_id,status,created_at) "
                     "VALUES (?,?,'fixture','running',0)", (scope.run_id, cid))
    token = workspace_context.set_run_workspace(root=root.resolve(), project_id='project-1', bound=True)
    try:
        with bind_execution(scope):
            result = asyncio.run(_invoke_tool_with_parent_policy(write_file,
                {'path': 'sidecar/tlb_agent/tui/client.py', 'content': 'print("TUI entry")\n'}, session_id=cid))
    finally:
        workspace_context.reset_run_workspace(token)
    assert 'goal_action_denied' not in result
    assert (root / 'sidecar/tlb_agent/tui/client.py').read_text() == 'print("TUI entry")\n'
    assert calls[0][1]['kind'] == 'allow'
    assert GoalDecisionStore(messages.db_path).snapshot() == []
    assert finishes == [{'action_id': calls[0][0]['action_id'], 'ok': True}]
    with goals.connect() as conn:
        row = conn.execute('SELECT action_json,status,decision_id FROM companion_goal_broker_actions').fetchone()
        assert row['status'] == 'written' and row['decision_id'] is None
        assert Path(json.loads(row['action_json'])['rollback_point']).is_file()
