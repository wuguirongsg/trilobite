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
from tlb_agent.core.companion_goal_transitions import commit_continuation, next_task_context
from tlb_agent.core.companion_goal_types import GoalCycleDecision
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_procedures import DEFAULT_PROCEDURE
from tlb_agent.core.companion_work_ledger import WorkLedger
from tlb_agent.core.models import ChatRequest
from tlb_agent.tools.companion_goal import GoalTurn, bind_goal_turn
from tlb_agent.tools.goal_work import build_goal_work_tools
from tlb_agent.tools.companion_tasks import build_companion_task_tools


@pytest.fixture
def env(tmp_path,monkeypatch):
    path=tmp_path/'runs.db'
    controller=CompanionAutonomyController(CompanionDesireStore(path),CompanionMessageStore(path))
    runtime=controller.goal_runtime
    goal=runtime.store.save_user(start_enabled=True,statement='独立启动终端',success_signal='实际可用并有验证')
    runtime.procedures.publish(goal['goal_id'],goal['phase_id'],{**DEFAULT_PROCEDURE.model_dump(),'mode':'once'},
        expected_revision=0,reason='已有方法',request_key='method')
    node=runtime.store.add_plan(goal['goal_id'],goal['version'],[{'key':'one','title':'核对启动',
        'success_signal':'实际回归证据','executor':'b'}],[],'计划',set())[0]
    supervisor=ChatRunSupervisor(path)
    kicks=[]
    monkeypatch.setattr(companion_goal_runtime,'get_chat_supervisor',lambda:supervisor)
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.get_chat_supervisor',lambda:supervisor)
    monkeypatch.setattr(host_client,'ensure_companion_goal_conversation',lambda *_:{'id':conversation_id(goal['goal_id'])})
    monkeypatch.setattr(host_client,'get_companion_project_scope',lambda *_:{'binding':None})
    monkeypatch.setattr(host_client,'issue_companion_task_scope',lambda _cid,_tid,pid:{'projectId':pid,'version':1})
    monkeypatch.setattr(host_client,'check_companion_goal_action',lambda *_:{'kind':'allow'})
    monkeypatch.setattr(host_client,'finish_companion_goal_action',lambda *_:None)
    monkeypatch.setattr('tlb_agent.core.companion_a.get_companion_a_processor',lambda:SimpleNamespace(kick=kicks.append))
    async def prepare(req):
        req._run_llm_config={'provider':'test','model':'test','baseUrl':''}
        return req._run_llm_config
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.prepare_run_llm',prepare)
    async def forbidden(*_):
        raise AssertionError('No structured preflight/status/dispatch/final review may run')
    monkeypatch.setattr(companion_autonomy,'_structured',forbidden)
    chat_admission.reset()
    yield SimpleNamespace(controller=controller,runtime=runtime,goal=goal,node=node,supervisor=supervisor,
        messages=controller.messages,cid=conversation_id(goal['goal_id']),kicks=kicks)
    chat_admission.reset()


def run(env):
    goal=env.runtime.store.goal(env.goal['goal_id'])
    node=next((n for n in env.runtime.store.nodes(goal['goal_id'])
               if n['node_id']==env.node['node_id'] and n['status'] not in {'completed','cancelled'}),None)
    asyncio.run(env.runtime.cycle(goal,node,[]))
    return env.supervisor.companion_runs(env.cid,'b')[0]


async def invoke(req,name,args):
    tools={t.name:t for t in build_goal_work_tools(req.session_id)+build_companion_task_tools(req.session_id)}
    yield {'type':'tool_start','name':name,'input':args}
    output=await tools[name].ainvoke(args)
    yield {'type':'tool_end','name':name,'output':output,'ok':True}


def install(env,monkeypatch,calls):
    async def business(req):
        for name,args in calls:
            async for event in invoke(req,name,args):
                yield event
        yield {'type':'done'}
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)


def test_production_uses_shared_engine_and_persists_a_next_task_without_another_model(env,monkeypatch):
    seen=[]
    async def business(req):
        seen.append(json.loads(req.messages[0].content))
        assert seen[-1]['source']=='b_goal_react'
        assert 'read_results' not in seen[-1] and 'previous_handoff' not in seen[-1]
        async for event in invoke(req,'goal_finish',{'action':'continue','reason':'先核对现有启动方式',
            'next_task':'查看已有启动日志，定位首次启动失败的原因。'}):yield event
        raise AssertionError('successful goal commit must close this run')
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed'
    scope=next_task_context(env.runtime,env.runtime.store.goal(env.goal['goal_id']))
    assert scope['instruction']=='查看已有启动日志，定位首次启动失败的原因。'
    # Reopening stores simulates restart; the continuation survives without a new queue.
    reopened=CompanionAutonomyController(CompanionDesireStore(env.runtime.store.db_path),CompanionMessageStore(env.runtime.store.db_path)).goal_runtime
    assert next_task_context(reopened,reopened.store.goal(env.goal['goal_id']))==scope
    install(env,monkeypatch,[('goal_finish',{'action':'wait','reason':'等待资料','next_check_seconds':600})])
    assert run(env).status=='completed'
    assert env.runtime.store.goal(env.goal['goal_id'])['next_wake_at']>time.time()+590
    assert env.messages.recent_tasks(env.cid)==[]


def test_direct_work_and_acceptance_use_one_react_turn(env,monkeypatch):
    async def business(req):
        yield {'type':'tool_end','name':'read_file','ok':True,'output':'实际启动回归通过'}
        async for event in invoke(req,'goal_finish',{'action':'complete','reason':'已核对实际结果',
            'evidence_refs':[f'goal-run:{req.run_id}:tool:1']}):yield event
        raise AssertionError('no second execution phase')
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    result=run(env)
    assert result.status=='completed',result.error
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']=='completed'


def test_natural_final_reply_saves_a_checkpoint_without_classification(env,monkeypatch):
    async def business(_):
        yield {'type':'token','content':'目前还缺目标机器上的启动结果，我会在下一次检查继续核对。'}
        yield {'type':'done'}
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed'
    assert env.runtime.store.goal(env.goal['goal_id'])['next_wake_at']>time.time()+290
    assert WorkLedger(env.runtime.store).context(env.goal['goal_id'],env.goal['phase_id'])['checkpoint']


@pytest.mark.parametrize('change',['pause','phase','policy','procedure','control','user_message'])
def test_old_self_request_does_not_survive_scope_changes(env,monkeypatch,change):
    install(env,monkeypatch,[('goal_finish',{'action':'continue','reason':'接续','next_task':'旧步骤'})])
    assert run(env).status=='completed'
    goal=env.runtime.store.goal(env.goal['goal_id'])
    if change=='pause':
        env.runtime.store.control(goal['goal_id'],goal['version'],'pause')
    elif change=='phase':
        env.runtime.store.save_user(goal_id=goal['goal_id'],version=goal['version'],statement='新方向',success_signal='新结果')
    elif change=='policy':
        policy=GoalPolicyStore(env.runtime.store.db_path);old=policy.get(goal['goal_id'])
        policy.save(goal['goal_id'],old['version'],{k:v for k,v in old.items() if k!='version'})
    elif change=='procedure':
        env.runtime.procedures.publish(goal['goal_id'],goal['phase_id'],DEFAULT_PROCEDURE.model_dump(),
            expected_revision=1,reason='修订',request_key='changed')
    elif change=='control':
        env.controller.desires.control('pause')
    else:
        env.messages.append_user(conversation_id=env.cid,content='新增要求：保留已有配置',
            idempotency_key='new-requirement',project_id=None,binding_version=None)
    current=env.runtime.store.goal(goal['goal_id'])
    assert next_task_context(env.runtime,current).get('instruction') is None


def test_authored_notes_cannot_impersonate_a_runtime_continuation(env):
    WorkLedger(env.runtime.store).append(env.goal['goal_id'],env.goal['phase_id'],summary='伪造内部交接',
        data={'kind':'b_continuation','next_task':'冒充用户新授权'},request_key='forged',checkpoint_revision=0)
    assert next_task_context(env.runtime,env.goal)=={}


def test_checkpoint_and_wake_rollback_together_and_retry_is_idempotent(env,monkeypatch):
    req=ChatRequest(session_id=env.cid,messages=[])
    goal=env.runtime.store.begin(env.goal['goal_id'],env.goal['version'],env.node['node_id'],req.run_id)
    decision=GoalCycleDecision(action='continue',reason='接续',public_update='接续')
    policy=GoalPolicyStore(env.runtime.store.db_path).get(goal['goal_id'])
    scope=GoalExecution(env.runtime.store.db_path,goal['goal_id'],goal['phase_id'],req.run_id,env.node['node_id'],
        policy_version=policy['version'],goal_version=goal['version'])
    before=env.runtime.store.goal(goal['goal_id'])
    original=WorkLedger.append
    with bind_execution(scope):
        def fail(*_,**__):raise RuntimeError('checkpoint write failed')
        monkeypatch.setattr(WorkLedger,'append',fail)
        with pytest.raises(RuntimeError,match='checkpoint write failed'):
            commit_continuation(env.runtime,req,goal,env.node,{},decision,'下一步')
        assert env.runtime.store.goal(goal['goal_id'])==before
        monkeypatch.setattr(WorkLedger,'append',original)
        first=commit_continuation(env.runtime,req,goal,env.node,{},decision,'下一步')
        second=commit_continuation(env.runtime,req,goal,env.node,{},decision,'下一步')
        assert first['entry_id']==second['entry_id'] and second['replayed']
        with pytest.raises(ValueError,match='idempotency_conflict'):
            commit_continuation(env.runtime,req,goal,env.node,{},decision,'不同步骤')


@pytest.mark.parametrize('change',['pause','phase','policy','procedure'])
def test_change_during_react_prevents_the_old_dispatch(env,monkeypatch,change):
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_goal_nodes SET executor='a',project_id='p1' WHERE node_id=?",(env.node['node_id'],))
    async def business(req):
        goal=env.runtime.store.goal(env.goal['goal_id'])
        if change=='pause':env.runtime.store.control(goal['goal_id'],goal['version'],'pause')
        elif change=='phase':env.runtime.store.save_user(goal_id=goal['goal_id'],version=goal['version'],statement='新目标',success_signal='新验收')
        elif change=='policy':
            p=GoalPolicyStore(env.runtime.store.db_path);old=p.get(goal['goal_id']);p.save(goal['goal_id'],old['version'],{k:v for k,v in old.items() if k!='version'})
        else:env.runtime.procedures.publish(goal['goal_id'],goal['phase_id'],DEFAULT_PROCEDURE.model_dump(),expected_revision=1,reason='新方法',request_key='change')
        async for event in invoke(req,'companion_task_dispatch',{'message':'旧步骤','project_id':'p1'}):yield event
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    run(env)
    assert env.kicks==[] and env.messages.recent_tasks(env.cid)==[]


def test_invalid_reference_is_a_correctable_tool_error_not_a_failed_review(env,monkeypatch):
    async def business(req):
        with pytest.raises(ValueError,match='review_source_not_found'):
            async for _ in invoke(req,'goal_finish',{'action':'complete','reason':'错误引用',
                'evidence_refs':['a-run:missing:tool:1']}):pass
        assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']!='completed'
        async for event in invoke(req,'goal_finish',{'action':'wait','reason':'需要准确来源'}):yield event
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed'
    assert env.runtime.store.goal(env.goal['goal_id'])['failures']==0


def test_administrative_reads_cannot_complete_business_work(env,monkeypatch):
    async def business(req):
        async for event in invoke(req,'goal_status',{}):yield event
        async for event in invoke(req,'goal_finish',{'action':'complete','reason':'只有查账',
            'evidence_refs':[f'goal-run:{req.run_id}:tool:1']}):yield event
        async for event in invoke(req,'goal_finish',{'action':'wait','reason':'还需实际验证'}):yield event
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed'
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']!='completed'


def test_public_run_reader_pages_inputs_and_outputs_without_reasoning_or_cross_goal_reads(env,monkeypatch):
    run_id='a-history'
    env.messages.create_task(task_id='worker',conversation_id=env.cid,objective='测试',success_signal='结果',
        project_id=None,binding_version=None,origin='desire',desire_id=env.goal['goal_id'],goal_source='user')
    env.runtime.store.link_task(env.goal,env.node['node_id'],'worker')
    env.supervisor._store.create_run(ChatRunRecord(run_id,env.cid,'a:old:r1','completed',time.time(),
        lane_kind='companion_a',lane_id='worker',task_id='worker'))
    other=env.runtime.store.save_user(start_enabled=True,statement='另一个目标',success_signal='另一个结果')
    env.supervisor._store.create_run(ChatRunRecord('other-run',env.cid,'other','completed',time.time(),
        lane_kind='companion_b',lane_id='other'))
    with env.runtime.store.connect() as conn:
        conn.execute('INSERT INTO companion_goal_runs VALUES (?,?,?,NULL)',('other-run',other['goal_id'],other['phase_id']))
    for event in [{'type':'thought','content':'PRIVATE_REASONING'},
                  {'type':'tool_start','name':'read_file','input':{'path':'a.py'}},
                  {'type':'tool_end','name':'read_file','output':'x'*14000+'END_OF_RESULT','ok':True}]:
        env.supervisor._store.append_event(run_id,event)
    async def business(req):
        tools={t.name:t for t in build_goal_work_tools(req.session_id)}
        page=json.loads(await tools['companion_run_read'].ainvoke({'run_id':run_id}))
        assert 'PRIVATE_REASONING' not in str(page)
        assert page['events'][0]['type']=='tool_start'
        result=json.loads(await tools['companion_run_read'].ainvoke({'run_id':run_id,'event_seq':3,'offset':12000}))
        assert 'END_OF_RESULT' in result['content']
        for unowned in ['unowned','other-run']:
            with pytest.raises(ValueError,match='scope_mismatch'):
                await tools['companion_run_read'].ainvoke({'run_id':unowned})
        async for event in invoke(req,'goal_finish',{'action':'wait','reason':'已核对记录'}):yield event
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed'


def test_goal_tools_are_not_available_to_a_or_other_conversations(env):
    req=ChatRequest(session_id=env.cid,messages=[])
    scope=GoalExecution(env.runtime.store.db_path,env.goal['goal_id'],env.goal['phase_id'],req.run_id,env.node['node_id'],'worker')
    turn=GoalTurn(env.runtime,req,env.goal,env.node,[],{})
    from tlb_agent.tools.companion_goal import build_companion_goal_tools
    with bind_execution(scope),bind_goal_turn(turn):
        assert build_companion_goal_tools(env.cid)==[]
    assert build_companion_goal_tools('companion:other')==[]


def task_for(env,status='running',user_paused=False):
    env.runtime.store.begin(env.goal['goal_id'],env.goal['version'],env.node['node_id'],'initial')
    env.messages.create_task(task_id='worker',conversation_id=env.cid,objective='执行启动核查',success_signal='实际结果',
        project_id=None,binding_version=None,origin='desire',desire_id=env.goal['goal_id'],goal_source='user')
    env.runtime.store.link_task(env.goal,env.node['node_id'],'worker')
    env.messages.append_agent(conversation_id=env.cid,task_id='worker',channel='a_b',sender='agent_b',kind='task',
        content='请核对启动结果',idempotency_key='initial')
    env.messages.set_task_status(env.cid,'worker',status,allowed=('queued',))
    if user_paused:
        env.messages.pause_task(env.cid,'worker')
        env.messages.set_task_status(env.cid,'worker','paused',allowed=('pausing','paused'))
    return 'worker'


def test_user_paused_a_is_not_resumed_or_given_a_new_self_task(env,monkeypatch):
    task_for(env,user_paused=True)
    async def business(req):
        with pytest.raises(ValueError,match='user_paused_task'):
            async for _ in invoke(req,'goal_finish',{'action':'continue','reason':'错误接续','next_task':'继续旧任务'}):pass
        async for event in invoke(req,'goal_finish',{'action':'wait','reason':'保持用户暂停'}):yield event
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed'
    assert env.messages.task_for_conversation(env.cid,'worker')['status']=='paused'
    assert env.runtime.store.goal(env.goal['goal_id'])['next_wake_at'] is None
    assert env.kicks==[] and len(env.messages.recent_tasks(env.cid))==1


def test_new_user_requirements_are_refreshed_before_a_state_commit(env,monkeypatch):
    async def business(req):
        env.messages.append_user(conversation_id=env.cid,content='新增要求：不要改动配置文件',
            idempotency_key='during-run',project_id=None,binding_version=None)
        with pytest.raises(ValueError,match='goal_context_changed'):
            async for _ in invoke(req,'goal_finish',{'action':'continue','reason':'旧要求','next_task':'旧步骤'}):pass
        tools={t.name:t for t in build_goal_work_tools(req.session_id)}
        refreshed=json.loads(await tools['goal_status'].ainvoke({}))
        assert '不要改动配置文件' in str(refreshed)
        async for event in invoke(req,'goal_finish',{'action':'continue','reason':'已核对新约束','next_task':'保持配置不变，核对启动日志'}):yield event
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    actual=run(env)
    assert actual.status=='completed',actual.error
    assert '保持配置不变' in next_task_context(env.runtime,env.runtime.store.goal(env.goal['goal_id']))['instruction']


def test_refreshed_requirements_can_end_with_a_natural_reply(env,monkeypatch):
    async def business(req):
        env.messages.append_user(conversation_id=env.cid,content='只检查日志，不修改文件',
            idempotency_key='natural-refresh',project_id=None,binding_version=None)
        tools={t.name:t for t in build_goal_work_tools(req.session_id)}
        assert '不修改文件' in await tools['goal_status'].ainvoke({})
        yield {'type':'token','content':'已核对新要求，稍后继续只读检查。'}
        yield {'type':'done'}
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    result=run(env)
    assert result.status=='completed',result.error
    assert env.runtime.store.goal(env.goal['goal_id'])['failures']==0


@pytest.mark.parametrize('turns',[1,6,9])
def test_a_can_ask_b_and_continue_the_same_task_after_any_dialogue_count(env,monkeypatch,turns):
    from tlb_agent.core.companion_b import CompanionBProcessor
    task_for(env,status='waiting_for_b')
    for i in range(1,turns):
        env.messages.append_agent(conversation_id=env.cid,task_id='worker',channel='a_b',sender='agent_b',kind='task',
            content='补充需求',idempotency_key=f'prior:{i}')
    question=env.messages.append_agent(conversation_id=env.cid,task_id='worker',channel='a_b',sender='agent_a',kind='question',
        content='应核对哪个环境？',idempotency_key='question')
    async def acknowledge():
        return [e async for e in CompanionBProcessor(env.messages)._run_turn(ChatRequest(session_id=env.cid,messages=[]),question)]
    assert asyncio.run(acknowledge())[0]['type']=='goal_evaluation_queued'
    env.runtime.reconcile()
    async def business(req):
        assert '应核对哪个环境' in req.messages[0].content
        async for event in invoke(req,'companion_task_dispatch',{'message':'请核对当前目标环境，以启动日志为依据。'}):yield event
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    result=run(env)
    assert result.status=='completed',result.error
    assert len(env.messages.recent_tasks(env.cid))==1
    assert env.messages.count_a_turns('worker')==turns+1


def test_actual_a_tool_evidence_can_complete_node_then_whole_goal(env,monkeypatch):
    task_for(env,status='completed')
    env.runtime.reconcile()
    env.supervisor._store.create_run(ChatRunRecord('a-proof',env.cid,'a:result:r1','completed',time.time(),
        lane_kind='companion_a',lane_id='worker',task_id='worker'))
    env.supervisor._store.append_event('a-proof',{'type':'tool_end','name':'shell_exec','ok':True,'output':'启动测试通过'})
    install(env,monkeypatch,[('goal_finish',{'action':'complete','reason':'已核验启动结果','evidence_refs':['a-run:a-proof:tool:1']})])
    result=run(env)
    assert result.status=='completed',result.error
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status']=='completed'
    assert run(env).status=='completed'
    assert env.runtime.store.goal(env.goal['goal_id'])['status']=='completed'


def test_a_normal_progress_does_not_cause_a_second_b_review_before_due(env,monkeypatch):
    task_for(env)
    calls=[]
    async def business(req):
        calls.append(req.run_id)
        async for event in invoke(req,'goal_finish',{'action':'wait','reason':'A正在核对资料','next_check_seconds':600}):yield event
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed'
    async def exercise():
        for _ in range(3):await env.runtime.tick()
        await asyncio.sleep(.02)
    asyncio.run(exercise())
    assert len(calls)==1 and env.messages.task_for_conversation(env.cid,'worker')['status']=='running'
    assert env.kicks==[]


def test_dispatch_failure_can_be_diagnosed_in_the_same_react(env,monkeypatch):
    with env.runtime.store.connect() as conn:
        conn.execute("UPDATE companion_goal_nodes SET executor='a',project_id='p1' WHERE node_id=?",(env.node['node_id'],))
    def unavailable(*_):raise RuntimeError('Host temporarily unavailable')
    monkeypatch.setattr(host_client,'issue_companion_task_scope',unavailable)
    async def business(req):
        with pytest.raises(RuntimeError,match='Host temporarily unavailable'):
            async for _ in invoke(req,'companion_task_dispatch',{'message':'核对启动','project_id':'p1'}):pass
        async for event in invoke(req,'goal_finish',{'action':'wait','reason':'等待Host恢复','next_task':'核对Host状态后继续派发'}):yield event
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',business)
    assert run(env).status=='completed' and env.kicks==[] and env.messages.recent_tasks(env.cid)==[]
    assert env.runtime.store.goal(env.goal['goal_id'])['failures']==0


def test_real_shared_react_reads_then_checkpoints_without_a_second_engine(env,monkeypatch,tmp_path):
    from langchain_core.messages import AIMessage
    from tlb_agent.agents import research_agent as agent
    from tlb_agent.core.chat_observer import observe_chat
    monkeypatch.setenv('TLB_REFLECTION_BEFORE_SAVE','false')
    monkeypatch.setattr(agent,'_get_model_tier',lambda:'full')
    monkeypatch.setattr(agent,'_memory_prompt_blocks',lambda *a:'')
    def resolve(req):
        req._run_scope_resolved=SimpleNamespace(binding=None)
        req._run_bound_workspace=None
        return str(tmp_path),'default',False,''
    monkeypatch.setattr(agent,'_resolve_run_workspace',resolve)
    monkeypatch.setattr(agent,'_build_tools',lambda sid,*a,**kw:build_goal_work_tools(sid))
    class Model:
        def bind_tools(self,tools,**kwargs):
            assert {'goal_status','goal_finish','companion_run_read'}<={t.name for t in tools}
            return self
        async def astream(self,*_):
            raise AssertionError('no separate final-answer engine after a committed next step')
            yield
    monkeypatch.setattr(agent,'get_llm',lambda *a,**kw:Model())
    requests=[]
    async def choose(_model,messages,**kwargs):
        requests.append(messages)
        if len(requests)==1:
            call={'name':'goal_status','args':{},'id':'read'}
        else:
            assert len(requests)==2
            assert any('b_goal_react' in str(m.content) for m in messages if m.type=='tool')
            call={'name':'goal_finish','args':{'action':'continue','reason':'已确认当前进度','next_task':'继续核对启动结果'},'id':'next'}
        yield {'type':'__message__','message':AIMessage(content='',tool_calls=[call])}
    monkeypatch.setattr(agent,'_astream_message_with_thought',choose)
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',observe_chat)
    assert run(env).status=='completed' and len(requests)==2
    assert next_task_context(env.runtime,env.runtime.store.goal(env.goal['goal_id']))['instruction']=='继续核对启动结果'
