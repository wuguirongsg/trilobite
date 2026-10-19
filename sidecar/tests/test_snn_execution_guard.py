"""Admission and context guards: a prediction is never execution authority."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from tlb_agent.core.snn_learning import LearningStore, _write
from tlb_agent.core.snn_prefetch import (
    CONTEXT_BYTES, MAX_AUTONOMOUS_CALLS, canonical_action, context_records,
    execution_prefix, prefetch, task_key, workspace_key,
)

TASK = 'read a.md b.md c.md'


def fixture_model(tmp_path, actions):
    path = tmp_path / 'model.json'
    _write(path, {'execution_prefixes': [{'scope': workspace_key(tmp_path), 'task': task_key(TASK),
        'review_version': 'snn-teacher-review-v1', 'actions': actions}]})
    LearningStore._manifest(path)
    return path


def fake_process(monkeypatch, choices):
    spawned = []
    class Worker:
        returncode = None
        def __init__(self):
            self.responses = []; self.index = 0
            self.stdin = SimpleNamespace(write=self.write, drain=self.drain)
            self.stdout = SimpleNamespace(readline=self.readline)
        def write(self, data):
            observation = json.loads(data)['observation']
            target = choices[min(self.index, len(choices) - 1)]
            self.index += 1
            selected = next(c['id'] for c in observation['candidates'] if c['tool'] == 'read_file' and json.loads(c['argument'])['path'] == target)
            self.responses.append(json.dumps({'candidate_id': selected}).encode() + b'\n')
        async def drain(self): pass
        async def readline(self): return self.responses.pop(0)
        def kill(self): self.returncode = -9
        async def wait(self): return self.returncode
    async def spawn(*args, **kwargs):
        worker = Worker(); spawned.append(worker); return worker
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)
    return spawned


def run_prefetch(tmp_path, monkeypatch, *, choices, allow=True, fail=False):
    actions = [canonical_action(tmp_path, 'read_file', {'path': p, 'limit': 80}) for p in ['a.md', 'b.md', 'c.md']]
    path = fixture_model(tmp_path, actions)
    spawned = fake_process(monkeypatch, choices)
    called = []
    async def invoke(tool, args):
        called.append(args)
        return 'not found' if fail else 'real evidence'
    async def run():
        return [e async for e in prefetch(task=TASK, root=tmp_path, tools={'read_file': object()},
            worker=str(tmp_path / 'act'), checkpoint=str(path), invoke=invoke, allow_execution=allow)]
    events = asyncio.run(run())
    assert spawned[0].returncode is not None
    return events, called


def test_unrelated_prediction_is_blocked_before_first_tool(tmp_path, monkeypatch):
    events, called = run_prefetch(tmp_path, monkeypatch, choices=['c.md'])
    assert called == []
    assert events[-1]['reason'] == 'unreviewed_action'
    assert not any(e['type'] == 'tool_start' for e in events)


def test_divergent_second_prediction_stops_after_one_tool(tmp_path, monkeypatch):
    events, called = run_prefetch(tmp_path, monkeypatch, choices=['a.md', 'c.md'])
    assert [a['path'] for a in called] == ['a.md']
    assert events[-1]['status'] == 'blocked'


def test_long_chain_stops_at_two_calls_even_when_permitted(tmp_path, monkeypatch):
    events, called = run_prefetch(tmp_path, monkeypatch, choices=['a.md', 'b.md', 'c.md'])
    assert len(called) == MAX_AUTONOMOUS_CALLS == 2
    assert events[-1]['status'] == 'defer'
    assert events[-1]['reason'] == 'execution_budget'


def test_context_dependent_task_only_predicts(tmp_path, monkeypatch):
    events, called = run_prefetch(tmp_path, monkeypatch, choices=['a.md'], allow=False)
    assert called == []
    assert events[-1]['status'] == 'shadow'
    assert events[-1]['reason'] == 'context_required'


def test_first_failed_tool_stops_without_trying_other_files(tmp_path, monkeypatch):
    events, called = run_prefetch(tmp_path, monkeypatch, choices=['a.md', 'b.md'], fail=True)
    assert len(called) == 1
    assert events[-1]['reason'] == 'tool_failed'


def test_authorization_is_exact_task_and_project_bound(tmp_path):
    actions = [canonical_action(tmp_path, 'read_file', {'path': 'a.md'})]
    model = json.loads(fixture_model(tmp_path, actions).read_text())
    assert execution_prefix(model, TASK, tmp_path) == actions
    assert execution_prefix(model, TASK + ' 不要读文件', tmp_path) == []
    assert execution_prefix(model, TASK, tmp_path / 'other-project') == []
    assert execution_prefix({}, TASK, tmp_path) == []


def test_context_excerpt_is_bounded_utf8_and_does_not_mutate_audit():
    records = [{'id': str(i), 'name': 'read_file', 'args': {'path': 'README.md'}, 'output': '无关长正文' * 10_000} for i in range(6)]
    selected = context_records(records)
    assert len(selected) == 2
    assert sum(len(r['output'].encode()) for r in selected) <= CONTEXT_BYTES
    assert all('excerpt only' in r['output'] for r in selected)
    assert all(r['output'] == '无关长正文' * 10_000 for r in records)


def test_server_does_not_replay_snn_history_body():
    from tlb_agent.agents.research_agent import _assistant_from_history
    from tlb_agent.core.models import ChatMessage, ChatToolTrace
    message = ChatMessage(role='assistant', content='done', tool_trace=[
        ChatToolTrace(name='read_file', source='snn', input={'path': 'decision.md'}, output='UNRELATED_BODY' * 1000),
        ChatToolTrace(name='read_file', input={'path': 'needed.md'}, output='NORMAL_EVIDENCE')])
    content = _assistant_from_history(message).content
    assert 'UNRELATED_BODY' not in content
    assert 'NORMAL_EVIDENCE' in content
    assert 'SNN read_file' in content


@pytest.mark.parametrize('scope,history,attachment,allowed', [
    ({}, False, False, True),
    ({'project_title': 'Project', 'workspace_path': '/bound/root', 'material_ids': [], 'task_ids': []}, False, False, True),
    ({'material_ids': ['document']}, False, False, False),
    ({'task_title': 'another task'}, False, False, False),
    ({'unknown_context': 'extra'}, False, False, False),
    ({}, True, False, False),
    ({}, False, True, False),
])
def test_request_context_gate_allows_project_identity_but_not_hidden_context(scope, history, attachment, allowed):
    from tlb_agent.core.models import ChatMessage, ChatRequest
    from tlb_agent.core.snn_prefetch import execution_context_allowed
    messages = [ChatMessage(role='assistant', content='welcome'), ChatMessage(role='user', content=TASK)]
    if history:
        messages += [ChatMessage(role='assistant', content='already read the file'), ChatMessage(role='user', content=TASK)]
    if attachment:
        messages[-1].ui_action = {'new_context': True}
    req = ChatRequest(messages=messages, context_scope=scope)
    assert execution_context_allowed(req) is allowed


def test_master_off_prevents_worker_start(tmp_path, monkeypatch):
    async def disabled(): return False
    async def forbidden(*args, **kwargs): raise AssertionError('SNN is off')
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', forbidden)
    async def run():
        return [e async for e in prefetch(task=TASK, root=tmp_path, tools={}, worker='missing', checkpoint='missing', invoke=forbidden, enabled_check=disabled)]
    assert asyncio.run(run())[-1]['status'] == 'disabled'


def test_master_off_stops_next_call_without_deleting_first_audit(tmp_path, monkeypatch):
    actions = [canonical_action(tmp_path, 'read_file', {'path': p, 'limit': 80}) for p in ['a.md', 'b.md']]
    path = fixture_model(tmp_path, actions)
    fake_process(monkeypatch, ['a.md', 'b.md'])
    called = []
    async def enabled(): return not called
    async def invoke(tool, args):
        called.append(args); return 'first completed result'
    async def run():
        return [e async for e in prefetch(task=TASK, root=tmp_path, tools={'read_file': object()}, worker=str(tmp_path / 'act'),
            checkpoint=str(path), invoke=invoke, enabled_check=enabled)]
    events = asyncio.run(run())
    assert len(called) == 1
    assert events[-1]['status'] == 'disabled'
    assert any(e['type'] == 'tool_end' and e['output'] == 'first completed result' for e in events)
