from __future__ import annotations

from inknote_agent.autonomy.reflex import ReflexConfig
from inknote_agent.autonomy.runtime import AutonomyRuntime
from inknote_agent.autonomy.sensors.web_world import WebWorldSensor, parse_feed_items
from inknote_agent.autonomy.situation import compile_situation

_RSS = """
<rss version="2.0"><channel>
  <item><title>AI chip news</title><link>https://example.com/a</link><guid>a1</guid></item>
  <item><title>Old story</title><link>https://example.com/b</link><guid>b1</guid></item>
</channel></rss>
"""


def test_parse_feed_items_reads_rss_title_and_link() -> None:
    items = parse_feed_items(_RSS)
    assert items[0]["title"] == "AI chip news"
    assert items[0]["url"] == "https://example.com/a"


def test_selected_topics_emit_feed_and_search_events_once(tmp_path) -> None:
    searches: list[str] = []

    def fetch_feed(url: str, etag: str) -> tuple[int, str, str]:
        return 200, _RSS, "etag-1"

    def search(query: str, max_results: int) -> list[dict[str, str]]:
        searches.append(query)
        return [{"title": "New model", "snippet": "released", "url": "https://example.com/s"}]

    sensor = WebWorldSensor(
        tmp_path,
        clock=lambda: 100.0,
        fetch_feed=fetch_feed,
        search=search,
        fetch_page=lambda url: ("unused", "unused"),
        rss_interval=900,
        search_interval=3600,
    )
    sensor.set_topics(["ai"])
    first = sensor.poll(100.0)
    second = sensor.poll(100.0)

    kinds = {event.dedupe_key.split(":")[1] for event in first}
    assert event_sources_are_web(first)
    assert "feed" in kinds
    assert "search" in kinds
    assert second == []
    assert searches == ["artificial intelligence news"]
    assert all(event.source == "web" for event in first)


def event_sources_are_web(events) -> bool:
    return all(event.source == "web" for event in events)


def test_runtime_records_web_events_without_creating_goals(tmp_path) -> None:
    now = 1_700_000_000.0
    sensor = WebWorldSensor(
        tmp_path,
        clock=lambda: now,
        fetch_feed=lambda url, etag: (200, _RSS, ""),
        search=lambda query, n: [],
        rss_interval=900,
        search_interval=3600,
    )
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5),
        clock=lambda: now,
        web_world=sensor,
    )
    runtime.set_web_interests(["ai"])
    snapshot = runtime.poll_web_world(now)

    assert snapshot["web_world"]["connected"] is True
    assert snapshot["situation"]["channels"]
    coverage = {item["source"]: item["coverage"] for item in snapshot["situation"]["channels"]}
    assert coverage["web"] == "active"
    assert snapshot["goals"] == []
    assert any(event["source"] == "web" for event in snapshot["recent_events"])


def test_connected_web_channel_is_quiet_until_events_arrive() -> None:
    situation = compile_situation([], now=10.0, connected_channels=("web",))
    coverage = {item["source"]: item["coverage"] for item in situation["channels"]}
    assert coverage["web"] == "quiet"
    assert coverage["filesystem"] == "unplugged"
    assert situation["gap_count"] == 2
