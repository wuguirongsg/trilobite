"""Model-visible schema and real tool failure → correction → durable success."""
import asyncio
import json

import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import ValidationError

from tlb_agent.core.companion_goal_conversations import bind_speech_phase, conversation_id
from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_procedures import DEFAULT_PROCEDURE, ProcedureStore
from tlb_agent.core.companion_work_ledger import WorkLedger
from tlb_agent.tools.goal_work import build_goal_work_tools


@pytest.fixture
def env(tmp_path):
    messages = CompanionMessageStore(tmp_path / 'runs.db')
    store = CompanionGoalStore(messages.db_path)
    goal = store.save_user(start_enabled=True, statement='测试目标', success_signal='有可核验结果')
    tools = {t.name: t for t in build_goal_work_tools(conversation_id(goal['goal_id']))}
    return store, goal, tools


def body():
    return {**DEFAULT_PROCEDURE.model_dump(), 'title': '本目标工作方法', 'mode': 'once', 'template_id': None}


def test_provider_schema_exposes_limits_conditional_requirements_and_full_body(env):
    _, _, tools = env
    ledger = convert_to_openai_tool(tools['goal_work_ledger'])['function']['parameters']['properties']
    assert ledger['summary']['maxLength'] == 400
    assert 'append/checkpoint REQUIRED' in ledger['summary']['description']
    assert ledger['request_key']['maxLength'] == 160
    assert 'full details' in ledger['data']['description']
    procedure = convert_to_openai_tool(tools['goal_procedure'])['function']['parameters']['properties']
    assert 'save/share REQUIRED' in procedure['reason']['description']
    assert procedure['reason']['maxLength'] == 2000
    nested = next(x for x in procedure['procedure']['anyOf'] if x.get('type') == 'object')
    assert set(nested['required']) == {'title', 'approach', 'information_sources', 'actions', 'deliverables', 'verification', 'mode'}
    assert nested['properties']['interval_seconds']['minimum'] == 60


def test_missing_reason_reports_exact_fix_and_retry_saves_once_through_parent_tool_path(env, monkeypatch):
    from tlb_agent.agents import research_agent
    store, goal, tools = env
    monkeypatch.setattr(research_agent, '_tool_needs_auth', lambda *args: False)
    tool = tools['goal_procedure']
    args = {'operation': 'save', 'procedure': body(), 'expected_revision': 0, 'request_key': 'same-publication'}
    async def invoke(params):
        return await research_agent._invoke_tool_with_parent_policy(tool, params, session_id=conversation_id(goal['goal_id']))
    with bind_speech_phase(goal['goal_id'], goal['phase_id'], store.db_path):
        with pytest.raises(ValidationError, match='procedure_reason_required') as error:
            asyncio.run(invoke(args))
        assert '不要因本错误修改 expected_revision' in str(error.value)
        assert ProcedureStore(store).current(goal['goal_id'], goal['phase_id']) is None
        corrected = {**args, 'reason': '依据用户目标形成第一版方法'}
        first = json.loads(asyncio.run(invoke(corrected)))
        retry = json.loads(asyncio.run(invoke(corrected)))
    assert first['revision'] == 1 and retry['procedure_id'] == first['procedure_id']
    with store.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM companion_goal_procedures WHERE goal_id=?', (goal['goal_id'],)).fetchone()[0] == 1
    assert len(WorkLedger(store).index(goal['goal_id'], goal['phase_id'])['entries']) == 1


def test_missing_actions_is_visible_and_correctable_before_any_publication(env):
    store, goal, tools = env
    incomplete = body(); incomplete.pop('actions')
    args = {'operation': 'save', 'procedure': incomplete, 'reason': '制定方法', 'request_key': 'body'}
    with bind_speech_phase(goal['goal_id'], goal['phase_id'], store.db_path):
        with pytest.raises(ValidationError) as error:
            tools['goal_procedure'].invoke(args)
        assert error.value.errors()[0]['loc'] == ('procedure', 'actions')
        assert ProcedureStore(store).current(goal['goal_id'], goal['phase_id']) is None
        result = json.loads(tools['goal_procedure'].invoke({**args, 'procedure': body()}))
    assert result['procedure']['actions'] == body()['actions']


@pytest.mark.parametrize('operation', ['append', 'checkpoint'])
def test_oversized_summary_feedback_then_correction_preserves_full_data_and_checkpoint(env, operation):
    store, goal, tools = env
    ledger = WorkLedger(store)
    full = '证' * 581
    args = {'operation': operation, 'summary': full, 'data': {'full_report': full, 'next_step': '核对结果'},
            'request_key': 'same-note', 'expected_revision': 0}
    with bind_speech_phase(goal['goal_id'], goal['phase_id'], store.db_path):
        with pytest.raises(ValidationError, match='work_summary_too_long') as error:
            tools['goal_work_ledger'].invoke(args)
        assert '581' in str(error.value) and '400' in str(error.value) and 'data' in str(error.value)
        assert ledger.index(goal['goal_id'], goal['phase_id'])['entries'] == []
        assert ledger.context(goal['goal_id'], goal['phase_id'])['checkpoint_revision'] == 0
        corrected = {**args, 'summary': '完整报告已核对，下一步验证结果'}
        value = json.loads(tools['goal_work_ledger'].invoke(corrected))
        assert json.loads(tools['goal_work_ledger'].invoke(corrected))['entry_id'] == value['entry_id']
    assert value['data'] == args['data']  # No implicit truncation or discarded detail.
    assert len(ledger.index(goal['goal_id'], goal['phase_id'])['entries']) == 1
    assert ledger.context(goal['goal_id'], goal['phase_id'])['checkpoint_revision'] == (1 if operation == 'checkpoint' else 0)


def test_real_revision_conflicts_return_current_version_and_require_reread(env):
    store, goal, tools = env
    with bind_speech_phase(goal['goal_id'], goal['phase_id'], store.db_path):
        procedure = tools['goal_procedure']
        procedure.invoke({'operation': 'save', 'procedure': body(), 'reason': '初版', 'request_key': 'v1'})
        update = {'operation': 'save', 'procedure': {**body(), 'title': '修订后的方法'}, 'reason': '补充方法', 'request_key': 'v2'}
        with pytest.raises(ValueError, match='procedure_revision_conflict') as error:
            procedure.invoke({**update, 'expected_revision': 0})
        assert 'current_revision=1' in str(error.value) and 'goal_procedure read' in str(error.value)
        current = json.loads(procedure.invoke({'operation': 'read'}))
        assert json.loads(procedure.invoke({**update, 'expected_revision': current['revision']}))['revision'] == 2
        work = tools['goal_work_ledger']
        note = {'operation': 'checkpoint', 'summary': '已读资料', 'data': {'cursor': 1}, 'request_key': 'first'}
        work.invoke(note)
        with pytest.raises(ValueError, match='work_checkpoint_conflict') as error:
            work.invoke({**note, 'request_key': 'second'})
        assert 'current_revision=1' in str(error.value) and 'goal_work_ledger list' in str(error.value)
        current = json.loads(work.invoke({'operation': 'list'}))['context']['checkpoint_revision']
        assert json.loads(work.invoke({**note, 'request_key': 'second', 'expected_revision': current}))['checkpoint_revision'] == 2


@pytest.mark.parametrize('name,args,code', [
    ('goal_procedure', {'operation': 'save', 'procedure': body(), 'reason': '初版'}, 'procedure_request_key_required'),
    ('goal_procedure', {'operation': 'save', 'reason': '初版', 'request_key': 'x'}, 'procedure_body_required'),
    ('goal_procedure', {'operation': 'share'}, 'procedure_reason_required'),
    ('goal_procedure', {'operation': 'template'}, 'procedure_template_id_required'),
    ('goal_work_ledger', {'operation': 'append', 'data': {}, 'request_key': 'x'}, 'work_summary_required'),
    ('goal_work_ledger', {'operation': 'checkpoint', 'summary': '进度', 'request_key': 'x'}, 'work_data_required'),
    ('goal_work_ledger', {'operation': 'append', 'summary': '进度', 'data': {}}, 'work_request_key_required'),
    ('goal_work_ledger', {'operation': 'read'}, 'work_entry_id_required'),
])
def test_operation_requirements_reject_before_mutation(env, name, args, code):
    store, goal, tools = env
    with bind_speech_phase(goal['goal_id'], goal['phase_id'], store.db_path):
        with pytest.raises(ValidationError, match=code):
            tools[name].invoke(args)
    assert WorkLedger(store).index(goal['goal_id'], goal['phase_id'])['entries'] == []
    assert ProcedureStore(store).current(goal['goal_id'], goal['phase_id']) is None


def test_direct_stores_explain_the_same_errors_without_a_tool_schema(env):
    store, goal, _ = env
    procedures, ledger = ProcedureStore(store), WorkLedger(store)
    with pytest.raises(ValueError, match='procedure_reason_required'):
        procedures.publish(goal['goal_id'], goal['phase_id'], body(), expected_revision=0, reason='', request_key='p')
    with pytest.raises(ValueError, match='procedure_request_key_invalid'):
        procedures.publish(goal['goal_id'], goal['phase_id'], body(), expected_revision=0, reason='初版', request_key='')
    with pytest.raises(ValueError, match='invalid_procedure_revision'):
        procedures.publish(goal['goal_id'], goal['phase_id'], body(), expected_revision=True, reason='初版', request_key='p')
    with pytest.raises(ValueError, match='work_summary_too_long'):
        ledger.append(goal['goal_id'], goal['phase_id'], summary='摘'*581, data={}, request_key='note')
    assert procedures.current(goal['goal_id'], goal['phase_id']) is None
    assert ledger.index(goal['goal_id'], goal['phase_id'])['entries'] == []
