import asyncio

from tlb_agent.agents import research_agent
from tlb_agent.core.models import ChatMessage


def _tool_names(tools: list) -> set[str]:
    return {tool.name for tool in tools}


def test_light_tools_never_include_z3():
    """light 档不再装配求解包：命中 logic 时由系统提示给出降级说明（REQ-T2）。"""
    without_logic = _tool_names(research_agent._build_light_tools())
    with_logic = _tool_names(
        research_agent._build_light_tools(loaded_pack_ids={"logic"})
    )

    for names in (without_logic, with_logic):
        for excluded in ("solve_with_z3", "start_z3_job", "check_job", "kill_job"):
            assert excluded not in names


def test_request_start_preloads_logic_by_model_tier():
    prompt = "三个人分别只能参加一个会议，甲不能和乙同场，怎么安排？"

    assert research_agent._preloaded_pack_ids_for_tier(prompt, "full") == {"logic"}
    # light 档不再预加载 logic：装配器已不提供 Z3，预加载只会让 pack 状态与实际
    # 工具面不一致（REQ-T2）。
    assert research_agent._preloaded_pack_ids_for_tier(prompt, "light") == set()
    assert research_agent._preloaded_pack_ids_for_tier(prompt, "tiny") == set()
    assert research_agent._preloaded_pack_ids_for_tier(
        "比较两个产品方案的优缺点",
        "full",
    ) == set()
    assert "logic" in research_agent._preloaded_pack_ids_for_tier(
        "查询数据库和论文，再用 Z3 证明约束是否可满足",
        "full",
    )


def test_short_referential_follow_up_reuses_prior_constraints_for_routing():
    messages = [
        ChatMessage(
            role="user",
            content="甲必须参加一号会议，乙不能和甲同场，每个人只能参加一个会议。",
        ),
        ChatMessage(role="assistant", content="我已经记下这些条件。"),
        ChatMessage(role="user", content="那么这些条件有没有矛盾？"),
    ]
    routing_text = research_agent._tool_routing_text(messages)

    assert "甲必须参加" in routing_text
    assert research_agent._preloaded_pack_ids_for_tier(
        routing_text,
        "full",
    ) == {"logic"}


def test_unrelated_follow_up_does_not_reuse_stale_logic_context():
    messages = [
        ChatMessage(role="user", content="甲不能和乙同场，如何安排？"),
        ChatMessage(role="assistant", content="可以用约束求解。"),
        ChatMessage(role="user", content="比较两个产品方案的优缺点"),
    ]

    assert research_agent._tool_routing_text(messages) == "比较两个产品方案的优缺点"


def test_logic_pack_preloads_enabled_method_skill():
    prompts, loaded_ids = research_agent._ensure_pack_skill_prompts(
        {"logic"},
        ["logic-reasoning"],
        "/tmp/vault",
        [],
        set(),
    )

    assert loaded_ids == {"logic-reasoning"}
    assert prompts and "Z3 逻辑推理能力" in prompts[0]


def test_tiny_tools_never_include_z3():
    names = _tool_names(research_agent._build_tiny_tools())
    assert "solve_with_z3" not in names
    assert "start_z3_job" not in names


def test_logic_guidance_is_injected_by_tool_pack_not_base_prompt():
    logic_guidance = "\n".join(research_agent.pack_prompt_sections(["logic"]))

    assert "solve_with_z3" in logic_guidance
    assert "Z3 逻辑推理" not in research_agent._SYSTEM_PROMPT
    # 工具包目录为当前实际注册项（graph 包已在 tlb 重构中移除）。
    description = research_agent.load_tool_pack.description
    for pack_id in ("academic", "media", "database", "logic", "operations_research", "game_theory"):
        assert pack_id in description
    assert "graph" not in description


def test_request_tool_pack_state_is_isolated_between_concurrent_tasks():
    async def worker(pack_id: str, skill_id: str) -> tuple[set[str], set[str]]:
        research_agent._set_request_tool_state(
            vault_path="/tmp/vault",
            tier="full",
        )
        research_agent._skill_state()["loaded_ids"].add(skill_id)
        await asyncio.sleep(0)
        await research_agent.load_tool_pack.ainvoke({"pack_id": pack_id})
        await asyncio.sleep(0)
        return (
            set(research_agent._pack_state()["loaded_ids"]),
            set(research_agent._skill_state()["loaded_ids"]),
        )

    async def scenario() -> tuple[tuple[set[str], set[str]], tuple[set[str], set[str]]]:
        logic_state, media_state = await asyncio.gather(
            worker("logic", "logic-reasoning"),
            worker("media", "data-analysis"),
        )
        return logic_state, media_state

    logic_state, media_state = asyncio.run(scenario())
    assert logic_state == ({"logic"}, {"logic-reasoning"})
    assert media_state == ({"media"}, {"data-analysis"})
