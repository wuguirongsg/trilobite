from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WebSource:
    name: str
    url: str
    kind: str = "rss"  # rss | page


@dataclass(frozen=True)
class WebTopic:
    id: str
    label_zh: str
    label_en: str
    sources: tuple[WebSource, ...]
    search_queries: tuple[str, ...]


TOPICS: tuple[WebTopic, ...] = (
    WebTopic(
        "current_affairs",
        "时事政治",
        "Current affairs",
        (WebSource("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),),
        ("world news today", "时事 今日"),
    ),
    WebTopic(
        "tech",
        "IT科技",
        "Tech",
        (
            WebSource("The Verge", "https://www.theverge.com/rss/index.xml"),
            WebSource("36氪", "https://36kr.com/feed"),
        ),
        ("technology news", "科技 资讯"),
    ),
    WebTopic(
        "hardware",
        "硬件",
        "Hardware",
        (WebSource("AnandTech", "https://www.anandtech.com/rss/"),),
        ("hardware news", "硬件 评测"),
    ),
    WebTopic(
        "ai",
        "AI",
        "AI",
        (WebSource("Hacker News AI", "https://hnrss.org/newest?q=AI"),),
        ("artificial intelligence news", "人工智能 新闻"),
    ),
    WebTopic(
        "finance",
        "金融",
        "Finance",
        (WebSource("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),),
        ("markets news today", "财经 今日"),
    ),
    WebTopic(
        "entertainment",
        "娱乐明星",
        "Entertainment",
        (WebSource("BBC Entertainment", "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml"),),
        ("entertainment news", "娱乐 新闻"),
    ),
    WebTopic(
        "pets",
        "宠物",
        "Pets",
        (),
        ("pet news", "宠物 养护"),
    ),
    WebTopic(
        "health",
        "医疗健康养生",
        "Health",
        (WebSource("BBC Health", "https://feeds.bbci.co.uk/news/health/rss.xml"),),
        ("health news", "健康 养生"),
    ),
    WebTopic(
        "anime",
        "动漫",
        "Anime",
        (),
        ("anime news", "动漫 资讯"),
    ),
    WebTopic(
        "gardening",
        "手工园艺",
        "Crafts & gardening",
        (),
        ("gardening tips", "园艺 手工"),
    ),
)


def topic_by_id(topic_id: str) -> WebTopic | None:
    return next((item for item in TOPICS if item.id == topic_id), None)


def catalog_as_dict() -> list[dict]:
    return [
        {
            "id": topic.id,
            "label_zh": topic.label_zh,
            "label_en": topic.label_en,
            "sources": [{"name": source.name, "url": source.url, "kind": source.kind} for source in topic.sources],
            "search_queries": list(topic.search_queries),
        }
        for topic in TOPICS
    ]
