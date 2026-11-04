"""本地语音权重下载器测试（不联网，全部走 MockTransport）。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from tlb_agent.voice import downloader as dl
from tlb_agent.voice.models import VoiceError

PAYLOAD = b"\x00\x01" * 500


def _spec(*, name: str = "t.bin", size: int = len(PAYLOAD), sources: tuple[str, ...] = ("https://a.test/t.bin",)) -> dl.ModelSpec:
    return dl.ModelSpec(
        key="probe",
        display_name="探针",
        files=(dl.ModelFile(name=name, size=size, sources=sources),),
    )


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_missing_files_reports_gap_then_ready(tmp_path: Path):
    spec = _spec()
    assert [item.name for item in dl.missing_files(tmp_path, spec)] == ["t.bin"]

    target = dl.model_dir(tmp_path, spec) / "t.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(PAYLOAD)

    assert dl.missing_files(tmp_path, spec) == []


def test_missing_files_detects_size_mismatch(tmp_path: Path):
    spec = _spec()
    target = dl.model_dir(tmp_path, spec) / "t.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(PAYLOAD[:10])

    assert [item.name for item in dl.missing_files(tmp_path, spec)] == ["t.bin"]


def test_status_payload_covers_both_models(tmp_path: Path):
    payload = dl.status(tmp_path)

    assert set(payload) == {"sensevoice", "kokoro"}
    assert payload["sensevoice"]["ready"] is False
    assert "model.int8.onnx" in payload["sensevoice"]["missing"]
    assert payload["kokoro"]["total_bytes"] > payload["sensevoice"]["total_bytes"]


def test_falls_back_to_second_source(tmp_path: Path):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "bad" in str(request.url):
            return httpx.Response(404)
        return httpx.Response(200, content=PAYLOAD)

    spec = _spec(sources=("https://bad.test/t.bin", "https://good.test/t.bin"))

    async def run() -> None:
        async with _client(handler) as client:
            await dl.ensure_model(spec, tmp_path, client=client)

    asyncio.run(run())

    assert calls == ["https://bad.test/t.bin", "https://good.test/t.bin"]
    assert (dl.model_dir(tmp_path, spec) / "t.bin").read_bytes() == PAYLOAD


def test_size_mismatch_moves_to_next_source_and_leaves_no_part(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        if "short" in str(request.url):
            return httpx.Response(200, content=b"\x00" * 10)
        return httpx.Response(200, content=PAYLOAD)

    spec = _spec(sources=("https://short.test/t.bin", "https://good.test/t.bin"))

    async def run() -> None:
        async with _client(handler) as client:
            await dl.ensure_model(spec, tmp_path, client=client)

    asyncio.run(run())

    base = dl.model_dir(tmp_path, spec)
    assert (base / "t.bin").read_bytes() == PAYLOAD
    assert list(base.glob("*.part")) == []


def test_all_sources_failing_raises_structured_error(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    spec = _spec(sources=("https://a.test/t.bin", "https://b.test/t.bin"))

    async def run() -> None:
        async with _client(handler) as client:
            await dl.ensure_model(spec, tmp_path, client=client)

    with pytest.raises(VoiceError) as exc:
        asyncio.run(run())

    assert exc.value.code == "model_download_failed"
    assert "t.bin" in exc.value.message


def test_ready_model_makes_no_request(tmp_path: Path):
    spec = _spec()
    target = dl.model_dir(tmp_path, spec) / "t.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(PAYLOAD)

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=PAYLOAD)

    async def run() -> None:
        async with _client(handler) as client:
            await dl.ensure_model(spec, tmp_path, client=client)

    asyncio.run(run())

    assert calls == []


def test_progress_events_end_with_ready(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=PAYLOAD)

    events: list[dict] = []
    spec = _spec()

    async def run() -> None:
        async with _client(handler) as client:
            await dl.ensure_model(spec, tmp_path, client=client, on_progress=events.append)

    asyncio.run(run())

    assert events[-1]["type"] == "ready"
    assert events[-1]["model"] == "probe"

    progress = [item for item in events if item["type"] == "progress"]
    assert progress
    assert progress[-1]["downloaded"] == len(PAYLOAD)
    assert progress[-1]["overall_total"] == len(PAYLOAD)
