from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import patch

import ebooklib
from ebooklib import epub

from tlb_agent.importers.epub import parse_epub


def create_sample_epub(epub_path: str) -> None:
    book = epub.EpubBook()
    book.set_title("Test EPUB Book")
    book.set_language("en")

    # Cover chapter with SVG image and short text
    cover = epub.EpubHtml(title="Cover", file_name="OEBPS/Text/cover.xhtml", lang="en")
    cover.content = """
    <!DOCTYPE html>
    <html>
    <head><title>Cover Page</title></head>
    <body>
        <h1>Cover Page</h1>
        <svg xmlns="http://www.w3.org/2000/svg" height="100%" width="100%">
            <image href="../Images/cover.jpg" width="600" height="800" alt="Cover Art"/>
        </svg>
    </body>
    </html>
    """
    book.add_item(cover)

    # Chapter 1 with standard img tag
    c1 = epub.EpubHtml(title="Chapter 1", file_name="OEBPS/Text/chap1.xhtml", lang="en")
    c1.content = """
    <!DOCTYPE html>
    <html>
    <head><title>Chapter 1</title></head>
    <body>
        <h1>Chapter 1: The Beginning</h1>
        <p>This is the first chapter with an image.</p>
        <p><img src="../Images/fig1.png" alt="Figure 1 Illustration"/></p>
        <p>And repeating cover image:</p>
        <p><img src="../Images/cover.jpg" alt="Cover Repeat"/></p>
    </body>
    </html>
    """
    book.add_item(c1)

    # Image items
    img_cover = epub.EpubItem(
        file_name="OEBPS/Images/cover.jpg",
        media_type="image/jpeg",
        content=b"fake_jpeg_cover_bytes_1234567890",
    )
    img_fig1 = epub.EpubItem(
        file_name="OEBPS/Images/fig1.png",
        media_type="image/png",
        content=b"fake_png_fig1_bytes_0987654321",
    )
    book.add_item(img_cover)
    book.add_item(img_fig1)

    # Navigation items required by ebooklib
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())

    book.spine = [cover, c1]
    epub.write_epub(epub_path, book)


def test_epub_parse_with_images():
    with tempfile.TemporaryDirectory() as tmpdir:
        epub_file = str(Path(tmpdir) / "sample.epub")
        create_sample_epub(epub_file)

        # Mock save_asset to simulate host_client saving
        def fake_save_asset(image_bytes, mime_type, original_name="", folder=""):
            ext = "jpg" if "jpeg" in mime_type else "png"
            return {
                "relative_path": f".inknote/assets/2026/08/saved_{original_name}",
                "markdown_path": f".inknote/assets/2026/08/saved_{original_name}",
                "absolute_path": f"/tmp/vault/.inknote/assets/2026/08/saved_{original_name}",
            }

        with patch("tlb_agent.core.host_client.save_asset", side_effect=fake_save_asset):
            chapters = parse_epub(epub_file)

        assert len(chapters) == 2
        # Cover chapter check
        assert chapters[0].title == "Cover Page"
        assert ".inknote/assets/2026/08/saved_cover.jpg" in chapters[0].content

        # Chapter 1 check
        c1_content = chapters[1].content
        assert "Chapter 1: The Beginning" in c1_content
        assert ".inknote/assets/2026/08/saved_fig1.png" in c1_content
        assert ".inknote/assets/2026/08/saved_cover.jpg" in c1_content


def test_epub_parse_fallback_data_uri():
    with tempfile.TemporaryDirectory() as tmpdir:
        epub_file = str(Path(tmpdir) / "sample.epub")
        create_sample_epub(epub_file)

        # 显式让 save_asset 失败，确定性触发 base64 data URI 兜底。
        # （不能依赖「运行环境没有 host」—— sidecar 真实运行时 host 是活的，
        # 那样 save_asset 会成功，本用例就测不到 fallback 分支。）
        with patch(
            "tlb_agent.core.host_client.save_asset",
            side_effect=RuntimeError("host unavailable"),
        ):
            chapters = parse_epub(epub_file)
        assert len(chapters) == 2
        assert "data:image/jpeg;base64," in chapters[0].content
        assert "data:image/png;base64," in chapters[1].content
