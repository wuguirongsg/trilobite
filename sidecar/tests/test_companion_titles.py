import asyncio

from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core import companion_titles


def task(store):
    value = store.create_task(task_id='task', conversation_id='companion:b:test', objective='旧的只读对账标题',
        success_signal='真实证据', project_id=None, binding_version=None)
    store.append_agent(conversation_id=value['conversation_id'], task_id='task', channel='a_b', sender='agent_b',
        kind='task', content='实际任务：实现终端多行输入与粘贴\n保留现有布局。', idempotency_key='instruction')
    return value


async def settle():
    await asyncio.gather(*list(companion_titles._pending.values()))
    await asyncio.sleep(0)


def test_actual_instruction_generates_a_persisted_title_without_changing_contract(tmp_path, monkeypatch):
    store = CompanionMessageStore(tmp_path/'runs.db')
    value = task(store)
    calls = []
    async def generate(req):
        calls.append(req)
        assert '实际任务：实现终端多行输入与粘贴' in req.messages[0].content
        assert '旧的只读对账标题' not in req.messages[0].content
        return '终端多行输入与粘贴'
    monkeypatch.setattr('tlb_agent.agents.research_agent.generate_chat_title', generate)
    async def run():
        first = companion_titles.task_titles(store, [value])[0]
        assert not first['title_generated'] and '实际任务' in first['title']
        companion_titles.task_titles(store, [value])  # Concurrent polls do not duplicate model requests.
        await settle()
        restarted = CompanionMessageStore(store.db_path)
        saved = companion_titles.task_titles(restarted, [value])[0]
        assert saved['title'] == '终端多行输入与粘贴' and saved['title_generated']
        assert saved['objective'] == '旧的只读对账标题'
        store.append_agent(conversation_id=value['conversation_id'], task_id='task', channel='a_b', sender='agent_b',
            kind='task', content='继续', idempotency_key='followup')
        assert companion_titles.task_titles(store, [value])[0]['title'] == '终端多行输入与粘贴'
    asyncio.run(run())
    assert len(calls) == 1


def test_revision_during_generation_rejects_late_title_and_regenerates(tmp_path, monkeypatch):
    store = CompanionMessageStore(tmp_path/'runs.db')
    value = task(store)
    async def run():
        started, release = asyncio.Event(), asyncio.Event()
        calls = []
        async def generate(req):
            calls.append(req)
            started.set()
            await release.wait()
            return '旧标题' if len(calls) == 1 else '新的任务标题'
        monkeypatch.setattr('tlb_agent.agents.research_agent.generate_chat_title', generate)
        companion_titles.task_titles(store, [value])
        await started.wait()
        revised = store.revise_task(value['conversation_id'], 'task', 1, '改为修复会话数据根', 'revision-key')
        release.set()
        await settle()
        first = companion_titles.task_titles(store, [revised])[0]
        assert first['title'] != '旧标题' and not first['title_generated']
        await settle()
        assert companion_titles.task_titles(store, [revised])[0]['title'] == '新的任务标题'
        assert len(calls) == 2
    asyncio.run(run())


def test_title_failure_has_backoff_and_can_retry_without_failing_task(tmp_path, monkeypatch):
    store = CompanionMessageStore(tmp_path/'runs.db')
    value = task(store)
    calls = []
    async def generate(req):
        calls.append(req)
        if len(calls) == 1:
            raise RuntimeError('test provider unavailable')
        return '恢复后的标题'
    monkeypatch.setattr('tlb_agent.agents.research_agent.generate_chat_title', generate)
    async def run():
        companion_titles.task_titles(store, [value])
        await settle()
        result = companion_titles.task_titles(store, [value])[0]
        assert not result['title_generated'] and result['status'] == 'queued'
        assert not companion_titles._pending
        with store._connect() as conn:
            conn.execute('UPDATE companion_task_titles SET retry_after=0')
        companion_titles.task_titles(store, [value])
        await settle()
        assert companion_titles.task_titles(store, [value])[0]['title'] == '恢复后的标题'
    asyncio.run(run())
    assert len(calls) == 2
