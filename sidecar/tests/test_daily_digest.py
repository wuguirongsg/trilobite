"""每日归纳：惰性补跑、幂等、失败不推进水位（REQ-167）。"""

import asyncio
import json
from datetime import datetime

from tlb_agent.memory.core_store import CORE_BUDGETS, CoreMemoryStore
from tlb_agent.memory.daily_digest import EMPTY_DAY_TEXT, DailyDigestService


class _Msg:
    def __init__(self, content):
        self.content = content


class _LLM:
    def __init__(self, content):
        self.content = content
        self.calls = 0

    async def ainvoke(self, _messages):
        self.calls += 1
        return _Msg(self.content)


def _service(tmp_path, llm=None):
    core = CoreMemoryStore(tmp_path)
    factory = (lambda: llm) if llm is not None else (lambda: _LLM("## 重大决策\n- 无"))
    return DailyDigestService(tmp_path, core=core, llm_factory=factory), core


def _seed_conversation(tmp_path, day="2026-11-09", text="我们改成两层记忆", title="记忆改造"):
    directory = tmp_path / "conversations"
    directory.mkdir(exist_ok=True)
    (directory / "_index.json").write_text(
        json.dumps([{"id": "c1", "title": title}]), encoding="utf-8")
    stamp = int(datetime.fromisoformat(f"{day}T10:00:00").timestamp() * 1000)
    (directory / "c1.json").write_text(
        json.dumps({"messages": [{"role": "user", "content": text, "createdAt": stamp}]}),
        encoding="utf-8")


def test_pending_days_caps_at_three(tmp_path):
    service, _ = _service(tmp_path)
    now = datetime(2026, 11, 10, 9, 0)
    assert service.pending_days(now) == ["2026-11-07", "2026-11-08", "2026-11-09"]


def test_watermark_shrinks_pending(tmp_path):
    service, _ = _service(tmp_path)
    now = datetime(2026, 11, 10, 9, 0)
    service._advance("2026-11-09")
    assert service.pending_days(now) == []


def test_empty_day_is_legal_output(tmp_path):
    service, core = _service(tmp_path)
    result = asyncio.run(service.run(days=["2026-11-09"]))
    assert result["days"][0]["written"] is True
    assert core.read_day("2026-11-09").strip().endswith(EMPTY_DAY_TEXT)
    assert result["watermark"] == "2026-11-09"


def test_digest_written_and_idempotent(tmp_path):
    llm = _LLM("## 重大决策\n- 采用两层记忆结构")
    service, core = _service(tmp_path, llm)
    _seed_conversation(tmp_path)
    first = asyncio.run(service.run(days=["2026-11-09"]))
    assert first["days"][0]["mode"] == "llm"
    body = core.read_day("2026-11-09")
    assert "采用两层记忆结构" in body
    asyncio.run(service.run(days=["2026-11-09"]))
    assert core.read_day("2026-11-09") == body  # 同日重写内容一致


def test_llm_failure_does_not_advance_watermark(tmp_path):
    class Boom:
        async def ainvoke(self, _messages):
            raise RuntimeError("model down")

    service, core = _service(tmp_path, Boom())
    _seed_conversation(tmp_path, text="随便说点")
    result = asyncio.run(service.run(days=["2026-11-09"]))
    assert result["days"][0]["mode"] == "failed"
    assert result["watermark"] is None
    assert core.read_day("2026-11-09") is None


def test_promote_writes_core(tmp_path):
    llm = _LLM(
        "## 经验\n- 先跑测试\n\n"
        '```json\n{"promote": [{"kind": "memory", "text": "改动先跑回归"}]}\n```'
    )
    service, core = _service(tmp_path, llm)
    _seed_conversation(tmp_path, text="记住先跑回归")
    result = asyncio.run(service.run(days=["2026-11-09"]))
    assert result["days"][0]["promoted"] == 1
    assert "改动先跑回归" in core.read("memory")["text"]


def test_promote_skips_when_core_over_budget(tmp_path):
    service, core = _service(tmp_path)
    full = "x" * CORE_BUDGETS["memory"]
    core.write("memory", full)
    applied, skipped = service._promote([{"kind": "memory", "text": "新条目"}])
    assert applied == 0 and skipped == 1
    assert core.read("memory")["text"] == full


def test_parse_ignores_broken_json_block(tmp_path):
    service, _ = _service(tmp_path)
    markdown, promote = service._parse("## 经验\n- 一条\n\n```json\nnot json\n```")
    assert promote == []
    assert markdown.startswith("## 经验")
