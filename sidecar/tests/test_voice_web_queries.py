import asyncio
import json

import pytest

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import read_tools
from tlb_agent.voice.models import VoiceError
from tlb_agent.voice.query_worker import perform
from tlb_agent.voice.web_queries import read_web


@pytest.fixture
def public_dns(monkeypatch):
    from tlb_agent.tools import datasource
    monkeypatch.setattr(datasource.socket, "getaddrinfo", lambda *_: [(2, 1, 6, "", ("93.184.215.14", 443))])


def test_only_three_selected_readers_are_exposed_and_arguments_remain_strict():
    names = {t["function"]["name"] for t in read_tools.tool_schemas()}
    assert names >= {"fetch_webpage", "playwright_browse", "fetch_json"}
    assert not names & {"fetch_article_previews", "playwright_interact"}
    # 浏览器窗口工具属于按需包：不进核心只读集，加载 browser 包后才露给语音模型。
    core = {t["function"]["name"] for t in read_tools.tool_schemas(names=read_tools.VOICE_CORE_TOOLS)}
    assert not core & {"browser_observe", "browser_act", "browser_tabs"}
    assert read_tools.VOICE_TOOL_PACKS["browser"][1] == {"browser_observe", "browser_act", "browser_tabs"}
    for name, args in [("playwright_browse", {"url": "https://example.com", "actions": [{"type": "click"}]}),
                       ("fetch_json", {"url": "https://example.com", "ttl_seconds": "0"}),
                       ("fetch_json", {"url": "https://example.com", "ttl_seconds": 3601})]:
        with pytest.raises(ValueError):
            read_tools.ARGUMENTS[name].model_validate(args)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://localhost/", "http://127.0.0.1/", "http://10.0.0.1/",
                                 "http://[::1]/", "https://user:secret@example.com", "https://example.com:invalid"])
def test_invalid_or_private_targets_rejected_before_existing_reader_runs(url):
    with pytest.raises(ValueError, match="invalid_public_url|public_url_required"):
        read_web("fetch_webpage", {"url": url, "use_stealth": False})


@pytest.mark.parametrize("name,module,expected", [
    ("fetch_webpage", "crawler", {"use_stealth": False}),
    ("playwright_browse", "browser", {"wait_for_selector": "#forecast"}),
])
def test_existing_readers_reused_without_workspace_and_keep_source_and_timestamp(public_dns, monkeypatch, name, module, expected):
    import importlib
    tool = getattr(importlib.import_module(f"tlb_agent.tools.{module}"), name)
    calls = []
    def reader(**kwargs):
        calls.append(kwargs)
        return "真实详情：城市天气和日期。"
    monkeypatch.setattr(tool, "func", reader)
    result = perform(name, {"url": "https://example.com/detail", **expected}, None)
    assert calls == [{"url": "https://example.com/detail", **expected}]
    assert result["source"]["host"] == "example.com" and result["fetched_at"]
    assert result["content"] == "真实详情：城市天气和日期。" and not result["truncated"]


def test_json_reuses_cache_and_original_fetch_time_and_keeps_large_results_valid(public_dns, monkeypatch):
    from tlb_agent.tools import datasource
    fixture = {"source": {"url": "https://example.com/data", "host": "example.com"},
               "fetched_at": "2026-10-29T08:00:00+08:00", "cached": True, "age_seconds": 42,
               "ttl_seconds": 600, "data": {"city": "上海", "temp": 20}}
    calls = []
    def reader(**kwargs):
        calls.append(kwargs)
        return json.dumps(fixture, ensure_ascii=False)
    monkeypatch.setattr(datasource.fetch_json, "func", reader)
    result = read_web("fetch_json", {"url": "https://example.com/data", "ttl_seconds": 600})
    assert calls == [{"url": "https://example.com/data", "ttl_seconds": 600}]
    assert result == {**fixture, "truncated": False}
    fixture["data"] = {"big": '\\"中文' * 10000}
    result = read_web("fetch_json", {"url": "https://example.com/data", "ttl_seconds": 0})
    assert result["truncated"] and result["data"] is None and result["data_excerpt"]
    assert result["cached"] and result["fetched_at"] == fixture["fetched_at"]
    assert len(json.dumps(result, ensure_ascii=False).encode()) < 14000


def test_existing_json_cache_really_stays_in_selected_root(public_dns, tmp_path, monkeypatch):
    from tlb_agent.tools import datasource
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    calls = []
    def http_get(url):
        calls.append(url)
        return {"city": "上海", "temp": 20}
    monkeypatch.setattr(datasource, "_http_get_json", http_get)
    args = {"url": "https://example.com/data", "ttl_seconds": 600}
    first = read_web("fetch_json", args)
    second = read_web("fetch_json", args)
    assert not first["cached"] and second["cached"] and len(calls) == 1
    assert first["fetched_at"] == second["fetched_at"] and first["data"] == second["data"]
    assert list((tmp_path / "cache/datasource").glob("*.json"))


@pytest.mark.parametrize("name,module,body,code", [
    ("fetch_webpage", "crawler", "ERROR: secret provider failure", "webpage_fetch_failed"),
    ("fetch_webpage", "crawler", " ", "webpage_empty"),
    ("playwright_browse", "browser", "Playwright 获取失败: secret", "browser_fetch_failed"),
    ("fetch_json", "datasource", '{"error":"secret network details"}', "json_fetch_failed"),
])
def test_reader_error_strings_are_failures_not_evidence(public_dns, monkeypatch, name, module, body, code):
    import importlib
    tool = getattr(importlib.import_module(f"tlb_agent.tools.{module}"), name)
    monkeypatch.setattr(tool, "func", lambda **_: body)
    args = read_tools.ARGUMENTS[name].model_validate({"url": "https://example.com"}).model_dump()
    with pytest.raises(ValueError, match=f"^{code}$"):
        read_web(name, args)


def test_large_escaped_page_retains_source_instead_of_worker_generic_truncation(public_dns, monkeypatch):
    from tlb_agent.tools import crawler
    monkeypatch.setattr(crawler.fetch_webpage, "func", lambda **_: '\\"中文' * 10000)
    result = read_web("fetch_webpage", {"url": "https://example.com/" + "中" * 1800, "use_stealth": False})
    assert result["truncated"] and result["source"]["host"] == "example.com"
    assert len(json.dumps(result, ensure_ascii=False).encode()) < 14000


def test_worker_only_inherits_transport_browser_discovery_and_correct_cache_root(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_HOST_TOKEN", "secret-host")
    monkeypatch.setenv("TLB_API_KEY", "secret-model")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "browsers"))
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:8080")
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path / "override"))
    settings = AgentSettings(tlb_app_data_dir=str(tmp_path / "app"), tlb_tavily_api_key="search-only")
    for name in read_tools.WEB_READ_TOOLS:
        env = read_tools.worker_environment(settings, name)
        assert env["PLAYWRIGHT_BROWSERS_PATH"] == str(tmp_path / "browsers")
        assert env["HTTPS_PROXY"] == "http://proxy.example:8080"
        assert not {"TLB_HOST_TOKEN", "TLB_API_KEY", "TLB_TAVILY_API_KEY"} & env.keys()
    assert read_tools.worker_environment(settings, "fetch_json")["TRILOBITE_DATA_DIR"] == str(tmp_path / "override")
    assert "PLAYWRIGHT_BROWSERS_PATH" not in read_tools.worker_environment(settings, "read_file")


def test_real_worker_returns_public_failure_code_without_echoing_url_or_credentials(tmp_path):
    async def exercise():
        with pytest.raises(VoiceError) as info:
            await read_tools.run_worker("fetch_webpage", {"url": "file:///private-secret", "use_stealth": False}, None,
                                        AgentSettings(tlb_app_data_dir=str(tmp_path)))
        assert info.value.code == "invalid_public_url" and "private-secret" not in str(info.value)
    asyncio.run(exercise())
