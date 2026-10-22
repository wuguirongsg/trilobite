import json

import pytest

from tlb_agent.core.companion_a import _a_report


@pytest.mark.parametrize("prefix,fence", [("", False), ("已完成勘察。\n\n", False), ("说明。\n\n", True)])
def test_report_unwraps_final_envelope_without_losing_prose(prefix, fence):
    payload = json.dumps({"kind": "result", "message": "# 报告\n\n- 路径：`a.py`"}, ensure_ascii=False)
    narrative = prefix + (f"```json\n{payload}\n```" if fence else payload)
    kind, message = _a_report(narrative)
    assert kind == "result"
    expected = "\n\n".join(part for part in (prefix.strip(), "# 报告\n\n- 路径：`a.py`") if part)
    assert message == expected


def test_report_keeps_ordinary_json_and_nonfinal_examples():
    for text in ('{"result": "ordinary data"}', '{"kind":"result","message":"example"}\n请参考以上示例。'):
        assert _a_report(text) == ("result", text)
