import asyncio
import time
from types import SimpleNamespace

import pytest

from tlb_agent.core.companion_procedures import ProcedureStore, DEFAULT_PROCEDURE
from tlb_agent.core.companion_goal_runtime import GoalCycleDecision
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution, validate_execution
from tlb_agent.core.companion_work_ledger import WorkLedger
from tlb_agent.core.models import ChatRequest


@pytest.fixture
def env(tmp_path):
    messages = CompanionMessageStore(tmp_path / 'runs.db')
    ctrl = CompanionAutonomyController(CompanionDesireStore(messages.db_path), messages)
    runtime = ctrl.goal_runtime; store = runtime.store
    goal = store.save_user(start_enabled=True, statement='持续研究公开文献', success_signal='报告有来源且覆盖本轮新增内容')
    methods = ProcedureStore(store)
    method = {**DEFAULT_PROCEDURE.model_dump(), 'title': '文献观察流程', 'approach': '检查新文献，A核对，B验收后汇报',
              'mode': 'periodic', 'interval_seconds': 60, 'template_id': None}
    value = methods.publish(goal['goal_id'], goal['phase_id'], method, expected_revision=0, reason='研究方法', request_key='first')
    return ctrl, runtime, goal, methods, value


def req(goal, rid):
    r = ChatRequest(messages=[], session_id=conversation_id(goal['goal_id']), run_id=rid, turn_id=rid)
    r._run_llm_config = {}
    return r


def payload(rid='verify', **extra):
    return {'goal': {'stage': 'execute'}, 'evidence': [], 'current_tools': [
        {'evidence_id': f'goal-run:{rid}:tool:1', 'name': 'read_file', 'ok': True, 'output': '真实核验'}], **extra}


def complete(runtime, goal, node=None, rid='verify'):
    data = payload(rid)
    return asyncio.run(runtime.apply(req(goal, rid), goal, node, [], data, GoalCycleDecision(
        action='complete', reason='已核验本轮成果', public_update='本轮完成', evidence_refs=[data['current_tools'][0]['evidence_id']])))


def test_periodic_completion_preserves_goal_and_records_rounds_then_wakes_after_restart(env, monkeypatch):
    ctrl, runtime, goal, _, value = env
    node = runtime.store.add_plan(goal['goal_id'], 1, [{'key': 'read', 'title': '核对新文献',
        'success_signal': '形成有来源的摘要'}], [], '按流程拆分', set())[0]
    complete(runtime, goal, node)
    goal = runtime.store.goal(goal['goal_id'])
    complete(runtime, goal, rid='root')
    current = runtime.store.goal(goal['goal_id'])
    assert current['status'] == 'active' and current['stage'] == 'scheduled_wait'
    assert current['work_round'] == 1 and current['next_wake_at'] > time.time()
    assert runtime.store.nodes(goal['goal_id']) == []
    assert runtime.store.nodes(goal['goal_id'], include_history=True)[0]['status'] == 'completed'
    # Repeating the same task in the next monitoring round is not deduped away.
    new = runtime.store.add_plan(goal['goal_id'], 1, [{'key': 'read', 'title': '核对新文献',
        'success_signal': '形成有来源的摘要'}], [], '下一周期', set())[0]
    assert new['node_id'] != node['node_id'] and new['work_round'] == 1
    # Reset to the scheduled state, simulating a due clock without sleeping.
    with runtime.store.connect() as conn:
        conn.execute("UPDATE companion_goals SET stage='scheduled_wait',next_wake_at=? WHERE goal_id=?", (time.time()-1, goal['goal_id']))
    restarted = CompanionAutonomyController(CompanionDesireStore(runtime.store.db_path), ctrl.messages)
    seen = []
    async def cycle(g, n, observations): seen.append((g['goal_id'], g['work_round']))
    monkeypatch.setattr(restarted.goal_runtime, 'submit_cycle', cycle)
    asyncio.run(restarted.goal_runtime.tick())
    assert seen == [(goal['goal_id'], 1)]
    notes = WorkLedger(runtime.store).context(goal['goal_id'], goal['phase_id'])['recent']
    assert any('complete' in n['summary'] for n in notes)
    with runtime.store.connect() as conn:
        evaluation = conn.execute("SELECT * FROM companion_goal_evaluations WHERE kind='cycle_completed'").fetchone()
        assert evaluation['procedure_id'] == value['procedure_id']


def test_wait_in_continuous_goal_registers_actual_wake_for_node(env):
    _, runtime, goal, _, _ = env
    node = runtime.store.add_plan(goal['goal_id'], 1, [{'key': 'check', 'title': '检查新增材料', 'success_signal': '可追溯'}], [], '观察', set())[0]
    asyncio.run(runtime.apply(req(goal, 'wait'), goal, node, [], payload('wait'),
        GoalCycleDecision(action='wait', reason='暂无新材料', public_update='下一周期继续检查')))
    assert runtime.store.goal(goal['goal_id'])['next_wake_at'] > time.time()
    assert runtime.store.nodes(goal['goal_id'])[0]['next_wake_at'] > time.time()


def test_once_goal_still_finishes_and_cannot_validate_with_administration_tools(env):
    _, runtime, goal, methods, _ = env
    method = {**methods.current(goal['goal_id'], goal['phase_id'])['procedure'], 'mode': 'once'}
    methods.publish(goal['goal_id'], goal['phase_id'], method, expected_revision=1, reason='用户改为单次交付', request_key='once')
    fake = payload('fake'); fake['current_tools'][0]['name'] = 'goal_work_ledger'
    with pytest.raises(ValueError, match='completion_requires_successful_tool_evidence'):
        asyncio.run(runtime.apply(req(goal, 'fake'), goal, None, [], fake, GoalCycleDecision(
            action='complete', reason='只写了记录', public_update='完成', evidence_refs=['goal-run:fake:tool:1'])))
    complete(runtime, goal)
    assert runtime.store.goal(goal['goal_id'])['status'] == 'completed'
    assert WorkLedger(runtime.store).index(goal['goal_id'], goal['phase_id'])['entries'][-1]['origin'] == 'runtime'


def test_only_verified_current_method_can_be_shared_as_reusable_template(env):
    _, runtime, goal, methods, _ = env
    with pytest.raises(ValueError, match='requires_verified_result'):
        methods.share(goal['goal_id'], goal['phase_id'], 1, '公开材料研究')
    node = runtime.store.add_plan(goal['goal_id'], 1, [{'key': 'one', 'title': '核验部分材料', 'success_signal': '有来源'}], [], '分步', set())[0]
    complete(runtime, goal, node, rid='node-only')
    with pytest.raises(ValueError, match='requires_verified_result'):
        methods.share(goal['goal_id'], goal['phase_id'], 1, '只完成一个节点尚不足以沉淀整个流程')
    complete(runtime, goal)
    template = methods.share(goal['goal_id'], goal['phase_id'], 1, '适用于公开文献的周期研究，不适用于代码修改')
    assert template['template_id'] in [p['template_id'] for p in methods.templates()]
    assert template['evidence_refs'] == ['goal-run:verify:tool:1']
    methods.publish(goal['goal_id'], goal['phase_id'], {**template['procedure'], 'approach': '先做交叉验证'},
                    expected_revision=1, reason='改方法', request_key='v2')
    with pytest.raises(ValueError, match='requires_verified_result'):
        methods.share(goal['goal_id'], goal['phase_id'], 2, '尚未验证的新方法')


def test_b_can_choose_to_preserve_reusable_method_after_final_verification(env):
    _, runtime, goal, methods, _ = env
    asyncio.run(runtime.apply(req(goal, 'verified'), goal, None, [], payload('verified'), GoalCycleDecision(
        action='complete', reason='本轮已核验', public_update='报告已交付', evidence_refs=['goal-run:verified:tool:1'],
        reuse_description='适合按周期交叉核对公开文献并汇总的方法')))
    shared = [t for t in methods.templates() if t['template_id'].startswith('procedure:')]
    assert len(shared) == 1
    assert methods.template(shared[0]['template_id'])['evidence_refs'] == ['goal-run:verified:tool:1']


def test_user_goal_issue_categories_can_describe_its_own_domain(env):
    _, runtime, goal, _, _ = env
    issue = {'title': '资料之间结论冲突', 'category': '研究证据冲突', 'rationale': '两个来源存在不同结论',
             'verification': '回到原文交叉核对', 'evidence_ids': ['domain:evidence']}
    runtime.store.record_issues(goal['goal_id'], [issue], {'domain:evidence'}, phase_id=goal['phase_id'])
    assert any(i['category'] == '研究证据冲突' for i in runtime.store.snapshot()['issues'])


def test_project_free_research_delegation_uses_a_lane_without_requesting_project_grant(env, monkeypatch):
    from tlb_agent.core import host_client, companion_a, companion_messages
    from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
    from tlb_agent.core.chat_admission import chat_admission
    ctrl, runtime, goal, _, value = env
    node = runtime.store.add_plan(goal['goal_id'], 1, [{'key': 'read', 'title': '阅读公开文献并分析',
        'success_signal': '给出文献来源及结论'}], [], '研究计划', set())[0]
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', lambda *_: pytest.fail('研究不需要项目授权'))
    monkeypatch.setattr(host_client, 'get_companion_task_scope', lambda *_: pytest.fail('无项目任务不读取项目grant'))
    monkeypatch.setattr(companion_a, 'get_companion_a_processor', lambda: SimpleNamespace(kick=lambda *_: None))
    monkeypatch.setattr(companion_messages, 'get_companion_message_store', lambda: ctrl.messages)
    monkeypatch.setattr(host_client, 'get_companion_project_scope', lambda _: {'binding': None})
    async def config(r):
        r._run_llm_config = {'provider': 'test', 'model': 'test', 'baseUrl': ''}
        return r._run_llm_config
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.prepare_run_llm', config)
    async def execute():
        chat_admission.reset()
        request = req(goal, 'delegate')
        active = runtime.store.begin(goal['goal_id'], goal['version'], node['node_id'], request.run_id)
        await runtime.apply(request, active, node, [], payload('delegate'), GoalCycleDecision(
            action='delegate_a', reason='交给A查证', public_update='A研究中', message_a='核对公开文献'))
        task = ctrl.messages.recent_tasks(conversation_id(goal['goal_id']))[0]
        link = runtime.store.task_link(task['task_id'])
        assert task['project_id'] is None and link['procedure_id'] == value['procedure_id']
        supervisor = ChatRunSupervisor(runtime.store.db_path)
        async def run_a(r):
            assert r.project_id is None and getattr(r, '_project_scope_session_id', None) is None
            yield {'type': 'done'}
        result = await supervisor.start_companion_lane(req(goal, 'a-research'), role='a', task_id=task['task_id'],
            expected_scope=(None, None), runner=run_a)
        assert (await supervisor.wait_for_run(result.run.run_id)).status == 'completed'
        chat_admission.reset()
    asyncio.run(execute())


def test_method_revision_stops_old_queued_task_and_frozen_a_request_retains_original_method(env, monkeypatch):
    from tlb_agent.core.companion_a import CompanionAProcessor
    ctrl, runtime, goal, methods, value = env
    node = runtime.store.add_plan(goal['goal_id'], 1, [{'key': 'read', 'title': '核对资料', 'success_signal': '有依据'}], [], '计划', set())[0]
    cid = conversation_id(goal['goal_id'])
    ctrl.messages.create_task(task_id='a-old', conversation_id=cid, objective=node['title'], success_signal=node['success_signal'],
        project_id=None, binding_version=None, origin='desire', desire_id=goal['goal_id'], goal_source='user')
    runtime.store.begin(goal['goal_id'], 1, node['node_id'])
    runtime.store.link_task(goal, node['node_id'], 'a-old')
    trigger = ctrl.messages.append_agent(conversation_id=cid, task_id='a-old', channel='a_b', sender='agent_b',
                                       kind='task', content='先阅读资料', idempotency_key='a-old')
    methods.publish(goal['goal_id'], goal['phase_id'], {**value['procedure'], 'title': '先限定范围再调查'},
        expected_revision=1, reason='用户调整方法', request_key='v2')
    old_scope = GoalExecution(runtime.store.db_path, goal['goal_id'], goal['phase_id'], 'old-run', procedure_id=value['procedure_id'])
    with bind_execution(old_scope), pytest.raises(ValueError, match='goal_procedure_changed'):
        validate_execution()
    task = ctrl.messages.task_for_conversation(cid, 'a-old')
    request = CompanionAProcessor(ctrl.messages)._build_request(trigger, task, [])
    assert any('文献观察流程' in p for p in request.plugin_prompts)
    assert not any('先限定范围再调查' in p for p in request.plugin_prompts)
    assert ctrl.messages.claim_a_task('a-old') is None
    assert ctrl.messages.task_for_conversation(cid, 'a-old')['status'] == 'blocked'
    runtime.reconcile()
    assert runtime.store.nodes(goal['goal_id'])[0]['status'] == 'evaluating'


@pytest.mark.parametrize('stream_error', [False, True])
def test_method_change_during_b_turn_reconciles_instead_of_dispatching_stale_plan(env, monkeypatch, stream_error):
    from tlb_agent.core import companion_goal_runtime, companion_autonomy
    _, runtime, goal, methods, value = env
    async def observe(r):
        methods.publish(goal['goal_id'], goal['phase_id'], {**value['procedure'], 'approach': '改为先做来源交叉核对'},
            expected_revision=1, reason='工具结果提示需要改方法', request_key='changed-in-turn')
        if stream_error:
            yield {'type': 'error', 'message': 'goal_procedure_changed'}
            return
        yield {'type': 'done'}
    async def forbidden(*args): pytest.fail('旧方法改变后不应提交旧决策')
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    monkeypatch.setattr(companion_autonomy, '_structured', forbidden)
    async def run():
        return [event async for event in runtime.run_cycle(req(goal, 'change'), goal, None, [], payload('change', working_procedure=value))]
    assert any(e['type'] == 'goal_execution_stopped' for e in asyncio.run(run()))
    assert runtime.store.goal(goal['goal_id'])['stage'] == 'reconcile'
    assert runtime.store.goal(goal['goal_id'])['failures'] == 0
