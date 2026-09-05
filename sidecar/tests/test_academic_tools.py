from __future__ import annotations

from unittest.mock import MagicMock, patch
from inknote_agent.tools.academic import (
    _normalize_openalex_sort,
    search_openalex,
    search_semantic_scholar,
)


def test_normalize_openalex_sort():
    assert _normalize_openalex_sort("-cited_by_count") == "cited_by_count:desc"
    assert _normalize_openalex_sort("cited_by_count") == "cited_by_count:desc"
    assert _normalize_openalex_sort("publication_date:desc") == "publication_date:desc"
    assert _normalize_openalex_sort("+publication_date") == "publication_date:asc"


@patch("requests.get")
def test_search_openalex_normalizes_sort_and_handles_empty_filter(mock_get):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "results": [
            {
                "title": "Agent Benchmark Paper",
                "doi": "10.1234/test",
                "publication_date": "2024-01-01",
                "cited_by_count": 42,
            }
        ],
        "meta": {"next_cursor": None},
    }
    mock_get.return_value = mock_resp

    result = search_openalex.invoke({"query": "agent benchmark", "sort": "-cited_by_count"})

    assert "Agent Benchmark Paper" in result
    assert mock_get.called
    kwargs = mock_get.call_args[1]
    params = kwargs["params"]
    # Verify sort is normalized to field:desc format to avoid 400
    assert params["sort"] == "cited_by_count:desc"
    # Verify filter is not added when filter_type is empty
    assert "filter" not in params


@patch("requests.get")
def test_search_semantic_scholar_429_guidance(mock_get):
    mock_resp = MagicMock()
    mock_resp.status_code = 429
    mock_resp.text = "Too Many Requests"
    mock_get.return_value = mock_resp

    result = search_semantic_scholar.invoke({"query": "agent benchmark"})

    assert "HTTP 429" in result
    assert "search_openalex" in result
    assert "不要重复重试" in result
