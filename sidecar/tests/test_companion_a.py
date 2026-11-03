from __future__ import annotations

import asyncio

from tlb_agent.core import companion_a, companion_b, companion_messages, host_client
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
from tlb_agent.core.companion_a import CompanionAProcessor
from tlb_agent.core.companion_b import BDecision, CompanionBProcessor
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.models import ChatMessage, ChatRequest


def _setup(tmp_path, monkeypatch):
    store = CompanionMessageStore(tmp_path / "runs.db")
    supervisor = ChatRunSupervisor(store.db_path)
    monkeypatch.setattr(companion_messages, "get_companion_message_store", lambda: store)
    monkeypatch.setattr(companion_a, "get_chat_supervisor", lambda: supervisor)
    monkeypatch.setattr(companion_b, "get_chat_supervisor", lambda: supervisor)
    monkeypatch.setattr(host_client, "get_companion_project_scope", lambda _: {
        "binding": {"projectId": "project-1", "bindingVersion": 2}
    })

    async def prepare(req):
        req._run_llm_config = {"provider": "openai", "model": "test", "baseUrl": ""}
        return req._run_llm_config

    monkeypatch.setattr("tlb_agent.core.chat_run_supervisor.prepare_run_llm", prepare)
    a = CompanionAProcessor(store)
    b = CompanionBProcessor(store)
    async def run_b(_req):
        yield {"type": "token", "content": "B 已调查"}
        yield {"type": "done"}
    monkeypatch.setattr(companion_b, "observe_chat", run_b)
    monkeypatch.setattr(companion_a, "get_companion_a_processor", lambda: a)
    monkeypatch.setattr(companion_b, "get_companion_b_processor", lambda: b)
    return store, a, b


async def _until(predicate):
    for _ in range(100):
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("companion loop did not settle")


def test_revise_active_task_drains_old_lane_and_delivers_new_instruction_once(tmp_path, monkeypatch):
    from tlb_agent.core import chat_run_supervisor
    from tlb_agent.tools.companion_tasks import build_companion_task_tools
    async def exercise():
        chat_admission.reset()
        store, a, b = _setup(tmp_path, monkeypatch)
        supervisor = companion_a.get_chat_supervisor()
        monkeypatch.setattr(chat_run_supervisor, 'get_chat_supervisor', lambda: supervisor)
        entered = asyncio.Event()
        turns, accepted = [], []
        async def decide(req, trigger):
            if trigger['sender'] == 'user':
                return BDecision(action='message_a', objective='检查', success_signal='实测', message_a='旧指令')
            accepted.append(trigger['task_revision'])
            return BDecision(action='reply_user', reply_user='已核对新版结果')
        async def run_a(req):
            turns.append(req.messages[-1].content)
            if len(turns) == 1:
                entered.set()
                await asyncio.Event().wait()
            else:
                assert any('cancelled' in p for p in req.plugin_prompts)
                yield {'type': 'token', 'content': '新版结果'}
                yield {'type': 'done'}
        monkeypatch.setattr(b, 'decide', decide)
        monkeypatch.setattr(companion_a, 'observe_chat', run_a)
        store.append_user(conversation_id='companion:one', content='开始', idempotency_key='initial',
                          project_id='project-1', binding_version=2)
        b.kick('companion:one')
        await entered.wait()
        task = store.recent_tasks('companion:one')[0]
        revise = build_companion_task_tools('companion:one')[1]
        args = {'task_id': task['task_id'], 'expected_revision': task['revision'],
                'message': '只执行新指令，先核对上次结果', 'request_key': 'new-direction'}
        await revise.ainvoke(args)
        await _until(lambda: store.task_for_conversation('companion:one', task['task_id'])['status'] == 'completed')
        assert turns == ['旧指令', '只执行新指令，先核对上次结果']
        assert accepted == [2]
        await revise.ainvoke(args)  # Retry after completion is idempotent, no third A turn.
        await asyncio.sleep(.03)
        assert len(turns) == 2
        replies = store.a_replies_after('companion:one')
        assert [r['task_revision'] for r in replies] == [1, 2]
    asyncio.run(exercise())


def test_a_result_returns_to_b_and_user(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store, a, b = _setup(tmp_path, monkeypatch)
        seen = []

        async def decide(_req, trigger):
            seen.append(trigger["sender"])
            if trigger["sender"] == "user":
                return BDecision(action="both", reply_user="正在检查", objective="检查日志",
                                 success_signal="给出日志路径", message_a="请检查日志")
            return BDecision(action="reply_user", reply_user=f"A 报告：{trigger['content']}")

        async def run_a(req):
            assert req.origin == "inner_a"
            yield {"type": "auth_required", "request_id": "approved-1", "name": "read_file", "detail": "读取日志"}
            yield {"type": "tool_end", "name": "read_file", "output": "log.txt"}
            yield {"type": "token", "content": "日志路径 log.txt"}
            yield {"type": "done"}

        monkeypatch.setattr(b, "decide", decide)
        monkeypatch.setattr(companion_a, "observe_chat", run_a)
        store.append_user(conversation_id="companion:one", content="检查日志",
                          idempotency_key="user-1", project_id="project-1", binding_version=2)
        b.kick("companion:one")
        await _until(lambda: bool(store.recent_tasks("companion:one")) and
                     store.recent_tasks("companion:one")[0]["status"] == "completed")
        task = store.recent_tasks("companion:one")[0]
        exchange = store.messages_after("companion:one", thread_id=f"companion-task:{task['task_id']}")
        assert [(m["sender"], m["kind"]) for m in exchange] == [
            ("agent_b", "task"), ("agent_a", "result")
        ]
        assert seen == ["user", "agent_a"]
        user_messages = store.messages_after("companion:one", thread_id="companion:one:user-b")
        assert user_messages[-1]["content"]=="A 报告：日志路径 log.txt"
        assert exchange[-1]['content']=='日志路径 log.txt'
        run=companion_a.get_chat_supervisor().companion_runs('companion:one','a',task['task_id'])[0]
        assert any(e.get('type')=='tool_end' and e.get('output')=='log.txt'
                   for e in companion_a.get_chat_supervisor().events_after(run.run_id))
        assert store.unconsumed(thread_id=exchange[0]["thread_id"], recipient="agent_a") == []
        assert store.unconsumed(thread_id=exchange[0]["thread_id"], recipient="agent_b") == []

    asyncio.run(exercise())


def test_b_can_answer_user_while_a_react_is_running(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store, _a, b = _setup(tmp_path, monkeypatch)
        a_started = asyncio.Event()
        release_a = asyncio.Event()

        async def decide(_req, trigger):
            if trigger["sender"] == "agent_a":
                return BDecision(action="reply_user", reply_user="A 已完成")
            if trigger["content"] == "开始检查":
                return BDecision(action="both", reply_user="A 正在检查",
                                 objective="检查日志", success_signal="报告证据",
                                 message_a="检查日志")
            return BDecision(action="reply_user", reply_user="A 仍在执行，我先回答你的问题")

        async def run_a(_req):
            a_started.set()
            await release_a.wait()
            yield {"type": "token", "content": "检查完成"}
            yield {"type": "done"}

        monkeypatch.setattr(b, "decide", decide)
        monkeypatch.setattr(companion_a, "observe_chat", run_a)
        store.append_user(conversation_id="companion:one", content="开始检查",
                          idempotency_key="u1", project_id="project-1", binding_version=2)
        b.kick("companion:one")
        await asyncio.wait_for(a_started.wait(), timeout=2)
        task = store.recent_tasks("companion:one")[0]
        assert store.task_for_conversation("companion:one", task["task_id"])["status"] == "running"
        store.append_user(conversation_id="companion:one", content="现在进度？",
                          idempotency_key="u2", project_id="project-1", binding_version=2)
        b.kick("companion:one")
        await _until(lambda: any(
            "仍在执行" in m["content"] for m in store.messages_after(
                "companion:one", thread_id="companion:one:user-b"
            )
        ))
        assert store.task_for_conversation("companion:one", task["task_id"])["status"] == "running"
        release_a.set()
        await _until(lambda: store.task_for_conversation("companion:one", task["task_id"])["status"] == "completed")

    asyncio.run(exercise())


def test_pause_waits_for_current_a_turn_then_resume_wakes_b(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store, a, b = _setup(tmp_path, monkeypatch)
        entered = asyncio.Event()
        release = asyncio.Event()
        b_after_a = []

        async def decide(_req, trigger):
            if trigger["sender"] == "user":
                return BDecision(action="message_a", objective="检查", success_signal="有结果", message_a="检查")
            b_after_a.append(trigger["message_id"])
            return BDecision(action="reply_user", reply_user="已完成")

        async def run_a(_req):
            entered.set()
            await release.wait()
            yield {"type": "token", "content": "已检查"}
            yield {"type": "done"}

        monkeypatch.setattr(b, "decide", decide)
        monkeypatch.setattr(companion_a, "observe_chat", run_a)
        store.append_user(conversation_id="companion:one", content="做检查",
                          idempotency_key="user-1", project_id="project-1", binding_version=2)
        b.kick("companion:one")
        await entered.wait()
        task = store.recent_tasks("companion:one")[0]
        assert store.pause_task("companion:one", task["task_id"])["status"] == "pausing"
        release.set()
        await _until(lambda: store.task_for_conversation("companion:one", task["task_id"])["status"] == "paused")
        assert b_after_a == []
        resumed = store.resume_task("companion:one", task["task_id"])
        assert resumed["status"] == "waiting_for_b"
        b.kick("companion:one")
        await _until(lambda: store.task_for_conversation("companion:one", task["task_id"])["status"] == "completed")
        assert len(b_after_a) == 1

    asyncio.run(exercise())


def test_resume_uses_completed_run_ledger_without_reexecuting_a(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store, a, b = _setup(tmp_path, monkeypatch)
        store.create_task(task_id="task-1", conversation_id="companion:one", objective="检查",
                          success_signal="有结果", project_id="project-1", binding_version=2)
        trigger = store.append_agent(
            conversation_id="companion:one", task_id="task-1", channel="a_b",
            sender="agent_b", kind="task", content="检查", idempotency_key="b-task",
        )
        store.set_task_status("companion:one", "task-1", "running", allowed=("queued",))
        supervisor = companion_a.get_chat_supervisor()
        req = ChatRequest(messages=[ChatMessage(role="user", content="检查")],
                          session_id="companion:one", project_id="project-1",
                          turn_id=f"a:{trigger['message_id']}:r1")

        async def prior_run(_req):
            yield {"type": "token", "content": "已完成检查"}
            yield {"type": "done"}

        started = await supervisor.start_companion_lane(req, role="a", task_id="task-1", runner=prior_run)
        assert (await supervisor.wait_for_run(started.run.run_id)).status == "completed"
        a.recover_pending()
        assert store.task_for_conversation("companion:one", "task-1")["status"] == "interrupted"

        async def should_not_run(_req):
            raise AssertionError("completed A tool run must not execute again")
            yield {"type": "done"}

        async def decide(_req, _trigger):
            return BDecision(action="reply_user", reply_user="已完成检查")

        monkeypatch.setattr(companion_a, "observe_chat", should_not_run)
        monkeypatch.setattr(b, "decide", decide)
        assert store.resume_task("companion:one", "task-1")["status"] == "queued"
        a.kick("task-1")
        await _until(lambda: store.task_for_conversation("companion:one", "task-1")["status"] == "completed")
        messages = store.messages_after("companion:one", thread_id="companion-task:task-1")
        assert messages[-1]["content"] == "已完成检查"
        assert len(messages) == 2

    asyncio.run(exercise())


def test_b_and_a_can_continue_same_task_for_multiple_messages(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store, _a, b = _setup(tmp_path, monkeypatch)
        a_calls = []

        async def decide(_req, trigger):
            if trigger["sender"] == "user":
                return BDecision(action="message_a", objective="核对", success_signal="两项都有证据", message_a="先查第一项")
            if "第一项" in trigger["content"]:
                return BDecision(action="message_a", objective="核对", success_signal="两项都有证据", message_a="再查第二项")
            return BDecision(action="reply_user", reply_user="两项均已核对")

        async def run_a(req):
            a_calls.append(req.messages[-1].content)
            yield {"type": "token", "content": "第一项已核对" if len(a_calls) == 1 else "第二项已核对"}
            yield {"type": "done"}

        monkeypatch.setattr(b, "decide", decide)
        monkeypatch.setattr(companion_a, "observe_chat", run_a)
        store.append_user(conversation_id="companion:one", content="核对两项",
                          idempotency_key="user-1", project_id="project-1", binding_version=2)
        b.kick("companion:one")
        await _until(lambda: bool(store.recent_tasks("companion:one")) and
                     store.recent_tasks("companion:one")[0]["status"] == "completed")
        task = store.recent_tasks("companion:one")[0]
        assert store.count_a_turns(task["task_id"]) == 2
        assert len(a_calls) == 2
        exchange = store.messages_after("companion:one", thread_id=f"companion-task:{task['task_id']}")
        assert [item["sender"] for item in exchange] == ["agent_b", "agent_a", "agent_b", "agent_a"]

    asyncio.run(exercise())


def test_a_progress_and_question_wake_b_then_continue_same_task(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store, _a, b = _setup(tmp_path, monkeypatch)
        b_triggers = []
        a_inputs = []

        async def decide(_req, trigger):
            b_triggers.append((trigger["sender"], trigger["kind"]))
            if trigger["sender"] == "user":
                return BDecision(action="message_a", objective="检查两项", success_signal="两项都有证据",
                                 message_a="先检查第一项")
            if trigger["kind"] == "progress":
                return BDecision(action="message_a", objective="检查两项", success_signal="两项都有证据",
                                 message_a="继续检查第二项")
            if trigger["kind"] == "question":
                return BDecision(action="message_a", objective="检查两项", success_signal="两项都有证据",
                                 message_a="按方案甲继续")
            return BDecision(action="reply_user", reply_user="两项检查完成")

        async def run_a(req):
            a_inputs.append(req.messages[-1].content)
            reply = [
                '{"kind":"progress","message":"第一项已检查，有日志证据；第二项待检查。"}',
                '```json\n{"kind":"question","message":"第二项选方案甲还是乙？"}\n```',
                '{"kind":"result","message":"按方案甲完成第二项检查。"}',
            ][len(a_inputs) - 1]
            yield {"type": "token", "content": reply}
            yield {"type": "done"}

        monkeypatch.setattr(b, "decide", decide)
        monkeypatch.setattr(companion_a, "observe_chat", run_a)
        store.append_user(conversation_id="companion:one", content="检查两项",
                          idempotency_key="user-1", project_id="project-1", binding_version=2)
        b.kick("companion:one")
        await _until(lambda: bool(store.recent_tasks("companion:one")) and
                     store.recent_tasks("companion:one")[0]["status"] == "completed")

        task = store.recent_tasks("companion:one")[0]
        exchange = store.messages_after("companion:one", thread_id=f"companion-task:{task['task_id']}")
        assert [(m["sender"], m["kind"]) for m in exchange] == [
            ("agent_b", "task"), ("agent_a", "progress"),
            ("agent_b", "task"), ("agent_a", "question"),
            ("agent_b", "task"), ("agent_a", "result"),
        ]
        assert exchange[1]["content"].startswith("第一项已检查")
        assert exchange[3]["content"] == "第二项选方案甲还是乙？"
        assert a_inputs == ["先检查第一项", "继续检查第二项", "按方案甲继续"]
        assert b_triggers == [("user", "message"), ("agent_a", "progress"),
                              ("agent_a", "question"), ("agent_a", "result")]

    asyncio.run(exercise())


def test_a_question_waits_for_user_when_b_cannot_answer(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store, _a, b = _setup(tmp_path, monkeypatch)

        async def decide(_req, trigger):
            if trigger["sender"] == "user":
                return BDecision(action="message_a", objective="选择方案", success_signal="得到用户选择",
                                 message_a="询问需要的选择")
            return BDecision(action="reply_user", reply_user="请你决定方案甲或乙")

        async def run_a(_req):
            yield {"type": "token", "content": '{"kind":"question","message":"方案甲还是乙？"}'}
            yield {"type": "done"}

        monkeypatch.setattr(b, "decide", decide)
        monkeypatch.setattr(companion_a, "observe_chat", run_a)
        store.append_user(conversation_id="companion:one", content="选择方案",
                          idempotency_key="user-1", project_id="project-1", binding_version=2)
        b.kick("companion:one")
        await _until(lambda: bool(store.recent_tasks("companion:one")) and
                     store.recent_tasks("companion:one")[0]["status"] == "waiting_for_user")
        task = store.recent_tasks("companion:one")[0]
        assert store.count_a_turns(task["task_id"]) == 1
        assert store.messages_after("companion:one", thread_id="companion:one:user-b")[-1]["content"] == "请你决定方案甲或乙"

    asyncio.run(exercise())


def test_user_answer_resumes_the_same_a_task(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store, _a, b = _setup(tmp_path, monkeypatch)
        a_inputs = []

        async def decide(_req, trigger):
            if trigger["sender"] == "user" and trigger["content"] == "开始":
                return BDecision(action="message_a", objective="按用户选择执行",
                                 success_signal="完成所选方案", message_a="先确认方案")
            if trigger["kind"] == "question":
                return BDecision(action="reply_user", reply_user="请选择甲或乙")
            if trigger["sender"] == "user":
                task_id = store.recent_tasks("companion:one")[0]["task_id"]
                return BDecision(action="message_a", task_id=task_id,
                                 objective="按用户选择执行", success_signal="完成所选方案",
                                 message_a="用户选择甲，请按甲继续")
            return BDecision(action="reply_user", reply_user="已按甲完成")

        async def run_a(req):
            a_inputs.append(req.messages[-1].content)
            reply = ('{"kind":"question","message":"甲还是乙？"}' if len(a_inputs) == 1
                     else '{"kind":"result","message":"甲已完成"}')
            yield {"type": "token", "content": reply}
            yield {"type": "done"}

        monkeypatch.setattr(b, "decide", decide)
        monkeypatch.setattr(companion_a, "observe_chat", run_a)
        store.append_user(conversation_id="companion:one", content="开始", idempotency_key="user-1",
                          project_id="project-1", binding_version=2)
        b.kick("companion:one")
        await _until(lambda: bool(store.recent_tasks("companion:one")) and
                     store.recent_tasks("companion:one")[0]["status"] == "waiting_for_user")
        original = store.recent_tasks("companion:one")[0]["task_id"]
        assert store.pause_task("companion:one", original)["status"] == "paused"
        assert store.resume_task("companion:one", original)["status"] == "waiting_for_user"
        store.append_user(conversation_id="companion:one", content="选甲", idempotency_key="user-2",
                          project_id="project-1", binding_version=2)
        b.kick("companion:one")
        await _until(lambda: store.task_for_conversation("companion:one", original)["status"] == "completed")
        assert len(store.recent_tasks("companion:one")) == 1
        assert a_inputs == ["先确认方案", "用户选择甲，请按甲继续"]
        exchange = store.messages_after("companion:one", thread_id=f"companion-task:{original}")
        assert [(m["sender"], m["kind"]) for m in exchange] == [
            ("agent_b", "task"), ("agent_a", "question"),
            ("agent_b", "task"), ("agent_a", "result"),
        ]

    asyncio.run(exercise())
