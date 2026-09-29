import asyncio
import os

import pytest
from langchain_core.messages import HumanMessage

from tlb_agent.core.inference import InferenceOptions
from tlb_agent.core.llm import _build_chat_model
from tlb_agent.core.reasoning import reasoning_text_from_chunk


@pytest.mark.skipif(
    not os.environ.get("TLB_OPENCODE_API_KEY"),
    reason="set TLB_OPENCODE_API_KEY to run the opt-in OpenCode reasoning smoke",
)
def test_live_opencode_deepseek_streams_reasoning():
    model = _build_chat_model(
        "opencode",
        "deepseek-v4.1-flash",
        os.environ["TLB_OPENCODE_API_KEY"],
        "https://opencode.ai/zen/go/v1",
        InferenceOptions(reasoning_effort="high"),
        session_id="trilobite-reasoning-live-smoke",
    )

    async def collect():
        reasoning: list[str] = []
        async for chunk in model.astream(
            [HumanMessage(content="Return the sum of 17 and 25. Think briefly.")]
        ):
            delta = reasoning_text_from_chunk(chunk)
            if delta:
                reasoning.append(delta)
        return "".join(reasoning)

    assert asyncio.run(collect()).strip()

