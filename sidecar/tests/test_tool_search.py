"""tools/search_tools：按需包内的工具级检索。"""

from __future__ import annotations

from tlb_agent.tools.tool_search import search_catalog_tools, search_tools


def test_empty_query_returns_nothing():
    assert search_catalog_tools("") == []
    assert search_catalog_tools("   ") == []


def test_screenshot_query_hits_capture_pack():
    hits = search_catalog_tools("帮我截图看看屏幕")
    assert hits, "中文查询应能命中 capture 包"
    assert hits[0]["pack"] == "capture"


def test_paper_query_hits_academic_pack():
    hits = search_catalog_tools("找几篇论文")
    assert hits
    assert any(h["pack"] == "academic" for h in hits)


def test_limit_is_respected():
    hits = search_catalog_tools("论文 数据集 浏览器 截图", limit=2)
    assert len(hits) <= 2


def test_tool_text_lists_pack_for_loading():
    text = search_tools.func("浏览器打开网页")
    assert "load_tool_pack" in text
    assert "browser" in text


def test_no_hit_falls_back_to_pack_overview():
    text = search_tools.func("zzzz-not-a-tool-zzzz")
    assert "未找到匹配工具" in text
    assert "academic" in text
