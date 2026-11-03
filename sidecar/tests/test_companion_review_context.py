import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from tlb_agent.core import companion_autonomy, companion_goal_runtime, host_client
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunRecord, ChatRunSupervisor
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goal_policy import GoalPolicyStore
from tlb_agent.core.companion_goal_runtime import GoalCycleDecision, ProcedurePlanReview
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_procedures import DEFAULT_PROCEDURE, GoalProcedure
from tlb_agent.core.companion_review import DispatchReview, TaskReview
from tlb_agent.core.companion_review_context import NextTaskReview, ReviewFact, ReviewRead
from tlb_agent.core.companion_work_ledger import WorkLedger
from tlb_agent.core.models import ChatRequest
from tlb_agent.tools.goal_work import build_goal_work_tools


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / 'runs.db'
    controller = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))
    runtime = controller.goal_runtime
    goal = runtime.store.save_user(start_enabled=True, statement='核验终端功能', success_signal='有实际回归证据')
    runtime.procedures.publish(goal['goal_id'], goal['phase_id'], {**DEFAULT_PROCEDURE.model_dump(), 'mode': 'once'},
        expected_revision=0, reason='已有方法', request_key='fixture')
    node = runtime.store.add_plan(goal['goal_id'], goal['version'], [{'key':'verify', 'title':'核验已有功能',
        'success_signal':'确认实际文件与测试', 'executor':'b', 'executor_reason':'B独立验收'}], [], '已有计划', set())[0]
    supervisor = ChatRunSupervisor(path)
    monkeypatch.setattr(companion_goal_runtime, 'get_chat_supervisor', lambda: supervisor)
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.get_chat_supervisor', lambda: supervisor)
    monkeypatch.setattr(host_client, 'ensure_companion_goal_conversation', lambda gid, _: {'id':conversation_id(gid)})
    monkeypatch.setattr(host_client, 'get_companion_project_scope', lambda _: {'binding':None})
    async def config(req):
        req._run_llm_config = {'provider':'test','model':'test','baseUrl':''}
        return req._run_llm_config
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.prepare_run_llm', config)
    monkeypatch.setattr(host_client, 'check_companion_goal_action', lambda _: {'kind':'allow'})
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', lambda *_: None)
    monkeypatch.setattr('tlb_agent.core.companion_a.get_companion_a_processor', lambda: SimpleNamespace(kick=lambda _: None))
    chat_admission.reset()
    yield SimpleNamespace(controller=controller, runtime=runtime, goal=goal, node=node, supervisor=supervisor,
                          messages=controller.messages, cid=conversation_id(goal['goal_id']))
    chat_admission.reset()


def user(env, content):
    message = env.messages.append_user(conversation_id=env.cid,content=content,idempotency_key=content,
        project_id=None,binding_version=None)
    env.messages.finish_agent_turn(message, recipient='agent_b')
    return message


def run(env):
    goal = env.runtime.store.goal(env.goal['goal_id'])
    node = env.runtime.store.nodes(goal['goal_id'])[0]
    asyncio.run(env.runtime.cycle(goal,node,[]))
    return env.supervisor.companion_runs(env.cid,'b')[0]


def execute(**kwargs):
    return NextTaskReview(action='execute',task='只核对有变化的文件和回归结果',success_signal='实际结果可追溯',
                          reason='继续当前验收',**kwargs)


def old_receipt(env):
    rid='old-proof'
    env.supervisor._store.create_run(ChatRunRecord(rid,env.cid,'old','completed',time.time()-10,
        lane_kind='companion_b',lane_id=env.cid))
    env.supervisor._store.append_event(rid,{'type':'tool_end','name':'read_file','ok':True,
        'output':'RAW_TOOL_SENTINEL'+'x'*13000+'END_OF_ORIGINAL'})
    with env.runtime.store.connect() as conn:
        conn.execute('INSERT INTO companion_goal_runs VALUES (?,?,?,NULL)',(rid,env.goal['goal_id'],env.goal['phase_id']))
    return f'goal-run:{rid}:tool:1'


def test_real_scheduler_isolates_inspection_and_hands_off_only_facts_with_originals_readable(env,monkeypatch):
    requirement=user(env,'必须保留键盘取消，不得更换主目标')
    env.messages.append_agent(conversation_id=env.cid,task_id=None,channel='user_b',sender='agent_b',kind='goal_update',
        content='RAW_OLD_B_SENTINEL'+'z'*12000,idempotency_key='old-noise')
    WorkLedger(env.runtime.store).append(env.goal['goal_id'],env.goal['phase_id'],summary='旧调查',
        data={'log':'RAW_NOTE_SENTINEL'+'y'*9000},request_key='notes',checkpoint_revision=0)
    reference=old_receipt(env)
    seen=[]
    async def model(_sid,_cfg,schema,_guide,payload):
        if schema is NextTaskReview:
            seen.append(payload)
            assert payload['source']=='isolated_b_review'
            assert requirement['message_id'] in str(payload['management_context'])
            if len(seen)==1:
                return NextTaskReview(action='inspect',reason='按稳定引用回读旧结果，避免复跑',
                    read_requests=[ReviewRead(reference=reference,offset=12000)])
            assert 'END_OF_ORIGINAL' in payload['read_results'][0]['content']
            return execute(facts=[ReviewFact(statement='原先读取已完成，只需核对变化',evidence_refs=[reference])])
        assert schema is GoalCycleDecision
        return GoalCycleDecision(action='complete',reason='当前实际核验通过',public_update='验收通过',
            evidence_refs=[payload['current_tools'][0]['evidence_id']])
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    requests=[]
    async def business(req):
        text=req.messages[0].content
        payload=json.loads(text)
        requests.append(payload)
        assert payload['source']=='internal_review_handoff'
        assert payload['next_task']['task']=='只核对有变化的文件和回归结果'
        assert '必须保留键盘取消' in text
        assert reference in text
        for sentinel in ['RAW_TOOL_SENTINEL','RAW_OLD_B_SENTINEL','RAW_NOTE_SENTINEL','read_results']:
            assert sentinel not in text and sentinel not in str(req.plugin_prompts)
        assert 'goal_conversation' not in payload and 'work_ledger' not in payload
        assert len(text) < len(json.dumps(env.runtime.context_payload(env.goal,env.node,[]),ensure_ascii=False))
        yield {'type':'tool_end','name':'read_file','ok':True,'output':'当前实际证据'}
        yield {'type':'done'}
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    actual=run(env)
    assert actual.status=='completed' and len(requests)==1 and len(seen)==2
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']=='completed'
    audit=env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id'])
    review=next(r for r in audit if r['purpose']=='next_task')
    events=env.runtime.context_reviews.read(env.goal['goal_id'],env.goal['phase_id'],review['review_id'])['events']
    assert [e['kind'] for e in events].count('model_request')==2
    assert any(e['kind']=='read_result' and 'END_OF_ORIGINAL' in e['body_json'] for e in events)
    assert not any('END_OF_ORIGINAL' in json.dumps(e) for e in env.supervisor.events_after(actual.run_id))
    assert env.runtime.context_reviews.source(env.goal['goal_id'],env.goal['phase_id'],reference,12000)['content'].endswith('}')
    assert chat_admission.snapshot()==[]


@pytest.mark.parametrize('wake_condition',['新资料到达或登记时间到期',''])
def test_wait_does_not_start_business_tools_or_repoll_on_every_tick(env,monkeypatch,wake_condition):
    calls=[]
    async def model(_sid,_cfg,schema,*_):
        calls.append(schema)
        return NextTaskReview(action='wait',reason='等待资料到达',wake_condition=wake_condition,next_check_seconds=600)
    async def forbidden(*_):
        raise AssertionError('a genuine wait must not execute tools')
        yield
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',forbidden)
    actual=run(env)
    assert actual.status=='completed' and calls==[NextTaskReview]
    assert env.runtime.store.goal(env.goal['goal_id'])['next_wake_at']>time.time()+590
    for _ in range(3):asyncio.run(env.runtime.tick())
    assert calls==[NextTaskReview] and len(env.supervisor.companion_runs(env.cid,'b'))==1
    assert env.messages.recent_tasks(env.cid)==[]


def test_reviewer_persists_a_acceptance_before_scheduler_selects_next_node(env,monkeypatch):
    env.runtime.store.begin(env.goal['goal_id'],env.goal['version'],env.node['node_id'],'initial')
    env.messages.create_task(task_id='finished-a',conversation_id=env.cid,objective=env.node['title'],
        success_signal=env.node['success_signal'],project_id=None,binding_version=None,
        origin='desire',desire_id=env.goal['goal_id'],goal_source='user')
    env.runtime.store.link_task(env.goal,env.node['node_id'],'finished-a')
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_tasks SET status='completed' WHERE task_id='finished-a'")
    env.supervisor._store.create_run(ChatRunRecord('a-proof',env.cid,'a:result:r1','completed',time.time(),
        lane_kind='companion_a',lane_id='finished-a',task_id='finished-a'))
    env.supervisor._store.append_event('a-proof',{'type':'tool_end','name':'shell_exec','ok':True,'output':'真实测试通过'})
    env.runtime.store.add_plan(env.goal['goal_id'],env.goal['version'],[{'key':'next','title':'下一项工作',
        'success_signal':'下一项证据','depends_on':[env.node['node_id']]}],[],'后续节点',set())
    env.runtime.reconcile()
    async def model(_sid,_cfg,schema,_guide,payload):
        assert schema is NextTaskReview
        return NextTaskReview(action='complete',node_id=env.node['node_id'],reason='当前节点真实证据已满足验收',
            evidence_refs=['a-run:a-proof:tool:1'])
    async def forbidden(*_):
        raise AssertionError('acceptance must not implement or redispatch the completed task')
        yield
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',forbidden)
    actual=run(env)
    assert actual.status=='completed'
    nodes=env.runtime.store.nodes(env.goal['goal_id'])
    assert next(n for n in nodes if n['node_id']==env.node['node_id'])['status']=='completed'
    assert env.runtime.store.ready_node(env.goal['goal_id'])['title']=='下一项工作'
    assert len(env.messages.recent_tasks(env.cid))==1


def test_timer_reconciliation_does_not_invalidate_the_b_review_that_owns_the_goal(env,monkeypatch):
    env.runtime.store.begin(env.goal['goal_id'],env.goal['version'],env.node['node_id'],'initial')
    env.messages.create_task(task_id='finished-a',conversation_id=env.cid,objective=env.node['title'],
        success_signal=env.node['success_signal'],project_id=None,binding_version=None,
        origin='desire',desire_id=env.goal['goal_id'],goal_source='user')
    env.runtime.store.link_task(env.goal,env.node['node_id'],'finished-a')
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_tasks SET status='completed' WHERE task_id='finished-a'")
    env.supervisor._store.create_run(ChatRunRecord('a-proof',env.cid,'a:result:r1','completed',time.time(),
        lane_kind='companion_a',lane_id='finished-a',task_id='finished-a'))
    env.supervisor._store.append_event('a-proof',{'type':'tool_end','name':'shell_exec','ok':True,'output':'实际验收通过'})
    env.runtime.reconcile()
    calls=[]
    async def model(_sid,_cfg,schema,_guide,payload):
        calls.append(schema)
        before=env.runtime.context_reviews.snapshot(env.runtime.store.goal(env.goal['goal_id']))
        env.runtime.reconcile()  # The timer reconciles while the model awaits.
        after=env.runtime.context_reviews.snapshot(env.runtime.store.goal(env.goal['goal_id']))
        assert after==before, 'derived A reconciliation must not rewrite the live B owner snapshot'
        return NextTaskReview(action='complete',node_id=env.node['node_id'],reason='真实证据已核对',
            evidence_refs=['a-run:a-proof:tool:1'])
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    actual=run(env)
    assert actual.status=='completed', actual.error
    assert calls==[NextTaskReview]
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']=='completed'
    assert len(env.messages.recent_tasks(env.cid))==1


def test_reviewer_cannot_claim_acceptance_for_another_node(env,monkeypatch):
    async def model(*_):
        return NextTaskReview(action='complete',node_id='another-node',reason='错误绑定',evidence_refs=['user-goal:x:v1'])
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    actual=run(env)
    # 节点身份一律归一到 current_node，不可能替其他节点验收；编造证据仍被拦下。
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']!='completed'


@pytest.mark.parametrize('stale', [False, True])
def test_explicitly_reread_older_a_receipt_can_support_acceptance_only_at_valid_revision(env,monkeypatch,stale):
    nodes=env.runtime.store.add_plan(env.goal['goal_id'],env.goal['version'],[{'key':'old', 'title':'旧执行步骤',
        'success_signal':'真实核验输出'}],[],'历史执行',set())
    other=next(n for n in nodes if n['node_id']!=env.node['node_id'])
    env.runtime.store.begin(env.goal['goal_id'],env.goal['version'],other['node_id'],'older-turn')
    env.messages.create_task(task_id='older-a',conversation_id=env.cid,objective='旧执行步骤',success_signal='真实核验输出',
        project_id=None,binding_version=None,origin='desire',desire_id=env.goal['goal_id'],goal_source='user')
    env.runtime.store.link_task(env.goal,other['node_id'],'older-a')
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_tasks SET status='completed' WHERE task_id='older-a'")
    env.supervisor._store.create_run(ChatRunRecord('older-proof',env.cid,'a:result:r1','completed',time.time(),
        lane_kind='companion_a',lane_id='older-a',task_id='older-a'))
    env.supervisor._store.append_event('older-proof',{'type':'tool_end','name':'shell_exec','ok':True,'output':'真实测试输出'})
    if stale:
        with env.runtime.store.connect() as conn:
            conn.execute("UPDATE companion_tasks SET revision=2 WHERE task_id='older-a'")
    calls=[]
    async def model(_sid,_cfg,schema,_guide,payload):
        calls.append(1)
        if len(calls)==1:
            assert 'a-run:older-proof:tool:1' not in str(payload['evidence_catalog'])
            return NextTaskReview(action='inspect',reason='按稳定引用读取早期原文',
                read_requests=[ReviewRead(reference='a-run:older-proof:tool:1')])
        return NextTaskReview(action='complete',reason='原文覆盖当前标准，核验其有效版本',
            evidence_refs=['a-run:older-proof:tool:1'])
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    actual=run(env)
    # 证据过期不再让整轮失败：只是不能据此标完成。
    assert actual.status=='completed', actual.error
    current=next(n for n in env.runtime.store.nodes(env.goal['goal_id']) if n['node_id']==env.node['node_id'])
    assert (current['status']=='completed') is not stale


@pytest.mark.parametrize('change',['pause','phase','policy','procedure','user_message','node'])
@pytest.mark.parametrize('action', ['execute', 'delegate_a'])
def test_change_during_review_invalidates_handoff_before_execution(env,monkeypatch,change,action):
    if action == 'delegate_a':
        with env.runtime.store.connect() as conn:
            conn.execute("UPDATE companion_goal_nodes SET executor='a',project_id='p1' WHERE node_id=?", (env.node['node_id'],))
    async def model(*_):
        if change=='pause':
            env.runtime.store.control(env.goal['goal_id'],env.goal['version'],'pause')
        elif change=='phase':
            env.runtime.store.save_user(goal_id=env.goal['goal_id'],version=env.goal['version'],statement='新的方向',success_signal='新标准')
        elif change=='policy':
            policies=GoalPolicyStore(env.runtime.store.db_path);policy=policies.get(env.goal['goal_id']);version=policy.pop('version')
            policies.save(env.goal['goal_id'],version,{**policy,'file_write':'deny'})
        elif change=='procedure':
            env.runtime.procedures.publish(env.goal['goal_id'],env.goal['phase_id'],
                {**DEFAULT_PROCEDURE.model_dump(),'mode':'once','approach':'先调查新条件'},
                expected_revision=1,reason='新流程',request_key='changed')
        elif change=='user_message':user(env,'先不要改文件，改为调查')
        else:env.runtime.store.finish_node(env.node['node_id'],'completed','已有结果已验收',[])
        return execute() if action == 'execute' else NextTaskReview(action='delegate_a', node_id=env.node['node_id'],
            task='按当前标准核验', success_signal=env.node['success_signal'], reason='已核对可派发')
    async def forbidden(*_):
        raise AssertionError('a stale handoff must not execute')
        yield
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',forbidden)
    actual=run(env)
    assert any(e['type']=='goal_execution_stopped' for e in env.supervisor.events_after(actual.run_id))
    assert env.messages.recent_tasks(env.cid)==[]
    rows=env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id'])
    assert rows[0]['status']=='failed'
    if change=='pause':assert env.runtime.store.goal(env.goal['goal_id'])['status']=='paused'
    if change=='node':assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']=='completed'


def test_read_sources_and_audits_cannot_cross_goals_or_semantic_phases(env):
    other=env.runtime.store.save_user(start_enabled=True,statement='其他目标',success_signal='其他验收')
    message=env.messages.append_user(conversation_id=conversation_id(other['goal_id']),content='其他目标私有消息',
        idempotency_key='other',project_id=None,binding_version=None)
    with pytest.raises(ValueError,match='not_found'):
        env.runtime.context_reviews.source(env.goal['goal_id'],env.goal['phase_id'],'message:'+message['message_id'])
    own=user(env,'旧阶段资料')
    oldphase=env.goal['phase_id']
    current=env.runtime.store.save_user(goal_id=env.goal['goal_id'],version=env.goal['version'],statement='新阶段',success_signal='新验收')
    with pytest.raises(ValueError,match='not_found'):
        env.runtime.context_reviews.source(current['goal_id'],current['phase_id'],'message:'+own['message_id'])
    with pytest.raises(ValueError,match='phase_inactive'):
        env.runtime.context_reviews.source(current['goal_id'],oldphase,'message:'+own['message_id'])
    with pytest.raises(ValueError,match='not_found'):
        env.runtime.context_reviews.read(current['goal_id'],current['phase_id'],'made-up-review')


def test_forged_fact_reference_cannot_be_promoted_into_a_handoff(env,monkeypatch):
    async def model(*_):return execute(facts=[ReviewFact(statement='声称已验收',evidence_refs=['a-run:other:tool:1'])])
    async def forbidden(*_):
        raise AssertionError('forged evidence must never reach execution')
        yield
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',forbidden)
    actual=run(env)
    assert actual.status=='completed'
    review=env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id'])[0]
    audit=env.runtime.context_reviews.read(env.goal['goal_id'],env.goal['phase_id'],review['review_id'])
    assert audit['status']=='completed' and json.loads(audit['result_json'])['action']=='wait'
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']!='completed'


@pytest.mark.parametrize('bad',['a-run:missing:tool:4064','a-run:broken','a-run:missing:tool:abc'])
def test_invalid_inspection_reference_is_reported_and_can_be_corrected(env,monkeypatch,bad):
    reference=old_receipt(env)
    calls=[]
    async def model(_sid,_cfg,schema,_guide,payload):
        calls.append(json.loads(json.dumps(payload)))
        if len(calls)==1:
            return NextTaskReview(action='inspect',reason='回读来源',read_requests=[ReviewRead(reference=bad)])
        if len(calls)==2:
            assert payload['read_results'][0]['error'] in {'review_source_not_found','review_source_invalid'}
            return NextTaskReview(action='inspect',reason='改用目录中的正确引用',read_requests=[ReviewRead(reference=reference)])
        assert any('RAW_TOOL_SENTINEL' in r['content'] for r in payload['read_results'])
        return NextTaskReview(action='wait',reason='已取得旧证据，等待现场资料',wake_condition='现场资料')
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    assert run(env).status=='completed' and len(calls)==3


def test_failed_source_lookup_cannot_be_reused_as_a_final_fact(env,monkeypatch):
    calls=[]
    async def model(*_):
        calls.append(1)
        if len(calls)==1:
            return NextTaskReview(action='inspect',reason='读不存在的来源',
                read_requests=[ReviewRead(reference='a-run:missing:tool:1')])
        return execute(facts=[ReviewFact(statement='伪造事实',evidence_refs=['a-run:missing:tool:1'])])
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    assert run(env).status=='completed'
    review=env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id'])[0]
    audit=env.runtime.context_reviews.read(env.goal['goal_id'],env.goal['phase_id'],review['review_id'])
    result=json.loads(audit['result_json'])
    assert result['action']=='wait' and result['facts']==[] and result['evidence_refs']==[]
    assert env.runtime.store.goal(env.goal['goal_id'])['failures']==0


def test_final_reference_typo_can_be_corrected_before_any_business_action(env,monkeypatch):
    calls=[]
    references={}
    async def model(_sid,_cfg,schema,_guide,payload):
        if schema is GoalCycleDecision:
            return GoalCycleDecision(action='complete',reason='现场核查通过',public_update='已确认实际结果',
                evidence_refs=[payload['current_tools'][0]['evidence_id']])
        assert schema is NextTaskReview
        calls.append(payload)
        if len(calls)==1:
            reference=payload['resume_brief']['background_previous_reviews']['reference']
            # The real failure changed part of the review UUID after reading it.
            prefix,_,source_id=reference.split(':')
            bad=f'{prefix}:wrong-review-id:{source_id}'
            references.update(good=reference,bad=bad)
            return NextTaskReview(action='replan',reason='依据旧记录调整',
                steps=[{'key':'next','title':'后续工作','success_signal':'实际证据'}],
                facts=[ReviewFact(statement='旧复审仅供参考',evidence_refs=[bad])])
        good,bad=references['good'],references['bad']
        assert payload['reference_errors']==[{'reference':bad,'error':'review_source_not_found'}]
        assert '尚未提交' in payload['inspection_progress']['feedback']
        return execute(facts=[ReviewFact(statement='旧复审仅供参考',evidence_refs=[good])])
    # Pack an older-review index so the model receives a real review-scoped reference.
    original=env.runtime.context_payload
    def payload(*args):
        value=original(*args)
        value['resume_brief']['previous_reviews']=[{'summary':'旧调查已保存'}]
        return value
    monkeypatch.setattr(env.runtime,'context_payload',payload)
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    business=[]
    async def verify(req):
        assert len(calls)==2  # Only the corrected handoff reaches execution.
        handoff=json.loads(req.messages[0].content)['next_task']
        assert handoff['evidence_refs']==[references['good']]
        assert references['bad'] not in req.messages[0].content
        business.append(req.run_id)
        yield {'type':'tool_end','name':'read_file','ok':True,'output':'当前实际结果'}
        yield {'type':'done'}
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',verify)
    assert run(env).status=='completed'
    assert len(calls)==2
    assert len(business)==1
    assert len(env.runtime.store.nodes(env.goal['goal_id']))==1
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']=='completed'
    assert env.runtime.store.goal(env.goal['goal_id'])['failures']==0


def test_cancelled_review_keeps_audit_and_does_not_execute(env,monkeypatch):
    async def model(*_):raise asyncio.CancelledError()
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    actual=run(env)
    assert actual.status=='cancelled'
    assert env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id'])[0]['status']=='interrupted'
    assert env.messages.recent_tasks(env.cid)==[]


def test_repeated_reads_checkpoint_and_wait_without_failing_or_running_shell(env,monkeypatch):
    calls=[]
    async def model(*_):
        calls.append(1)
        return NextTaskReview(action='inspect',reason='还想继续读取',read_requests=[ReviewRead(reference='user-goal:'+env.goal['goal_id']+':v1')])
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    async def forbidden(*_):
        raise AssertionError('repeated inspection must not start business tools')
        yield
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',forbidden)
    actual=run(env)
    assert actual.status=='completed' and len(calls)==4
    node=env.runtime.store.nodes(env.goal['goal_id'])[0]
    assert node['attempts']==0 and node['status']=='waiting'
    assert env.runtime.store.goal(env.goal['goal_id'])['next_wake_at']>time.time()+290
    review=env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id'])[0]
    audit=env.runtime.context_reviews.read(env.goal['goal_id'],env.goal['phase_id'],review['review_id'])
    assert any(e['kind']=='inspection_checkpoint' for e in audit['events'])
    assert json.loads(audit['result_json'])['action']=='wait'
    with pytest.raises(ValueError,match='not_found'):
        env.runtime.context_reviews.source(env.goal['goal_id'],env.goal['phase_id'],'shell:rm -rf /')


@pytest.mark.parametrize('purpose', ['next_task','task_status'])
def test_unseen_read_page_is_delivered_before_repetition_can_defer(env,monkeypatch,purpose):
    from tlb_agent.core.companion_review_payload import ReviewPayload, ReviewInspection
    original_pack = ReviewPayload.pack
    pack_calls = []
    def temporarily_omitted(self,payload,guide,schema):
        packed = original_pack(self,payload,guide,schema)
        pack_calls.append(1)
        # Reproduce a legacy/broken packer: cached source, absent model input.
        if len(pack_calls) in {2,3}:
            packed['read_results'] = []
        return packed
    monkeypatch.setattr(ReviewPayload,'pack',temporarily_omitted)
    reference='user-goal:'+env.goal['goal_id']+':v1'
    calls=[]
    async def model(_sid,_cfg,_schema,_guide,payload):
        calls.append(payload)
        if not payload.get('read_results'):
            reads=[ReviewRead(reference=reference)]
            return NextTaskReview(action='inspect',reason='原文未送达，需要查看',read_requests=reads) \
                if purpose=='next_task' else ReviewInspection(read_requests=reads)
        return NextTaskReview(action='wait',reason='收到原文，等待真实证据',wake_condition='A提交证据') \
            if purpose=='next_task' else TaskReview(action='wait',reason='收到原文',public_update='等待A')
    if purpose=='next_task':
        monkeypatch.setattr(companion_autonomy,'_structured',model)
        assert run(env).status=='completed'
    else:
        req=ChatRequest(messages=[],session_id=env.cid,run_id='delivery-check')
        result=asyncio.run(env.runtime.context_reviews.call(req,env.goal,purpose,TaskReview,'核对',{},model))
        assert result.action=='wait'
    assert len(calls)==4
    review=env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id'])[0]
    audit=env.runtime.context_reviews.read(env.goal['goal_id'],env.goal['phase_id'],review['review_id'])
    requests=[json.loads(e['body_json']) for e in audit['events'] if e['kind']=='model_request']
    assert requests[1]['read_delivery']['sources']==requests[2]['read_delivery']['sources']==[]
    delivered=requests[-1]['read_delivery']
    assert delivered['meaning']=='included_in_request_not_verified'
    assert delivered['sources'][0]['reference']==reference
    assert delivered['sources'][0]['content_hash']


def test_new_evidence_can_be_read_beyond_three_rounds_with_a_bounded_context(env,monkeypatch):
    references=[]
    for i in range(8):
        message=env.messages.append_user(conversation_id=env.cid,content=f'资料{i}：'+'x'*13000,
            idempotency_key=f'long-source-{i}',project_id=None,binding_version=None)
        env.messages.finish_agent_turn(message,recipient='agent_b')
        references.append('message:'+message['message_id'])
    calls=[]
    async def model(_sid,_cfg,schema,_guide,payload):
        if schema is NextTaskReview:
            calls.append(json.loads(json.dumps(payload)))
            assert len(payload['read_results'])<=6
            if len(calls)<=len(references):
                return NextTaskReview(action='inspect',reason='检查不同的新证据',
                    read_requests=[ReviewRead(reference=references[len(calls)-1])])
            assert len(payload['inspection_progress']['inspected_sources'])==8
            assert references[0] not in [r['reference'] for r in payload['read_results']]
            return execute(facts=[ReviewFact(statement='已核对八项来源，接续现场核查',evidence_refs=[references[0]])])
        return GoalCycleDecision(action='complete',reason='实际核验通过',public_update='已核验',
            evidence_refs=[payload['current_tools'][0]['evidence_id']])
    async def business(req):
        assert 'read_results' not in req.messages[0].content
        assert 'inspection_progress' not in req.messages[0].content
        yield {'type':'tool_end','name':'read_file','ok':True,'output':'实际证据'}
        yield {'type':'done'}
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed' and len(calls)==9


def test_no_progress_feedback_allows_a_model_to_choose_new_evidence(env,monkeypatch):
    references=['message:'+user(env,f'资料{i}')['message_id'] for i in range(2)]
    calls=[]
    async def model(_sid,_cfg,schema,_guide,payload):
        calls.append(json.loads(json.dumps(payload)))
        if len(calls)==3:
            assert payload['inspection_progress']['feedback']
        if len(calls)<=3:
            return NextTaskReview(action='inspect',reason='读取来源',
                read_requests=[ReviewRead(reference=references[0 if len(calls)<3 else 1])])
        assert payload['inspection_progress']['feedback']==''
        return NextTaskReview(action='wait',reason='等待现场材料',wake_condition='新材料到达')
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    assert run(env).status=='completed' and len(calls)==4


@pytest.mark.parametrize('interruption',['provider_error','cancelled'])
@pytest.mark.parametrize('checkpoint_layout',['current','legacy','partial_batch'])
def test_unfinished_inspection_resumes_after_restart_without_repeating_reads(env,monkeypatch,interruption,checkpoint_layout):
    reference=old_receipt(env)
    calls=[]
    async def model(*_):
        calls.append(1)
        if len(calls)==1:
            return NextTaskReview(action='inspect',reason='回读已有结果',
                read_requests=[ReviewRead(reference=reference,offset=12000)])
        if interruption=='cancelled':raise asyncio.CancelledError()
        raise RuntimeError('test provider unavailable')
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    assert run(env).status==('cancelled' if interruption=='cancelled' else 'failed')
    if checkpoint_layout!='current':
        review=env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id'])[0]
        with env.runtime.store.connect() as conn:
            if checkpoint_layout=='legacy':
                conn.execute("DELETE FROM companion_context_review_events WHERE review_id=? AND kind='inspection_checkpoint'",
                    (review['review_id'],))
            else:
                conn.execute("DELETE FROM companion_context_review_events WHERE review_id=? AND seq=(SELECT MAX(seq) "
                    "FROM companion_context_review_events WHERE review_id=? AND kind='inspection_checkpoint')",
                    (review['review_id'],review['review_id']))
    from tlb_agent.core.companion_review_context import ContextReviewStore
    env.runtime.context_reviews=ContextReviewStore(env.runtime.store)
    async def resumed(_sid,_cfg,schema,_guide,payload):
        assert payload['previous_handoff'] is None
        assert 'END_OF_ORIGINAL' in payload['read_results'][0]['content']
        assert payload['inspection_progress']['inspected_sources'][0]['reference']==reference
        return NextTaskReview(action='wait',reason='保留已有调查，等待新增资料',wake_condition='新增资料')
    monkeypatch.setattr(companion_autonomy,'_structured',resumed)
    assert run(env).status=='completed'


@pytest.mark.parametrize('change',['policy','source','node','procedure','version','phase'])
def test_inspection_checkpoint_rejects_changed_scope_or_source(env,monkeypatch,change):
    reference=old_receipt(env)
    calls=[]
    async def model(*_):
        calls.append(1)
        if len(calls)==1:
            return NextTaskReview(action='inspect',reason='回读资料',read_requests=[ReviewRead(reference=reference)])
        raise RuntimeError('test interrupted')
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    assert run(env).status=='failed'
    if change=='policy':
        policies=GoalPolicyStore(env.runtime.store.db_path); policy=policies.get(env.goal['goal_id']); version=policy.pop('version')
        policies.save(env.goal['goal_id'],version,{**policy,'file_write':'deny'})
    elif change=='source':
        with env.runtime.store.connect() as conn:
            conn.execute('UPDATE chat_run_events SET event=? WHERE run_id=?',
                (json.dumps({'type':'tool_end','name':'read_file','ok':True,'output':'changed source'}),'old-proof'))
    elif change=='node':
        env.runtime.store.add_plan(env.goal['goal_id'],env.goal['version'],[{'key':'other','title':'另一项调查',
            'success_signal':'新材料','executor':'b','executor_reason':'独立调查'}],[],'补充任务',set())
        other=next(n for n in env.runtime.store.nodes(env.goal['goal_id']) if n['node_id']!=env.node['node_id'])
        env.node=other
    else:
        goal=env.runtime.store.goal(env.goal['goal_id'])
        if change=='procedure':
            env.runtime.procedures.publish(goal['goal_id'],goal['phase_id'],
                {**DEFAULT_PROCEDURE.model_dump(),'mode':'once','approach':'新的调查流程'},
                expected_revision=1,reason='调整方法',request_key='new-method')
        elif change=='version':
            env.runtime.store.control(goal['goal_id'],goal['version'],'pause')
        else:
            env.runtime.store.save_user(goal_id=goal['goal_id'],version=goal['version'],
                statement='新的目标阶段',success_signal='新的标准')
        goal=env.runtime.store.goal(env.goal['goal_id'])
        snapshot=env.runtime.context_reviews.snapshot(goal)
        checkpoint=env.runtime.context_reviews.resume_inspection(goal,env.node,snapshot,'new-review')
        assert checkpoint['read_results']==[] and checkpoint['inspected_sources']==[]
        return
    async def resumed(_sid,_cfg,schema,_guide,payload):
        assert payload['read_results']==[]
        assert payload['inspection_progress']['inspected_sources']==[]
        return NextTaskReview(action='wait',reason='等待新材料',wake_condition='新材料')
    monkeypatch.setattr(companion_autonomy,'_structured',resumed)
    if change=='node':
        goal=env.runtime.store.goal(env.goal['goal_id'])
        asyncio.run(env.runtime.cycle(goal,env.node,[]))
        assert env.supervisor.companion_runs(env.cid,'b')[0].status=='completed'
    else:
        assert run(env).status=='completed'


def test_executor_can_read_original_evidence_with_goal_scoped_tool_and_read_is_not_proof(env):
    reference=old_receipt(env)
    scope=GoalExecution(env.messages.db_path,env.goal['goal_id'],env.goal['phase_id'],'executor',env.node['node_id'],goal_version=1)
    with bind_execution(scope):
        reader=next(t for t in build_goal_work_tools(env.cid) if t.name=='goal_review_read')
        value=json.loads(reader.invoke({'operation':'source','reference':reference,'offset':12000}))
        assert 'END_OF_ORIGINAL' in value['content']
        with pytest.raises(ValueError,match='offset_invalid'):
            reader.invoke({'operation':'source','reference':reference,'offset':-1})
        async def try_complete():
            await env.runtime.apply(ChatRequest(messages=[],session_id=env.cid),env.goal,env.node,[],
                {'goal':env.goal,'evidence':[],'current_tools':[{'evidence_id':'audit-read','name':'goal_review_read','ok':True}]},
                GoalCycleDecision(action='complete',reason='只读了复审记录',public_update='不能算通过',evidence_refs=['audit-read']))
        asyncio.run(try_complete())
        # 完成证据线保留但不终止整轮：读复审记录仍不能算通过。
        assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status'] != 'completed'

def test_private_scheduler_switch_is_not_accepted_from_client_json():
    req=ChatRequest.model_validate({'messages':[],'_isolated_goal_review':True})
    assert req._isolated_goal_review is False


def test_ready_a_dispatch_reuses_one_review_and_repeated_ticks_do_not_duplicate_task(env,monkeypatch):
    kicks=[]
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_goal_nodes SET executor='a',project_id='p1' WHERE node_id=?",(env.node['node_id'],))
    monkeypatch.setattr(host_client,'issue_companion_task_scope',lambda *_:{'projectId':'p1','version':1})
    monkeypatch.setattr('tlb_agent.core.companion_a.get_companion_a_processor',lambda:SimpleNamespace(kick=kicks.append))
    calls=[]
    async def model(_sid,_cfg,schema,*_):
        calls.append(schema)
        if schema is TaskReview:
            return TaskReview(action='wait',reason='A仍在执行',public_update='等待实际结果')
        assert schema is NextTaskReview
        return NextTaskReview(action='delegate_a',reason='任务已明确',task='核对当前文件及测试证据')
    async def forbidden(*_):
        raise AssertionError('do not implement or add another review before an already reviewed handoff')
        yield
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',forbidden)
    actual=run(env)
    assert actual.status=='completed' and calls==[NextTaskReview] and len(kicks)==1
    instruction = env.messages.messages_after(env.cid, thread_id='companion-task:' + kicks[0])[-1]['content']
    assert instruction=='核对当前文件及测试证据'
    task=env.messages.task_for_conversation(env.cid,kicks[0])
    assert task['success_signal']==env.node['success_signal']
    from tlb_agent.core.companion_a import CompanionAProcessor
    trigger=env.messages.messages_after(env.cid,thread_id='companion-task:'+kicks[0])[-1]
    request=CompanionAProcessor(env.messages)._request(trigger,task)
    assert env.node['success_signal'] in ''.join(request.plugin_prompts)
    for _ in range(3):asyncio.run(env.runtime.tick())
    # A normal start needs no second model review after the committed dispatch.
    assert len(env.messages.recent_tasks(env.cid))==1 and calls==[NextTaskReview]
    assert any(r['purpose']=='next_task' for r in env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id']))


def test_running_a_uses_existing_status_review_without_a_second_task_review(env,monkeypatch):
    env.runtime.store.begin(env.goal['goal_id'],env.goal['version'],env.node['node_id'],'initial-b')
    env.messages.create_task(task_id='a',conversation_id=env.cid,objective='核验',success_signal='工具事实',
        project_id=None,binding_version=None,origin='desire',desire_id=env.goal['goal_id'],goal_source='user')
    env.runtime.store.link_task(env.goal,env.node['node_id'],'a')
    env.messages.set_task_status(env.cid,'a','running',allowed=('queued',))
    calls=[]
    async def model(_sid,_cfg,schema,*_):
        calls.append(schema)
        assert schema is TaskReview
        return TaskReview(action='wait',reason='A仍正常执行',public_update='继续等待任务结果')
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    actual=run(env)
    assert actual.status=='completed' and calls==[TaskReview]
    assert len(env.messages.recent_tasks(env.cid))==1
    assert env.runtime.context_reviews.index(env.goal['goal_id'],env.goal['phase_id'])[0]['purpose']=='task_status'


def test_admission_time_user_message_is_in_refreshed_review_and_execution_context(env,monkeypatch):
    async def config(req):
        user(env,'排队期间新增：保留所有旧测试')
        req._run_llm_config={'provider':'test','model':'test','baseUrl':''}
        return req._run_llm_config
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.prepare_run_llm',config)
    async def model(_sid,_cfg,schema,_guide,payload):
        if schema is NextTaskReview:
            assert '排队期间新增：保留所有旧测试' in str(payload['management_context'])
            return execute()
        return GoalCycleDecision(action='complete',reason='按新要求核验',public_update='已验证',
            evidence_refs=[payload['current_tools'][0]['evidence_id']])
    async def business(req):
        assert '排队期间新增：保留所有旧测试' in req.messages[0].content
        yield {'type':'tool_end','name':'read_file','ok':True,'output':'实际核验'}
        yield {'type':'done'}
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed'


def test_recent_a_evidence_uses_latest_three_runs_instead_of_oldest_three(env):
    env.runtime.store.begin(env.goal['goal_id'],env.goal['version'],env.node['node_id'],'initial-b')
    env.messages.create_task(task_id='a',conversation_id=env.cid,objective='核验',success_signal='实际验证',
        project_id=None,binding_version=None,origin='desire',desire_id=env.goal['goal_id'],goal_source='user')
    env.runtime.store.link_task(env.goal,env.node['node_id'],'a')
    for i in range(4):
        rid=f'a-{i}'
        env.supervisor._store.create_run(ChatRunRecord(rid,env.cid,f'a:message:r1','completed',time.time()+i,
            lane_kind='companion_a',lane_id='a',task_id='a'))
        env.supervisor._store.append_event(rid,{'type':'tool_end','name':'read_file','ok':True,'output':str(i)})
    node=env.runtime.store.nodes(env.goal['goal_id'])[0]
    refs=[e['evidence_id'] for e in env.runtime.evidence(env.goal,node,[]) if e['evidence_id'].startswith('a-run:')]
    assert refs==['a-run:a-1:tool:1','a-run:a-2:tool:1','a-run:a-3:tool:1']


def test_review_audit_survives_restart_and_only_final_handoff_is_reused(env,monkeypatch):
    calls=[]
    async def model(_sid,_cfg,schema,_guide,payload):
        calls.append(payload)
        if len(calls)==2:
            assert payload['previous_handoff']['reason']=='等待资料更新'
            assert payload['recent_messages']==[]
            assert payload['read_results']==[]
        return NextTaskReview(action='wait',reason='等待资料更新',wake_condition='新证据或到期',next_check_seconds=300)
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    user(env,'已有要求')
    assert run(env).status=='completed'
    from tlb_agent.core.companion_review_context import ContextReviewStore
    env.runtime.context_reviews=ContextReviewStore(env.runtime.store)
    assert run(env).status=='completed'
    assert len(calls)==2


def test_quoted_credentials_are_redacted_in_audit_and_source_reads(env):
    from tlb_agent.core.companion_review_context import audit_value
    secret='local-auth-value-that-must-not-leak'
    value=audit_value({'TLB_HOST_TOKEN':secret,'output':json.dumps({'api_key':secret}),
                       'messages':[{'content':'Authorization: Bearer '+secret}]})
    assert secret not in json.dumps(value)
    assert '[REDACTED]' in json.dumps(value)


def test_review_keeps_active_contract_and_indexes_retired_nodes_and_checkpoint(env):
    from tlb_agent.core.companion_review_context import review_context
    ledger = WorkLedger(env.runtime.store)
    ledger.append(env.goal['goal_id'], env.goal['phase_id'], summary='接续当前进度',
        data={'details': 'ORIGINAL_CHECKPOINT' * 500}, request_key='compact', checkpoint_revision=0)
    retired = env.runtime.store.add_plan(env.goal['goal_id'], env.goal['version'],
        [{'key':'retired', 'title':'旧方案', 'success_signal':'RETIRED_CRITERIA' * 100}], [], '原方案', set())[-1]
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_goal_nodes SET status='cancelled',reason=? WHERE node_id=?",
            ('RETIRED_REASON' * 100, retired['node_id']))
    payload = env.runtime.context_payload(env.goal, env.node, [])
    before = json.dumps(payload, ensure_ascii=False)
    context = review_context(payload)
    assert json.dumps(payload, ensure_ascii=False) == before  # never mutate the authoritative snapshot
    assert context['goal'] == payload['goal']
    assert context['action_policy'] == payload['action_policy']
    assert context['current_node']['success_signal'] == env.node['success_signal']
    assert context['working_procedure']['procedure'] == payload['working_procedure']['procedure']
    assert 'ORIGINAL_CHECKPOINT' not in str(context)
    assert 'RETIRED_CRITERIA' not in str(context) and 'RETIRED_REASON' not in str(context)
    assert len(json.dumps(context, ensure_ascii=False)) < len(before)
    source = env.runtime.context_reviews.source(env.goal['goal_id'], env.goal['phase_id'], 'node:'+retired['node_id'])
    assert 'RETIRED_CRITERIA' in source['content'] and 'RETIRED_REASON' in source['content']
    checkpoint = context['work_ledger']['checkpoint']['reference']
    assert 'ORIGINAL_CHECKPOINT' in env.runtime.context_reviews.source(env.goal['goal_id'], env.goal['phase_id'], checkpoint)['content']


def test_node_source_cannot_cross_goal_scope(env):
    other = env.runtime.store.save_user(start_enabled=True, statement='另一个目标', success_signal='独立数据')
    node = env.runtime.store.add_plan(other['goal_id'], other['version'],
        [{'key':'foreign','title':'其他节点','success_signal':'不可跨域读取'}], [], '另一计划', set())[0]
    with pytest.raises(ValueError, match='review_source_not_found'):
        env.runtime.context_reviews.source(env.goal['goal_id'], env.goal['phase_id'], 'node:'+node['node_id'])


@pytest.mark.parametrize('timeout', [False, True])
def test_review_records_structured_attempt_lifecycle_and_resets_context(env, monkeypatch, timeout):
    from langchain_core.messages import AIMessageChunk
    from tlb_agent.core.companion_review_context import current_review_event_sink
    from tlb_agent.deep_analysis.structured_output import StructuredOutputError
    class Model:
        def bind_tools(self, *_args, **_kwargs): return self
        async def astream(self, _messages):
            yield AIMessageChunk(content='', additional_kwargs={'reasoning_content':'PRIVATE_THOUGHT'})
            if timeout:
                raise asyncio.TimeoutError()
            yield AIMessageChunk(content='', tool_call_chunks=[{'name':'NextTaskReview', 'index':0, 'id':'c',
                'args':json.dumps({'action':'wait','reason':'等待资料','wake_condition':'收到新资料'})}])
        async def ainvoke(self, _messages):
            raise asyncio.TimeoutError()
    monkeypatch.setattr(companion_autonomy, 'get_llm', lambda **_: Model())
    store = env.runtime.context_reviews
    review_id = store.start(SimpleNamespace(run_id='diagnostic-test'), env.goal, 'next_task', store.snapshot(env.goal))
    req = ChatRequest(messages=[], session_id=env.cid, llm_override={'provider':'test','model':'test'})
    req._run_llm_config = {'provider':'test','model':'test'}
    async def invoke():
        return await store.invoke_model(review_id, req, NextTaskReview, '核验', {}, companion_autonomy._structured)
    if timeout:
        with pytest.raises(StructuredOutputError, match='timeout'): asyncio.run(invoke())
    else:
        assert asyncio.run(invoke()).action == 'wait'
    assert current_review_event_sink() is None
    events = store.read(env.goal['goal_id'], env.goal['phase_id'], review_id)['events']
    audit = [json.loads(e['body_json']) for e in events if e['kind'] == 'model_progress']
    names = [e['event'] for e in audit]
    assert names == ['llm.attempt.start','llm.first_activity','llm.stream.progress',
                     'llm.attempt.error' if timeout else 'llm.attempt.done']
    assert audit[-2]['stream_chunks'] == (1 if timeout else 2)
    assert audit[-2]['reasoning_chars'] == len('PRIVATE_THOUGHT')
    assert audit[-1]['duration_ms'] >= 0
    assert 'PRIVATE_THOUGHT' not in json.dumps(events)


@pytest.mark.parametrize('schema,decision', [
    (TaskReview, {'action':'wait','reason':'原文核对完成，A继续执行','public_update':'等待A'}),
    (ProcedurePlanReview, {'reason':'原计划有效','public_update':'沿用原计划'}),
    (GoalProcedure, DEFAULT_PROCEDURE.model_dump()),
])
def test_review_native_envelope_reads_paginated_original_before_deciding(env, monkeypatch, schema, decision):
    from langchain_core.messages import AIMessage
    from tlb_agent.core.companion_review_context import current_review_schema
    original = 'BEGIN_'+'x'*13000+'_ORIGINAL_END'
    calls = []
    class Model:
        def bind_tools(self, schemas, **_):
            self.schema = schemas[0]
            return self
        async def ainvoke(self, messages):
            payload = json.loads(messages[-1].content)
            calls.append(payload)
            if not payload.get('read_results'):
                args = {'read_requests':[{'reference':payload['current_tools'][0]['reference']}]}
            else:
                page = payload['read_results'][-1]
                if page['next_offset'] is not None:
                    args = {'read_requests':[{'reference':page['reference'], 'offset':page['next_offset']}]}
                else:
                    assert '_ORIGINAL_END' in page['content']
                    args = {'decision':decision}
            return AIMessage(content='', tool_calls=[{'name':self.schema.__name__, 'id':'r','args':args}])
    monkeypatch.setattr(companion_autonomy, 'get_llm', lambda **_: Model())
    req = ChatRequest(messages=[], session_id=env.cid, run_id='native-status-review')
    req._run_llm_config = {'provider':'test','model':'test'}
    payload = env.runtime.context_payload(env.goal,env.node,[])
    payload['current_tools'] = [{'evidence_id':'real-tool','ok':True,'name':'read_file','output':original}]
    review = asyncio.run(env.runtime.context_reviews.call(req,env.goal,'task_status',schema,'核对原文',payload,companion_autonomy._structured))
    assert isinstance(review,schema) and len(calls) >= 5
    assert current_review_schema(TaskReview) is TaskReview
    ref = calls[0]['current_tools'][0]['reference']
    # Persisted originals remain readable after the store is reconstructed.
    from tlb_agent.core.companion_review_context import ContextReviewStore
    store = ContextReviewStore(env.runtime.store)
    assert original[:100] in store.source(env.goal['goal_id'],env.goal['phase_id'],ref)['content']
    foreign = env.runtime.store.save_user(statement='其他目标',success_signal='无跨域访问')
    with pytest.raises(ValueError, match='review_source_not_found'):
        store.source(foreign['goal_id'],foreign['phase_id'],ref)
    policies=GoalPolicyStore(env.runtime.store.db_path)
    policy=policies.get(env.goal['goal_id']);version=policy.pop('version')
    policies.save(env.goal['goal_id'],version,{**policy,'file_write':'deny'})
    with pytest.raises(ValueError, match='review_source_not_found'):
        store.source(env.goal['goal_id'],env.goal['phase_id'],ref)
    assert env.messages.recent_tasks(env.cid) == []


@pytest.mark.parametrize('purpose,schema,decision', [
    ('dispatch',DispatchReview,{'action':'wait','reason':'等资料','public_update':'等待'}),
    ('decision',GoalCycleDecision,{'action':'wait','reason':'等资料','public_update':'等待'}),
])
def test_all_decision_calls_use_compact_inputs_and_allow_source_inspection(env,purpose,schema,decision):
    from tlb_agent.core.companion_review_payload import ReviewInspection, ReviewRead
    payload = env.runtime.context_payload(env.goal,env.node,[])
    payload['evidence'] = [{'evidence_id':'proof','name':'shell_exec','ok':True,'output':'detail_'+'z'*12000}]
    calls = []
    async def model(_sid,_cfg,actual,_guide,context):
        assert actual is schema
        calls.append(context)
        assert 'context_budget' in context
        if len(calls)==1:
            assert len(context['evidence'][0]['preview']) <= 160
            return ReviewInspection(read_requests=[ReviewRead(reference=context['evidence'][0]['reference'])])
        assert 'detail_' in context['read_results'][0]['content']
        return schema.model_validate(decision)
    req=ChatRequest(messages=[],session_id=env.cid,run_id=purpose)
    assert asyncio.run(env.runtime.context_reviews.call(req,env.goal,purpose,schema,'复审',payload,model)).action=='wait'
    assert len(calls)==2


def test_status_inspection_resume_preserves_page_size_and_invalidates_changed_goal(env):
    from tlb_agent.core.companion_review_payload import ReviewInspection, ReviewRead
    payload = env.runtime.context_payload(env.goal,env.node,[])
    payload['current_tools'] = [{'evidence_id':'proof','name':'read_file','ok':True,'output':'p'*13000}]
    req=ChatRequest(messages=[],session_id=env.cid,run_id='status-before-restart')
    calls=[]
    async def interrupted(_sid,_cfg,_schema,_guide,context):
        calls.append(context)
        if len(calls)==1:
            return ReviewInspection(read_requests=[ReviewRead(reference=context['current_tools'][0]['reference'])])
        raise RuntimeError('provider interrupted')
    with pytest.raises(RuntimeError,match='provider interrupted'):
        asyncio.run(env.runtime.context_reviews.call(req,env.goal,'task_status',TaskReview,'复审',payload,interrupted))
    from tlb_agent.core.companion_review_context import ContextReviewStore
    env.runtime.context_reviews=ContextReviewStore(env.runtime.store)
    async def resumed(_sid,_cfg,_schema,_guide,context):
        assert len(context['read_results'])==1 and context['read_results'][0]['next_offset']==4000
        env.runtime.store.control(env.goal['goal_id'],env.goal['version'],'pause')
        return TaskReview(action='wait',reason='等A',public_update='等待')
    req.run_id='status-after-restart'
    with pytest.raises(ValueError,match='review_snapshot_changed'):
        asyncio.run(env.runtime.context_reviews.call(req,env.goal,'task_status',TaskReview,'复审',payload,resumed))


def test_repeated_status_inspection_defers_without_business_failure(env,monkeypatch):
    from tlb_agent.core.companion_review_payload import ReviewInspection, ReviewRead
    async def model(_sid,_cfg,_schema,_guide,_payload):
        reads = [ReviewRead(reference='user-goal:'+env.goal['goal_id']+':v1')]
        return NextTaskReview(action='inspect',reason='核对当前来源',read_requests=reads) if _schema is NextTaskReview \
            else ReviewInspection(read_requests=reads)
    monkeypatch.setattr(companion_autonomy,'_structured',model)
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_goal_nodes SET executor='a',project_id='p1' WHERE node_id=?",(env.node['node_id'],))
    actual=run(env)
    assert actual.status=='completed' and env.messages.recent_tasks(env.cid)==[]
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['attempts']==0
    assert env.runtime.store.goal(env.goal['goal_id'])['next_wake_at']>time.time()+290


def test_single_dispatch_investigation_decision_hands_off_without_second_preflight(env, monkeypatch):
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_goal_nodes SET executor='a',project_id='p1' WHERE node_id=?", (env.node['node_id'],))
    calls, business = [], []
    async def model(_sid, _cfg, schema, guide, payload):
        calls.append(schema)
        if schema is NextTaskReview:
            assert payload['work_purpose'] == 'dispatch' and payload['dispatch_ready']
            return NextTaskReview(action='execute', task='只调查新限制是否影响原计划',
                success_signal='核对真实限制并形成决定', reason='派发前需要一次现场调查')
        assert schema is GoalCycleDecision
        return GoalCycleDecision(action='wait', reason='等待外部资料更新', public_update='已核对，等待外部资料', next_check_seconds=300)
    async def observe(req):
        business.append(json.loads(req.messages[0].content))
        assert business[-1]['next_task']['task'] == '只调查新限制是否影响原计划'
        assert '返回delegate_a' not in ''.join(req.plugin_prompts)
        yield {'type': 'tool_end', 'name': 'read_file', 'ok': True, 'output': '真实调查结果'}
        yield {'type': 'done'}
    monkeypatch.setattr(companion_autonomy, '_structured', model)
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    actual = run(env)
    assert actual.status == 'completed', actual.error
    assert calls == [NextTaskReview, GoalCycleDecision] and len(business) == 1
    assert env.messages.recent_tasks(env.cid) == []


@pytest.mark.parametrize('mismatch', ['executor', 'criterion'])
def test_unified_decision_cannot_bypass_dispatch_readiness_or_node_contract(env, monkeypatch, mismatch):
    grants = []
    if mismatch == 'criterion':
        with env.runtime.store.connect() as conn:
            conn.execute("UPDATE companion_goal_nodes SET executor='a',project_id='p1' WHERE node_id=?", (env.node['node_id'],))
    async def model(*_):
        return NextTaskReview(action='delegate_a', task='新的任务正文', reason='尝试改变派单契约',
            success_signal='另一标准' if mismatch == 'criterion' else env.node['success_signal'])
    monkeypatch.setattr(companion_autonomy, '_structured', model)
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', lambda *args: grants.append(args) or {'projectId': 'p1', 'version': 1})
    actual = run(env)
    assert actual.status == 'completed', actual.error
    if mismatch == 'executor':
        # 执行者不是 A：不派发，确定性推迟后继续。
        assert grants == [] and env.messages.recent_tasks(env.cid) == []
    else:
        # 完成标准一律以节点为准：B 不能改写契约，也不因此终止整轮。
        assert len(grants) == 1
        tasks = env.messages.recent_tasks(env.cid)
        assert tasks and tasks[0]['success_signal'] == env.node['success_signal']


def test_dispatch_transport_failure_reuses_the_decision_for_bounded_diagnosis(env, monkeypatch):
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_goal_nodes SET executor='a',project_id='p1' WHERE node_id=?", (env.node['node_id'],))
    calls, grants, diagnosis = [], [], []
    def unavailable(*args):
        grants.append(args)
        raise RuntimeError('scope_transport_unavailable')
    async def model(_sid, _cfg, schema, _guide, _payload):
        calls.append(schema)
        if schema is NextTaskReview:
            return NextTaskReview(action='delegate_a', task='按现有标准核验',
                success_signal=env.node['success_signal'], reason='当前计划可执行')
        return GoalCycleDecision(action='wait', reason='派发通道不可用，等待恢复后对账',
            public_update='保留决定，等待通道恢复', next_check_seconds=300)
    async def observe(req):
        data = json.loads(req.messages[0].content)
        diagnosis.append(data)
        assert 'scope_transport_unavailable' in data['next_task']['task']
        assert '未知副作用' in ''.join(req.plugin_prompts)
        yield {'type': 'done'}
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', unavailable)
    monkeypatch.setattr(companion_autonomy, '_structured', model)
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    actual = run(env)
    assert actual.status == 'completed', actual.error
    assert calls == [NextTaskReview, GoalCycleDecision] and len(grants) == len(diagnosis) == 1
    assert env.messages.recent_tasks(env.cid) == []


def test_purpose_projected_background_retains_scoped_readable_originals(env):
    from tlb_agent.core.companion_review_payload import ReviewInspection
    payload = env.runtime.context_payload(env.goal, env.node, [])
    original = 'BACKGROUND_TEMPLATE_' + 'q' * 12000
    payload['procedure_templates'] = [{'body': original}]
    calls = []
    async def model(_sid, _cfg, _schema, _guide, data):
        calls.append(data)
        if len(calls) == 1:
            assert 'procedure_templates' not in data
            return ReviewInspection(read_requests=[ReviewRead(reference=data['background_procedure_templates']['reference'])])
        assert 'BACKGROUND_TEMPLATE_' in data['read_results'][0]['content']
        return TaskReview(action='wait', reason='原文已送达', public_update='等待结果')
    req = ChatRequest(messages=[], session_id=env.cid, run_id='focused-input')
    result = asyncio.run(env.runtime.context_reviews.call(req, env.goal, 'task_status', TaskReview, '核对', payload, model))
    assert result.action == 'wait' and len(calls) == 2
    ref = calls[0]['background_procedure_templates']['reference']
    assert original[:100] in env.runtime.context_reviews.source(env.goal['goal_id'], env.goal['phase_id'], ref)['content']
