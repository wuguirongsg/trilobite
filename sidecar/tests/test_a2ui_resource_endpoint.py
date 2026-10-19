"""REQ-114：A2UI 数据绑定取数端点（`/a2ui/resource`）的判定与缓存。

这里守的是**端点与工具共用同一套边界**这件事：如果把 SSRF 判定、TTL 缓存
各写一份，两份必然漂移——而漂移的方向通常是其中一份被放宽。

出口形态的差异是刻意的：工具把结果 encode 成 JSON 字符串塞给模型，
端点回真实状态码让前端区分「被拒」与「取数为空」。所以断言分两组：
拒绝分支看状态码，成功分支看结构与缓存行为。
"""

from __future__ import annotations

import pytest

from tlb_agent.tools import datasource


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    """缓存必须落在临时目录：测试写真实数据根会污染用户环境。"""
    monkeypatch.setattr(datasource, "data_root", lambda: tmp_path)


@pytest.fixture
def fake_http(monkeypatch):
    calls: list[str] = []

    def _fake(url: str):
        calls.append(url)
        return {"current": {"temperature_2m": 26.1}, "call_index": len(calls)}

    monkeypatch.setattr(datasource, "_http_get_json", _fake)
    return calls


URL = "https://api.open-meteo.com/v1/forecast?latitude=22.54&longitude=114.06"


def test_success_returns_structure_not_encoded_string(fake_http):
    """端点回的是结构（前端直接渲染），不是给模型看的那段 JSON 字符串。"""
    status, payload = datasource.a2ui_resource_payload(URL)
    assert status == 200
    assert payload["data"]["current"]["temperature_2m"] == 26.1
    assert payload["source"]["host"] == "api.open-meteo.com"
    assert payload["fetched_at"]
    assert payload["cached"] is False
    assert fake_http == [URL]


def test_second_call_within_ttl_is_served_from_cache(fake_http):
    """同一 URL 在 TTL 内只打一次外部接口——卡片重复渲染不该产生重复请求。"""
    first_status, first = datasource.a2ui_resource_payload(URL)
    second_status, second = datasource.a2ui_resource_payload(URL)
    assert (first_status, second_status) == (200, 200)
    assert second["cached"] is True
    assert second["data"] == first["data"]
    # fetched_at 是**原始**抓取时刻，不是本次调用时刻
    assert second["fetched_at"] == first["fetched_at"]
    assert fake_http == [URL]


def test_empty_url_is_rejected():
    status, payload = datasource.a2ui_resource_payload("   ")
    assert status == 400
    assert "url" in payload["error"]


@pytest.mark.parametrize(
    "url,reason_fragment",
    [
        ("http://127.0.0.1:8080/data", "内网"),
        ("http://localhost/status", "本机/内网"),
        ("http://169.254.169.254/latest/meta-data", "内网"),
        ("http://10.0.0.5/x", "内网"),
        ("ftp://example.com/x.json", "http/https"),
    ],
)
def test_private_and_non_http_targets_are_rejected(url, reason_fragment, fake_http):
    """内网/回环/云 metadata 与非 http(s) 目标必须被拒，且**不会**真的发出请求。"""
    status, payload = datasource.a2ui_resource_payload(url)
    assert status == 400
    assert reason_fragment in payload["error"]
    assert fake_http == []


def test_upstream_failure_surfaces_as_readable_reason(monkeypatch):
    """上游失败回可读原因（502），而不是伪装成空数据让卡片显示成"没有值"。"""

    def _boom(url: str):
        raise ValueError("HTTP 503")

    monkeypatch.setattr(datasource, "_http_get_json", _boom)
    status, payload = datasource.a2ui_resource_payload(URL)
    assert status == 502
    assert "HTTP 503" in payload["error"]
    assert payload["source"]["host"] == "api.open-meteo.com"


def test_ttl_is_clamped_to_sane_range(fake_http):
    """调用方传 0 或超大值都被夹到既有区间，不能借此关掉缓存或把陈旧数据当实时。"""
    _, zero = datasource.a2ui_resource_payload(URL, ttl_seconds=0)
    assert zero["ttl_seconds"] == 0
    # ttl=0 时两次都打网络
    _, again = datasource.a2ui_resource_payload(URL, ttl_seconds=0)
    assert again["cached"] is False
    assert len(fake_http) == 2

    _, huge = datasource.a2ui_resource_payload(URL, ttl_seconds=10**9)
    assert huge["ttl_seconds"] == datasource.MAX_TTL
