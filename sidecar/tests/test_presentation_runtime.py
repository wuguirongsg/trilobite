"""页面在自己的 action.run 里调用 api.changed() 不能中断这次操作。

历史故障：runtime.js 的 changed() 直接 abort(activeController)，而 activeController 就是
当前正在执行的那次 action，于是 await run() 之后 throwIfAborted() 抛出
「AbortError: signal is aborted without reason」，一次正常的落子/重置被判成失败，
语音侧只能拿到一条无信息的失败回执。
"""
import asyncio
import json
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("playwright.async_api")

from tlb_agent.presentations.schema import Draft, Manifest  # noqa: E402
from tlb_agent.presentations.service import PresentationService  # noqa: E402

HTML = """<!doctype html><html><head><meta charset="utf-8">
<script src="__presentation/runtime.js"></script></head><body>
<p>probe</p>
<script type="module">
const api = window.Presentation;
let n = 0;
api.register({
  serialize: () => ({ n }),
  restore: async value => { n = value.n; },
  actions: {
    add: { inputSchema: { type: 'object', properties: {}, additionalProperties: false },
           run: () => { n += 1; return { ok: true }; } },
    reset: { inputSchema: { type: 'object', properties: {}, additionalProperties: false },
             run: () => { n = 0; api.changed(); return { ok: true }; } }
  }
});
await api.ready({ summary: 'probe' });
</script></body></html>"""


def test_changed_inside_action_does_not_abort_the_operation():
    async def exercise():
        service = PresentationService(Path(tempfile.mkdtemp(prefix="presentation-runtime-")))
        draft = Draft(
            title="probe",
            manifest=Manifest(
                state_schema={"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]},
                initial_state={"n": 0}),
            files={"index.html": HTML},
            checks=[{"action": "add", "args": {}, "state": {"n": 1}},
                    {"action": "reset", "args": {}, "state": {"n": 0}},
                    {"action": "add", "args": {}, "state": {"n": 1}}])
        package = await service.prepare(draft)
        return await service.validate(package, draft.checks)

    result = asyncio.run(exercise())
    assert result["checks"] == 3
    assert result["console_errors"] == 0
    assert result["state_roundtrip"] is True
    assert json.loads(json.dumps(result["screenshots"])) == ["desktop.png", "compact.png"]
