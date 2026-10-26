import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_goal_conversations import conversation_id, bind_speech_phase
from tlb_agent.core.companion_work_ledger import WorkLedger
from tlb_agent.tools.goal_work import build_goal_work_tools


@pytest.fixture
def env(tmp_path):
    store = CompanionGoalStore(tmp_path / 'runs.db')
    goals = [store.save_user(start_enabled=True, statement=f'目标{i}', success_signal='有实际成果') for i in range(2)]
    return store, WorkLedger(store), goals


def record(ledger, goal, key, revision=None, **kwargs):
    return ledger.append(goal['goal_id'], goal['phase_id'], summary=f'处理进度{key}',
        data={'任意业务字段': {'文献': 'source1', '已覆盖': [1, 4]}, '下一步': '继续核对'},
        request_key=key, checkpoint_revision=revision, **kwargs)


def test_atomic_checkpoint_idempotency_restart_and_scope(env):
    store, ledger, goals = env
    first = record(ledger, goals[0], 'first', 0, run_id='real-run')
    assert record(ledger, goals[0], 'first', 0)['entry_id'] == first['entry_id']
    assert ledger.context(goals[0]['goal_id'], goals[0]['phase_id'])['checkpoint_revision'] == 1
    with pytest.raises(ValueError, match='work_checkpoint_conflict'):
        record(ledger, goals[0], 'stale', 0)
    assert len(ledger.index(goals[0]['goal_id'], goals[0]['phase_id'])['entries']) == 1
    restarted = WorkLedger(CompanionGoalStore(store.db_path))
    assert restarted.read(goals[0]['goal_id'], goals[0]['phase_id'], first['entry_id'])['run_id'] == 'real-run'
    with pytest.raises(ValueError, match='work_entry_not_found'):
        ledger.read(goals[1]['goal_id'], goals[1]['phase_id'], first['entry_id'])
    with pytest.raises(ValueError, match='work_idempotency_conflict'):
        record(ledger, goals[0], 'first', 1)


def test_concurrent_checkpoint_has_one_winner_and_no_orphan_record(env):
    _, ledger, goals = env
    def save(key):
        try:
            return record(ledger, goals[0], key, 0)['entry_id']
        except ValueError as exc:
            return str(exc)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ['a', 'b']))
    assert sum(r.startswith('work_checkpoint_conflict:') for r in results) == 1
    assert len(ledger.index(goals[0]['goal_id'], goals[0]['phase_id'])['entries']) == 1


def test_index_is_paged_detail_is_on_demand_and_context_is_bounded(env):
    _, ledger, goals = env
    for i in range(15): record(ledger, goals[0], str(i))
    gid, phase = goals[0]['goal_id'], goals[0]['phase_id']
    page = ledger.index(gid, phase, limit=5)
    assert page['has_more'] and len(page['entries']) == 5
    assert 'data' not in page['entries'][0]
    assert len(ledger.index(gid, phase, after=page['next_after'], limit=10)['entries']) == 10
    assert len(ledger.context(gid, phase)['recent']) == 8
    assert ledger.index(gid, phase, query='处理进度14')['entries'][0]['summary'] == '处理进度14'


def test_stale_phase_cannot_write_and_current_phase_does_not_inherit_old_notes(env):
    store, ledger, goals = env
    record(ledger, goals[0], 'old', 0)
    new = store.save_user(statement='新方向', success_signal='新标准', goal_id=goals[0]['goal_id'], version=1)
    with pytest.raises(ValueError, match='goal_phase_inactive'):
        record(ledger, goals[0], 'late')
    assert ledger.context(new['goal_id'], new['phase_id'])['recent'] == []


def test_tool_uses_trusted_scope_and_is_available_during_manual_chat_while_paused(env):
    store, _, goals = env
    goal = store.control(goals[0]['goal_id'], 1, 'pause')
    cid = conversation_id(goal['goal_id'])
    assert build_goal_work_tools('ordinary-chat') == []
    tool = build_goal_work_tools(cid)[0]
    with pytest.raises(ValueError, match='b_goal_context_required'):
        tool.invoke({'operation': 'list'})
    with bind_speech_phase(goal['goal_id'], goal['phase_id'], store.db_path):
        result = json.loads(tool.invoke({'operation': 'checkpoint', 'summary': '用户补充', 'data': {'需求': '说明'}, 'request_key': 'manual'}))
        assert result['goal_id'] == goal['goal_id']
        with pytest.raises(ValueError, match='goal_scope_mismatch'):
            build_goal_work_tools(conversation_id(goals[1]['goal_id']))[0].invoke({'operation': 'list'})


def test_invalid_record_does_not_create_checkpoint(env):
    _, ledger, goals = env
    for bad in [{'x': float('nan')}, {'x': 'a' * 25000}]:
        with pytest.raises(ValueError):
            ledger.append(goals[0]['goal_id'], goals[0]['phase_id'], summary='无效', data=bad,
                          request_key='invalid', checkpoint_revision=0)
    assert ledger.context(goals[0]['goal_id'], goals[0]['phase_id'])['checkpoint_revision'] == 0
