"""REQ-114：`databinding` 类型的三态校验。

判据是**键集合精确匹配**：字面量 / {path} / {source, select}。
`{path, source}` 这种混合形态既说不清以谁为准，也会让前端与校验器各自猜，一律拒。
"""

from __future__ import annotations

import itertools

import pytest

from tlb_agent.a2ui.validator import apply_messages

CONV = "conv-databinding"
# 每个用例一个独立 surface id：同一个 surface 只能被 createSurface 一次，
# 复用 id 会让第二个用例撞上"已存在"而不是校验目标本身。
_seq = itertools.count(1)


def run(props: dict, component: str = "Stat") -> dict:
    """走真实应用路径（apply_messages）：校验、建树与提交语义都在里面。"""
    surface_id = f"s{next(_seq)}"
    messages = [
        {"createSurface": {"surfaceId": surface_id, "catalogId": "https://trilobite.app/catalogs/m3/v1"}},
        {
            "updateComponents": {
                "surfaceId": surface_id,
                "components": [
                    {"id": "root", "component": component, "props": props},
                ],
            }
        },
    ]
    return apply_messages(CONV, surface_id, messages, summary="数据绑定测试")


STAT_BASE = {"label": "北京气温"}


def test_literal_value_still_allowed():
    """旧快照（纯字面量）必须照旧通过——这是向后兼容的底线。"""
    result = run({**STAT_BASE, "value": "24℃"})
    assert result["ok"] is True, result


def test_local_path_binding_still_allowed():
    result = run({**STAT_BASE, "value": {"path": "/temp"}})
    assert result["ok"] is True, result


def test_remote_source_binding_allowed_without_select():
    result = run({**STAT_BASE, "value": {"source": "https://api.open-meteo.com/v1/forecast?latitude=1"}})
    assert result["ok"] is True, result


def test_remote_source_binding_allowed_with_select():
    result = run(
        {
            **STAT_BASE,
            "value": {
                "source": "https://api.open-meteo.com/v1/forecast?latitude=1",
                "select": "/current/temperature_2m",
            },
        }
    )
    assert result["ok"] is True, result


def test_mixed_local_and_remote_is_rejected():
    """半本地半远端：没有"谁优先"的答案，所以不允许它存在。"""
    result = run(
        {
            **STAT_BASE,
            "value": {"path": "/temp", "source": "https://api.open-meteo.com/x"},
        }
    )
    assert result["ok"] is False
    assert any("数据绑定只能" in issue["message"] for issue in result["errors"]), result["errors"]


@pytest.mark.parametrize(
    "source",
    [
        "http://127.0.0.1:8080/data",
        "http://localhost/status",
        "http://10.0.0.5/x",
        "ftp://example.com/x.json",
        "https://user:pw@example.com/x.json",
    ],
)
def test_unsafe_source_is_rejected_at_generation_time(source):
    """生成期就挡住内网与带凭据地址：这一层挡的是形态，运行期另有网段黑名单兜底。

    内网 IP / localhost 在生成期就能判定，不该等到前端点了才失败。
    """
    result = run({**STAT_BASE, "value": {"source": source}})
    assert result["ok"] is False
    joined = " ".join(issue["message"] for issue in result["errors"])
    assert "http/https" in joined, result["errors"]


def test_select_must_be_json_pointer():
    result = run(
        {
            **STAT_BASE,
            "value": {"source": "https://api.open-meteo.com/x", "select": "current/temp"},
        }
    )
    assert result["ok"] is False
    assert any("JSON Pointer" in issue["message"] for issue in result["errors"])


def test_select_depth_is_bounded():
    deep = "/" + "/".join(f"seg{i}" for i in range(8))
    result = run({**STAT_BASE, "value": {"source": "https://api.open-meteo.com/x", "select": deep}})
    assert result["ok"] is False
    assert any("最多" in issue["message"] for issue in result["errors"])


def test_text_accepts_remote_binding():
    result = run({"text": {"source": "https://example.com/data.json", "select": "/title"}}, component="Text")
    assert result["ok"] is True, result


def test_data_table_rows_accept_literal_table():
    """rows 的字面量形态照旧走二维表校验（列数/单元格长度上限不变）。"""
    result = run(
        {
            "columns": ["城市", "气温"],
            "rows": [["深圳", "26"], ["广州", "28"]],
        },
        component="DataTable",
    )
    assert result["ok"] is True, result


def test_data_table_rows_reject_oversized_literal_table():
    """放宽成 databinding 不等于取消上限：31 行仍然被拒。"""
    result = run(
        {
            "columns": ["城市", "气温"],
            "rows": [["深圳", "26"]] * 31,
        },
        component="DataTable",
    )
    assert result["ok"] is False
    assert any("最多 30 行" in issue["message"] for issue in result["errors"])


def test_data_table_rows_accept_remote_binding():
    result = run(
        {
            "columns": ["城市", "气温"],
            "rows": {"source": "https://example.com/data.json", "select": "/rows"},
        },
        component="DataTable",
    )
    assert result["ok"] is True, result


def test_prompt_block_advertises_new_binding_form():
    """提示词清单由契约生成：新形态必须出现在模型能看到的那份文本里。

    这条守的是 2026-10-01 那次实机教训的反面——契约里有的，提示词里也必须有。
    """
    from tlb_agent.a2ui.catalog import catalog_prompt_block

    block = catalog_prompt_block()
    assert "Text(text:str|{path}|{source,select}!" in block
    assert "Stat(value:str|{path}|{source,select}!" in block
