"""Master control and real removal of model-rejected SNN evidence."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tlb_agent.core.snn_evidence import EVIDENCE_NOTICE, SCREEN_PROMPT, screen_evidence
from tlb_agent.core.snn_learning import LearningStore
from test_snn_learning import store, trace, mock_worker

RECORDS = [{'id': 'snn-keep', 'name': 'read_file', 'args': {'path': 'a.md'}, 'output': 'USEFUL_EVIDENCE'},
           {'id': 'snn-drop', 'name': 'read_file', 'args': {'path': 'b.md'}, 'output': 'IRRELEVANT_BODY'}]


def decision(keep=True):
    return {'assessments': [{'id': r['id'], 'useful': keep and i == 0, 'reason': '相关' if keep and i == 0 else '与任务无关'} for i, r in enumerate(RECORDS)]}


class Model:
    calls = 0
    def __init__(self, payload=None): self.payload = decision() if payload is None else payload
    async def ainvoke(self, messages):
        self.calls += 1
        assert messages[0].content == SCREEN_PROMPT
        return AIMessage(content=json.dumps(self.payload))


def test_screen_keeps_only_existing_useful_records_and_audit_is_unchanged():
    model = Model()
    result = asyncio.run(screen_evidence('分析框架', RECORDS, model))
    assert model.calls == 1
    assert [r['id'] for r in result['records']] == ['snn-keep']
    assert 'IRRELEVANT_BODY' not in str(result['records'])
    assert RECORDS[1]['output'] == 'IRRELEVANT_BODY'


@pytest.mark.parametrize('payload', [
    {'assessments': [{'id': 'invented', 'useful': True, 'reason': 'yes'}]},
    {'assessments': []}, {'assessments': [decision()['assessments'][0]] * 2},
    {'assessments': [{'id': 'snn-keep', 'useful': 'true', 'reason': 'yes'}]},
    {'keep_everything': True},
])
def test_invalid_assessments_fail_closed(payload):
    result = asyncio.run(screen_evidence('任务', RECORDS, Model(payload)))
    assert result['status'] == 'invalid' and result['records'] == []


def test_no_execution_means_no_extra_model_call():
    model = Model()
    assert asyncio.run(screen_evidence('任务', [], model))['status'] == 'not_needed'
    assert model.calls == 0


def test_timeout_cancels_judgment_and_removes_all_results(monkeypatch):
    from tlb_agent.core import snn_evidence
    monkeypatch.setattr(snn_evidence, 'SCREEN_TIMEOUT', .01)
    cancelled = []
    class Slow:
        async def ainvoke(self, messages):
            try: await asyncio.sleep(10)
            finally: cancelled.append(True)
    result = asyncio.run(screen_evidence('任务', RECORDS, Slow()))
    assert cancelled == [True] and result['records'] == [] and result['status'] == 'timeout'


def test_master_switch_persists_and_keeps_learning_preference(store, tmp_path):
    store.enqueue(trace(tmp_path), 'queued')
    original = store.active().checkpoint
    store.set_snn_enabled(False)
    assert not store._train_one()
    assert store.begin_review('new') is None
    assert not store.enqueue(trace(tmp_path), 'disabled')
    status = store.status()
    assert status['snn_enabled'] is False and status['enabled'] is True
    assert status['samples_total'] == 1 and status['training_attempts'] == 0
    restored = LearningStore(tmp_path / 'data', store.config)
    assert restored.is_snn_enabled() is False and restored.active().checkpoint == original
    store.set_enabled(False)
    store.set_snn_enabled(True)
    assert store.status()['enabled'] is False


def test_master_off_on_invalidates_training_in_flight(store, tmp_path, monkeypatch):
    store.enqueue(trace(tmp_path), 'inflight')
    mock_worker(store, monkeypatch)
    command = store._command
    def toggle(*args):
        command(*args)
        store.set_snn_enabled(False); store.set_snn_enabled(True)
    monkeypatch.setattr(store, '_command', toggle)
    original = store.active().checkpoint
    store._train_one()
    assert store.active().checkpoint == original
    assert store.status()['trainings'][0]['reason'] == 'active_model_or_learning_changed'


def test_master_route_requires_ui_and_strict_bool(store, monkeypatch):
    from tlb_agent.core import snn_routes
    monkeypatch.setattr(snn_routes, 'get_learning_store', lambda settings: store)
    app = FastAPI(); app.include_router(snn_routes.router); client = TestClient(app)
    assert client.post('/snn/enabled', json={'enabled': False}).status_code == 403
    headers = {'Origin': 'http://localhost:31420'}
    assert client.post('/snn/enabled', json={'enabled': 'false'}, headers=headers).status_code == 422
    assert client.post('/snn/enabled', json={'enabled': False}, headers=headers).json()['snn_enabled'] is False


@pytest.mark.parametrize('master,keep,disable_during_review', [(True, True, False), (True, False, False), (False, True, False), (True, True, True), (True, True, 'off-on'), (True, True, 'store-error')])
def test_analysis_never_receives_rejected_snn_pairs(store, tmp_path, monkeypatch, master, keep, disable_during_review):
    from tlb_agent.agents import research_agent as agent
    from tlb_agent.core import snn_learning, snn_prefetch
    from tlb_agent.core.models import ChatMessage, ChatRequest
    from tlb_agent.tools.files import read_file
    store.set_snn_enabled(master)
    monkeypatch.setenv('TLB_VAULT_PATH', str(tmp_path)); monkeypatch.setenv('TLB_SOURCE_ROOT', '')
    monkeypatch.setenv('TLB_SNN_ENABLED', 'true'); monkeypatch.setenv('TLB_SNN_WORKER', store.config.worker)
    monkeypatch.setenv('TLB_SNN_CHECKPOINT', store.config.checkpoint)
    monkeypatch.setattr(snn_learning, 'get_learning_store', lambda settings: store)
    monkeypatch.setattr(agent, '_get_model_tier', lambda: 'full')
    monkeypatch.setattr(agent, '_build_tools', lambda *a, **k: [read_file])
    monkeypatch.setattr(agent, '_memory_prompt_blocks', lambda *a: '')
    monkeypatch.setattr(agent, '_build_context_message', lambda *a, **k: None)
    def workspace(req):
        req._run_scope_resolved = SimpleNamespace(binding=SimpleNamespace(project_id='snn-filter'))
        req._run_bound_workspace = str(tmp_path)
        return str(tmp_path), 'snn-filter', True, ''
    monkeypatch.setattr(agent, '_resolve_run_workspace', workspace)
    predictions = []
    async def prefetch(**kwargs):
        predictions.append(True)
        for record in RECORDS:
            yield {'type': 'tool_start', 'name': record['name'], 'input': record['args'], 'source': 'snn'}
            yield {'type': 'tool_end', 'name': record['name'], 'output': record['output'], 'ok': True, 'source': 'snn'}
            yield {'type': '__snn_record__', **record}
    monkeypatch.setattr(snn_prefetch, 'prefetch', prefetch)
    primary_requests, screening = [], []
    class ChatModel:
        def bind_tools(self, *a, **k): return self
        async def ainvoke(self, messages):
            screening.append(messages)
            assert messages[0].content == SCREEN_PROMPT
            if disable_during_review == 'store-error':
                def broken(): raise RuntimeError('control unavailable')
                monkeypatch.setattr(store, 'snn_token', broken)
            elif disable_during_review:
                store.set_snn_enabled(False)
                if disable_during_review == 'off-on': store.set_snn_enabled(True)
            return AIMessage(content=json.dumps(decision(keep)))
        async def astream(self, messages):
            primary_requests.append(messages)
            bodies = [m.content for m in messages if isinstance(m, ToolMessage)]
            expected_keep = master and keep and not disable_during_review
            assert len(bodies) == int(expected_keep)
            assert 'IRRELEVANT_BODY' not in str(messages)
            if expected_keep:
                assert 'USEFUL_EVIDENCE' in bodies[0] and 'SNN 自主执行' in bodies[0]
                assert EVIDENCE_NOTICE in messages[0].content
            yield AIMessageChunk(content='已完成当前分析。')
    monkeypatch.setattr(agent, 'get_llm', lambda *a, **k: ChatModel())
    async def run():
        req = ChatRequest(session_id='snn-filter', messages=[ChatMessage(role='user', content='分析当前项目')])
        return [json.loads(c[6:].strip()) async for c in agent.run_chat(req) if c.startswith('data: ')]
    events = asyncio.run(run())
    assert primary_requests and events[-1]['type'] == 'done', events
    assert len(predictions) == len(screening) == int(master)
    if master:
        assert any('IRRELEVANT_BODY' in e.get('output', '') for e in events if e['type'] == 'tool_end')
        review = store.status()['evidence_reviews'][0]
        assert review['kept'] == int(keep and not disable_during_review)
    else:
        assert store.status()['collection_attempts'] == 0
