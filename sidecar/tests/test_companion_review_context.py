"""Historical review audit/source compatibility. Live ReAct is covered in test_companion_shared_react."""
import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from tlb_agent.core import companion_goal_runtime, host_client
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunRecord, ChatRunSupervisor
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goal_runtime import GoalCycleDecision
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_procedures import DEFAULT_PROCEDURE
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


def old_receipt(env):
    rid='old-proof'
    env.supervisor._store.create_run(ChatRunRecord(rid,env.cid,'old','completed',time.time()-10,
        lane_kind='companion_b',lane_id=env.cid))
    env.supervisor._store.append_event(rid,{'type':'tool_end','name':'read_file','ok':True,
        'output':'RAW_TOOL_SENTINEL'+'x'*13000+'END_OF_ORIGINAL'})
    with env.runtime.store.connect() as conn:
        conn.execute('INSERT INTO companion_goal_runs VALUES (?,?,?,NULL)',(rid,env.goal['goal_id'],env.goal['phase_id']))
    return f'goal-run:{rid}:tool:1'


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
