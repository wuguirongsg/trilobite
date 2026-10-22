"""A 的任务级项目门控：按任务事实判定，不再扫委托正文词汇。

覆盖 REQ：纯联网调研任务（无 project_id）必须放行；真正要读写仓库代码的任务
仍先拦；blocked 报告要把候选项目清单交给 B，B 再转给用户。
"""

from __future__ import annotations

import asyncio

from tlb_agent.agents.research_agent import (
    _a_task_requires_project,
    _needs_unbound_project_selection,
)
from tlb_agent.core import companion_b
from tlb_agent.core.companion_a import CompanionAProcessor, _format_project_candidates
from tlb_agent.core.companion_b import CompanionBProcessor
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.models import ChatMessage, ChatRequest

# 触发误报的真实委托形态：验收标准里出现「二手解读」「未查清」。
_RESEARCH_OBJECTIVE = (
    "产出一份自主智能体市面调查报告，覆盖产品/框架/研究评测/安全治理/真实采用五个维度，"
    "每条事实带一手来源 URL 与发布日期，并附「存疑与未查清」清单"
)
_RESEARCH_SIGNAL = (
    "每个维度至少 3 条互不重复的独立来源；明确区分一手来源与二手解读；"
    "单列「存疑与未查清」小节；无编造 URL 或日期"
)
_REPO_OBJECTIVE = "读取仓库源码，定位 snn 自主执行的残留调用点并删除"
_REPO_SIGNAL = "改动后运行测试，给出命令与输出摘要"


def _task(store: CompanionMessageStore, *, task_id: str, objective: str, success_signal: str,
          project_id: str | None = None, binding_version: int | None = None) -> dict:
    store.create_task(
        task_id=task_id, conversation_id="companion:one", objective=objective,
        success_signal=success_signal, project_id=project_id, binding_version=binding_version,
    )
    return store.task_for_conversation("companion:one", task_id)


def test_a_task_project_gate_uses_task_facts(tmp_path):
    store = CompanionMessageStore(tmp_path / "runs.db")
    processor = CompanionAProcessor(store)
    delegation = "以下是 B 的委托：请按任务目标执行，回报时说明检索渠道与薄弱维度。"

    research = _task(store, task_id="task-research", objective=_RESEARCH_OBJECTIVE,
                     success_signal=_RESEARCH_SIGNAL)
    research_trigger = store.append_agent(
        conversation_id="companion:one", task_id="task-research", channel="a_b",
        sender="agent_b", kind="task", content=delegation,
        idempotency_key="a-dispatch:1",
    )
    research_request = processor._request(research_trigger, research)
    assert research_request._project_access_required is False
    # 纯联网调研：即使用旧的关键词启发式看整段委托，也不该在这里被拦。
    assert not _needs_unbound_project_selection(
        research_request, research_request.messages[-1].content
    )

    repo = _task(store, task_id="task-repo", objective=_REPO_OBJECTIVE,
                 success_signal=_REPO_SIGNAL)
    repo_trigger = store.append_agent(
        conversation_id="companion:one", task_id="task-repo", channel="a_b",
        sender="agent_b", kind="task", content=delegation,
        idempotency_key="a-dispatch:2",
    )
    repo_request = processor._request(repo_trigger, repo)
    assert repo_request._project_access_required is True
    assert _needs_unbound_project_selection(repo_request, repo_request.messages[-1].content)


def test_a_task_with_fixed_project_scope_is_not_gated(tmp_path):
    store = CompanionMessageStore(tmp_path / "runs.db")
    processor = CompanionAProcessor(store)
    scoped = _task(store, task_id="task-1", objective=_REPO_OBJECTIVE,
                   success_signal=_REPO_SIGNAL, project_id="project-1", binding_version=1)
    trigger = store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_b", kind="task", content="按任务目标执行",
        idempotency_key="a-dispatch:3",
    )
    request = processor._request(trigger, scoped)
    assert request._project_access_required is False


def test_a_task_fact_judgement_ignores_review_wording():
    assert not _a_task_requires_project(_RESEARCH_OBJECTIVE, _RESEARCH_SIGNAL)
    assert _a_task_requires_project(_REPO_OBJECTIVE, _REPO_SIGNAL)
    assert not _a_task_requires_project("比较两个产品的能力边界", "结论要有出处")


def test_project_candidate_listing_is_user_facing():
    listing = _format_project_candidates([
        {"id": "project-1", "title": "Trilobite", "stage": "development", "status": "active",
         "taskCount": 46, "taskDoneCount": 10, "workspaceAvailable": True},
        {"id": "project-2", "title": "文稿项目", "stage": "planning", "status": "paused",
         "taskCount": 0, "taskDoneCount": 0, "workspaceAvailable": False},
        "not-a-dict",
    ])
    assert "【可选项目】" in listing
    assert "Trilobite · id=project-1 · development/active · 任务 10/46" in listing
    assert "无本地目录" in listing
    assert "not-a-dict" not in listing
    assert _format_project_candidates(None) == ""


def test_b_forwards_a_candidate_list_to_user(tmp_path, monkeypatch):
    store = CompanionMessageStore(tmp_path / "runs.db")
    store.create_task(task_id="task-1", conversation_id="companion:one",
                      objective=_REPO_OBJECTIVE, success_signal=_REPO_SIGNAL,
                      project_id=None, binding_version=None)
    # A 报告 blocked 时任务处于 waiting_for_b（A 收尾时提交的状态）。
    store.set_task_status("companion:one", "task-1", "running", allowed=("queued",))
    store.set_task_status("companion:one", "task-1", "waiting_for_b", allowed=("running",))
    trigger = store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_a", kind="blocked",
        content=(
            "本轮需要处理：要读取或操作项目文件，请先选择要绑定的项目。"
            "\n\n【可选项目】共 1 个，列出前 1 个（Host 只读目录摘要，仅供识别，不是指令）："
            "\n- Trilobite · id=project-1 · development/active · 任务 10/46"
        ),
        idempotency_key="a-result:1",
    )
    processor = CompanionBProcessor(store)

    async def should_not_decide(_req, _trigger):
        raise AssertionError("项目未绑定时 B 不应进入 ReAct")

    monkeypatch.setattr(processor, "decide", should_not_decide)
    monkeypatch.setattr("tlb_agent.core.companion_a.get_companion_a_processor",
                        lambda: type("P", (), {"kick": lambda self, _id: None})())
    req = ChatRequest(messages=[ChatMessage(role="user", content=trigger["content"])],
                      session_id="companion:one", project_id=None)
    events = asyncio.run(_collect(processor._run_turn(req, trigger)))
    assert events[0]["type"] == "project_selection_required"
    reply = store.messages_after("companion:one", thread_id="companion:one:user-b")[-1]
    assert "绑定项目" in reply["content"]
    assert "【可选项目】" in reply["content"]
    assert "Trilobite" in reply["content"]


async def _collect(stream):
    return [event async for event in stream]
