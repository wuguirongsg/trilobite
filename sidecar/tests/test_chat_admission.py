import asyncio
import os

from tlb_agent.core.chat_admission import (
    ChatAdmissionController,
    is_local_provider,
    provider_limit,
)


def setup_function() -> None:
    os.environ.pop("TLB_CHAT_MAX_CONCURRENCY", None)


def test_provider_limits_default_by_locality():
    assert provider_limit("openai", "https://api.openai.com/v1") == 3
    assert provider_limit("ollama", "") == 1
    assert provider_limit("openai", "http://127.0.0.1:1234/v1") == 1
    assert is_local_provider("openai", "http://localhost:1234/v1") is True


def test_env_override_sets_global_limit():
    os.environ["TLB_CHAT_MAX_CONCURRENCY"] = "5"
    try:
        assert provider_limit("ollama", "") == 5
        assert provider_limit("openai", "") == 5
    finally:
        os.environ.pop("TLB_CHAT_MAX_CONCURRENCY", None)


def test_cloud_provider_admits_three_then_queues():
    async def exercise() -> None:
        controller = ChatAdmissionController()
        for index in range(3):
            result = await controller.reserve(
                run_id=f"r{index}",
                conversation_id=f"c{index}",
                turn_id=f"t{index}",
                provider="openai",
                base_url="",
            )
            assert result.status == "admitted"
        queued = await controller.reserve(
            run_id="r3",
            conversation_id="c3",
            turn_id="t3",
            provider="openai",
            base_url="",
        )
        assert queued.status == "queued"
        assert queued.position == 1

    asyncio.run(exercise())


def test_same_conversation_second_turn_is_busy_until_release():
    async def exercise() -> None:
        controller = ChatAdmissionController()
        first = await controller.reserve(
            run_id="r1", conversation_id="conv", turn_id="t1", provider="openai", base_url=""
        )
        assert first.status == "admitted"
        second = await controller.reserve(
            run_id="r2", conversation_id="conv", turn_id="t2", provider="openai", base_url=""
        )
        assert second.status == "busy"
        await controller.release("r1")
        third = await controller.reserve(
            run_id="r3", conversation_id="conv", turn_id="t3", provider="openai", base_url=""
        )
        assert third.status == "admitted"
        await controller.release("r3")

    asyncio.run(exercise())


def test_duplicate_turn_is_idempotent_before_and_after_completion():
    async def exercise() -> None:
        controller = ChatAdmissionController()
        first = await controller.reserve(
            run_id="r1", conversation_id="conv", turn_id="t1", provider="openai", base_url=""
        )
        assert first.status == "admitted"
        duplicate = await controller.reserve(
            run_id="r2", conversation_id="conv", turn_id="t1", provider="openai", base_url=""
        )
        assert duplicate.status == "duplicate"
        assert duplicate.duplicate_of == "r1"
        assert duplicate.duplicate_status == "running"
        await controller.release("r1")
        retry = await controller.reserve(
            run_id="r3", conversation_id="conv", turn_id="t1", provider="openai", base_url=""
        )
        assert retry.status == "duplicate"
        assert retry.duplicate_status == "completed"

    asyncio.run(exercise())


def test_local_provider_queues_then_promotes_on_release():
    async def exercise() -> None:
        controller = ChatAdmissionController()
        admitted = await controller.reserve(
            run_id="r1",
            conversation_id="c1",
            turn_id="t1",
            provider="ollama",
            base_url="http://127.0.0.1:11434",
        )
        assert admitted.status == "admitted"
        queued = await controller.reserve(
            run_id="r2",
            conversation_id="c2",
            turn_id="t2",
            provider="ollama",
            base_url="http://127.0.0.1:11434",
        )
        assert queued.status == "queued"

        promoted = asyncio.Event()

        async def wait_for_slot() -> None:
            await controller.acquire("r2")
            promoted.set()

        task = asyncio.create_task(wait_for_slot())
        await asyncio.sleep(0.01)
        assert not promoted.is_set()

        await controller.release("r1")
        await asyncio.wait_for(promoted.wait(), timeout=1)
        assert controller.snapshot()[0]["status"] == "running"

        await controller.release("r2")
        assert controller.snapshot() == []
        await task

    asyncio.run(exercise())
