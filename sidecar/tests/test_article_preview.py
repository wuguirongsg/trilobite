"""资讯配图只来自原文页元数据，禁止本地地址与模型臆造路径。"""

from tlb_agent.tools import article_preview
from tlb_agent.tools.registry import ALWAYS_ON_EXTRA


class _Response:
    status_code = 200
    encoding = "utf-8"
    headers = {"Content-Type": "text/html; charset=utf-8"}

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield b'<html><head><meta property="og:title" content="Original title">'
        yield b'<meta property="og:image" content="/images/cover.jpg">'
        yield b'<meta property="article:published_time" content="2026-10-01T10:30:00+08:00">'
        yield b'<meta property="og:site_name" content="Example News"></head></html>'

    def close(self):
        pass


def test_article_preview_reads_original_metadata(monkeypatch):
    monkeypatch.setattr(article_preview.requests, "get", lambda *args, **kwargs: _Response())
    result = article_preview._fetch_one("https://news.example.com/story")
    assert result == {
        "url": "https://news.example.com/story",
        "resolved_url": "https://news.example.com/story",
        "title": "Original title",
        "site_name": "Example News",
        "published_at": "2026-10-01T10:30:00+08:00",
        "image_url": "https://news.example.com/images/cover.jpg",
    }


def test_article_preview_reads_news_article_structured_image(monkeypatch):
    class StructuredResponse(_Response):
        def iter_content(self, chunk_size):
            yield (b'<html><head><script type="application/ld+json">'
                   b'{"@type":"NewsArticle","image":{"url":"/photos/story.webp"},'
                   b'"datePublished":"2026-10-01T08:00:00+08:00"}'
                   b'</script></head></html>')

    monkeypatch.setattr(article_preview.requests, "get", lambda *args, **kwargs: StructuredResponse())
    result = article_preview._fetch_one("https://news.example.com/story")
    assert result["image_url"] == "https://news.example.com/photos/story.webp"
    assert result["published_at"] == "2026-10-01T08:00:00+08:00"


def test_article_preview_reads_image_src_link(monkeypatch):
    class LinkResponse(_Response):
        def iter_content(self, chunk_size):
            yield b'<link rel="image_src" href="https://cdn.example.com/story.jpg">'

    monkeypatch.setattr(article_preview.requests, "get", lambda *args, **kwargs: LinkResponse())
    assert article_preview._fetch_one("https://news.example.com/story")["image_url"] == "https://cdn.example.com/story.jpg"


def test_article_preview_rejects_local_and_non_web_urls():
    for url in ("file:///tmp/p.jpg", "http://127.0.0.1/a", "http://localhost/a", "https://user:pass@example.com/a"):
        assert not article_preview._public_url(url)


def test_article_preview_is_available_to_full_agent():
    assert "fetch_article_previews" in {item.name for item in ALWAYS_ON_EXTRA}
