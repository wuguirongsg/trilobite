"""REQ-107 / REQ-108：通用数据源查询的缓存、来源回填与 SSRF 边界。

这组测试钉的是四件"模型靠自觉做不到、必须由代码保证"的事：
同一 URL 在 TTL 内只打一次外部接口、来源与查询时刻被回填、
内网地址被拒、非 JSON 明确报错而不是被当成数据喂给模型。
"""

from __future__ import annotations

import json
import socket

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
        return {"temperature_2m": 25.6, "call_index": len(calls)}

    monkeypatch.setattr(datasource, "_http_get_json", _fake)
    return calls


def _call(url: str, ttl: int = datasource.DEFAULT_TTL) -> dict:
    raw = datasource.fetch_json.invoke({"url": url, "ttl_seconds": ttl})
    return json.loads(raw)


URL = "https://api.open-meteo.com/v1/forecast?latitude=22.54&longitude=114.06"


def test_first_call_hits_network_and_records_source(fake_http):
    payload = _call(URL)
    assert payload["cached"] is False
    assert payload["source"]["host"] == "api.open-meteo.com"
    assert payload["fetched_at"]
    assert payload["data"]["temperature_2m"] == 25.6
    assert fake_http == [URL]


def test_same_url_within_ttl_returns_identical_data_without_refetch(fake_http):
    """AC1：同一问题重复查询结果一致，且不重复打外部接口。"""
    first = _call(URL)
    second = _call(URL)

    assert len(fake_http) == 1, "TTL 内不应再次请求外部接口"
    assert second["cached"] is True
    assert second["data"] == first["data"]
    # fetched_at 是原始抓取时刻，不是本次调用时刻——否则卡片会谎报"刚查的"。
    assert second["fetched_at"] == first["fetched_at"]


def test_ttl_zero_disables_cache(fake_http):
    _call(URL, ttl=0)
    _call(URL, ttl=0)
    assert len(fake_http) == 2


def test_expired_cache_is_refetched(fake_http, monkeypatch):
    _call(URL, ttl=60)
    # 把缓存时间往前拨 120 秒，模拟过期。
    path = datasource._cache_path(URL)
    payload = json.loads(path.read_text("utf-8"))
    payload["fetched_at"] -= 120
    path.write_text(json.dumps(payload), "utf-8")

    refreshed = _call(URL, ttl=60)
    assert refreshed["cached"] is False
    assert len(fake_http) == 2


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1:8080/secret",
        "http://localhost/api",
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "ftp://example.com/x",
        "",
    ],
)
def test_unsafe_urls_rejected_without_network(bad_url, fake_http):
    payload = _call(bad_url)
    assert "error" in payload
    assert fake_http == []


def test_non_json_response_reports_error(monkeypatch):
    def _boom(url: str):
        raise ValueError("响应不是 JSON；若目标是网页正文，请改用 fetch_webpage")

    monkeypatch.setattr(datasource, "_http_get_json", _boom)
    payload = _call(URL)
    assert "error" in payload
    assert "fetch_webpage" in payload["error"]


def test_ttl_is_clamped_to_max(fake_http):
    payload = _call(URL, ttl=999999)
    assert payload["ttl_seconds"] == datasource.MAX_TTL



def test_fake_ip_proxy_resolution_is_allowed(monkeypatch, fake_http):
    """TUN 模式代理把公网域名解析到 198.18.0.0/15；拦了就等于禁用全部联网查询。

    这条是真实环境踩出来的：本机代理让 api.open-meteo.com 解析到 198.18.2.200，
    而该网段在 Python 里 is_private=True。
    """
    def _fake_getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.2.200", 0))]

    monkeypatch.setattr(datasource.socket, "getaddrinfo", _fake_getaddrinfo)
    payload = _call("https://api.open-meteo.com/v1/forecast?latitude=22.54")
    assert "error" not in payload
    assert payload["source"]["host"] == "api.open-meteo.com"


def test_private_lan_resolution_still_blocked(monkeypatch, fake_http):
    """放行 fake-IP 不等于放行内网：解析到 RFC1918 仍要拒。"""
    def _fake_getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 0))]

    monkeypatch.setattr(datasource.socket, "getaddrinfo", _fake_getaddrinfo)
    payload = _call("https://internal.example.com/api")
    assert "error" in payload
    assert fake_http == []
