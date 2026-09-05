"""EPUB 电子书 → Markdown 笔记列表。

流程：ebooklib 读取 EPUB → 提取并落盘图片资源 → 按 spine 顺序取 ITEM_DOCUMENT →
markdownify 将章节 HTML 转 Markdown (保留图片) → 返回 EpubChapter 列表。
"""

from __future__ import annotations

import posixpath
import re
import urllib.parse
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup


@dataclass
class EpubChapter:
    title: str
    content: str  # Markdown 正文


class _TitleExtractor(HTMLParser):
    """从 HTML 中提取第一个 <h1>/<h2> 或 <title> 的文本。"""

    def __init__(self) -> None:
        super().__init__()
        self._in_target = False
        self._target_tags = {"h1", "h2", "title"}
        self.title: str = ""

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if not self.title and tag in self._target_tags:
            self._in_target = True

    def handle_endtag(self, tag: str) -> None:
        if tag in self._target_tags:
            self._in_target = False

    def handle_data(self, data: str) -> None:
        if self._in_target and not self.title:
            text = data.strip()
            if text:
                self.title = text
                self._in_target = False


def _extract_title(html: str, fallback: str) -> str:
    extractor = _TitleExtractor()
    try:
        extractor.feed(html)
    except Exception:
        pass
    return extractor.title.strip() or fallback


def _process_chapter_html(
    html: str,
    doc_name: str,
    image_items: dict[str, Any],
    saved_cache: dict[str, str],
    target_folder: str = "",
) -> str:
    """解析章节 HTML 中的图片，提取图片落盘并替换 src 路径。"""
    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception:
        return html

    # 1. 将 SVG 中的 <image> 标签转换为 HTML <img> 标签
    for svg_img in soup.find_all("image"):
        href = svg_img.get("xlink:href") or svg_img.get("href")
        if href:
            img_tag = soup.new_tag("img", src=href)
            if svg_img.get("alt"):
                img_tag["alt"] = svg_img["alt"]
            svg_img.replace_with(img_tag)

    doc_dir = posixpath.dirname(doc_name)

    # 2. 遍历 <img> 标签并替换 src 路径
    for img in soup.find_all("img"):
        src = img.get("src")
        if not src:
            continue

        if src.startswith("http://") or src.startswith("https://") or src.startswith("data:"):
            continue

        clean_src = urllib.parse.unquote(src.split("?")[0].split("#")[0])
        resolved_path = posixpath.normpath(posixpath.join(doc_dir, clean_src))

        matched_item = (
            image_items.get(resolved_path)
            or image_items.get(clean_src)
            or image_items.get(posixpath.basename(clean_src))
        )

        if not matched_item:
            lower_res = resolved_path.lower()
            lower_base = posixpath.basename(clean_src).lower()
            for k, item in image_items.items():
                if k.lower() == lower_res or posixpath.basename(k).lower() == lower_base:
                    matched_item = item
                    break

        if not matched_item:
            continue

        item_name = matched_item.get_name()
        if item_name in saved_cache:
            img["src"] = saved_cache[item_name]
            continue

        try:
            img_bytes = matched_item.get_content()
            if not img_bytes:
                continue
            media_type = getattr(matched_item, "media_type", None) or "image/png"
            original_name = Path(item_name).name or "epub_image.png"

            from inknote_agent.core.host_client import save_asset

            res = save_asset(img_bytes, media_type, original_name=original_name, folder=target_folder)
            markdown_path = res.get("markdown_path") or res.get("relative_path")
            if markdown_path:
                saved_cache[item_name] = markdown_path
                img["src"] = markdown_path
        except Exception:
            import base64

            media_type = getattr(matched_item, "media_type", None) or "image/png"
            b64 = base64.b64encode(matched_item.get_content()).decode("ascii")
            data_uri = f"data:{media_type};base64,{b64}"
            saved_cache[item_name] = data_uri
            img["src"] = data_uri

    return str(soup)


def _html_to_markdown(html: str) -> str:
    from markdownify import markdownify as md  # type: ignore[import]

    # 去掉 <head>/<style>/<script> 等非正文节点
    html = re.sub(r"<head[^>]*>.*?</head>", "", html, flags=re.DOTALL | re.IGNORECASE)
    html = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE)
    html = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)

    result: str = md(html, heading_style="ATX", bullets="-")
    # 去除多余空行
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()


def parse_epub(file_path: str, target_folder: str = "") -> list[EpubChapter]:
    """解析 EPUB 文件，返回按 spine 顺序的章节列表。"""
    import ebooklib  # type: ignore[import]
    from ebooklib import epub  # type: ignore[import]

    book = epub.read_epub(file_path, options={"ignore_ncx": True})
    book_title = book.title or Path(file_path).stem

    # 1. 索引 EPUB 中所有的图片资源
    image_items: dict[str, Any] = {}
    for item in book.get_items():
        name = item.get_name()
        if item.get_type() == ebooklib.ITEM_IMAGE or (getattr(item, "media_type", "") or "").startswith("image/"):
            image_items[name] = item
            image_items[posixpath.normpath(name)] = item

    chapters: list[EpubChapter] = []
    seen_titles: dict[str, int] = {}
    saved_cache: dict[str, str] = {}

    for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT):
        raw = item.get_content()
        html = raw.decode("utf-8", errors="replace")

        # 跳过极短且无图片的导航/页脚页
        plain = re.sub(r"<[^>]+>", "", html).strip()
        has_image = bool(re.search(r"<(img|image)\b", html, re.IGNORECASE))
        if len(plain) < 100 and not has_image:
            continue

        fallback_name = Path(item.get_name()).stem or book_title
        title = _extract_title(html, fallback_name)

        # 去重：相同标题加序号
        if title in seen_titles:
            seen_titles[title] += 1
            title = f"{title} ({seen_titles[title]})"
        else:
            seen_titles[title] = 1

        processed_html = _process_chapter_html(
            html,
            doc_name=item.get_name(),
            image_items=image_items,
            saved_cache=saved_cache,
            target_folder=target_folder,
        )

        content = _html_to_markdown(processed_html)
        if content:
            chapters.append(EpubChapter(title=title, content=content))

    return chapters
