"""图片搜索工具。

从 Unsplash / Pexels / Pixabay 搜索版权友好的真实图片，
下载保存到 vault `.inknote/assets/`，返回可用于 Markdown 的相对路径。

路由优先级（按已配置 Key 自动路由）：
  Unsplash → Pexels → Pixabay
"""

from __future__ import annotations

import json

import requests
from langchain_core.tools import tool

from inknote_agent.core.settings import AgentSettings
from inknote_agent.tools.image_generation import _save_asset

_UA = "InkNote/0.1 (research assistant)"
_DOWNLOAD_TIMEOUT = 30
_MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024  # 10 MB


def _download_image(url: str) -> tuple[bytes, str]:
    resp = requests.get(url, headers={"User-Agent": _UA}, timeout=_DOWNLOAD_TIMEOUT, stream=True)
    resp.raise_for_status()
    mime_type = resp.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
    if not mime_type.startswith("image/"):
        mime_type = "image/jpeg"
    chunks: list[bytes] = []
    total = 0
    for chunk in resp.iter_content(chunk_size=65536):
        total += len(chunk)
        if total > _MAX_DOWNLOAD_BYTES:
            raise ValueError("图片超过 10 MB 大小限制")
        chunks.append(chunk)
    return b"".join(chunks), mime_type


def _search_unsplash(query: str, n: int, api_key: str) -> list[dict]:
    resp = requests.get(
        "https://api.unsplash.com/search/photos",
        headers={"Authorization": f"Client-ID {api_key}", "User-Agent": _UA},
        params={"query": query, "per_page": min(n, 10)},
        timeout=15,
    )
    resp.raise_for_status()
    out = []
    for r in resp.json().get("results", [])[:n]:
        urls = r.get("urls", {})
        user = r.get("user", {})
        author = user.get("name", "Unknown")
        profile = user.get("links", {}).get("html", "https://unsplash.com")
        out.append({
            "url": urls.get("regular") or urls.get("full") or "",
            "author": author,
            "attribution": f"Photo by {author} on Unsplash ({profile}?utm_source=InkNote&utm_medium=referral)",
            "source": "unsplash",
        })
    return out


def _search_pexels(query: str, n: int, api_key: str) -> list[dict]:
    resp = requests.get(
        "https://api.pexels.com/v1/search",
        headers={"Authorization": api_key, "User-Agent": _UA},
        params={"query": query, "per_page": min(n, 15)},
        timeout=15,
    )
    resp.raise_for_status()
    out = []
    for r in resp.json().get("photos", [])[:n]:
        src = r.get("src", {})
        author = r.get("photographer", "Unknown")
        author_url = r.get("photographer_url", "https://www.pexels.com")
        out.append({
            "url": src.get("large2x") or src.get("large") or "",
            "author": author,
            "attribution": f"Photo by {author} ({author_url}) on Pexels",
            "source": "pexels",
        })
    return out


def _search_pixabay(query: str, n: int, api_key: str) -> list[dict]:
    resp = requests.get(
        "https://pixabay.com/api/",
        params={
            "key": api_key,
            "q": query,
            "image_type": "photo",
            "safesearch": "true",
            "per_page": min(n, 20),
        },
        headers={"User-Agent": _UA},
        timeout=15,
    )
    resp.raise_for_status()
    out = []
    for r in resp.json().get("hits", [])[:n]:
        uid = r.get("user_id", "")
        uname = r.get("user", "Unknown")
        out.append({
            "url": r.get("largeImageURL") or r.get("webformatURL") or "",
            "author": uname,
            "attribution": f"Image by {uname} on Pixabay (pixabay.com/users/{uname}-{uid})",
            "source": "pixabay",
        })
    return out


def _pick_provider(query: str, n: int, settings: AgentSettings) -> tuple[list[dict], list[str]]:
    """返回 (results, errors)。errors 记录每个已配置 provider 的失败原因。"""
    errors: list[str] = []
    if settings.inknote_unsplash_api_key.strip():
        try:
            results = _search_unsplash(query, n, settings.inknote_unsplash_api_key.strip())
            if results:
                return results, []
            errors.append("Unsplash: 无匹配结果")
        except Exception as e:
            errors.append(f"Unsplash: {e}")
    if settings.inknote_pexels_api_key.strip():
        try:
            results = _search_pexels(query, n, settings.inknote_pexels_api_key.strip())
            if results:
                return results, []
            errors.append("Pexels: 无匹配结果")
        except Exception as e:
            errors.append(f"Pexels: {e}")
    if settings.inknote_pixabay_api_key.strip():
        try:
            results = _search_pixabay(query, n, settings.inknote_pixabay_api_key.strip())
            if results:
                return results, []
            errors.append("Pixabay: 无匹配结果")
        except Exception as e:
            errors.append(f"Pixabay: {e}")
    return [], errors


@tool
def search_image(query: str, max_results: int = 1, folder: str = "") -> str:
    """搜索真实图片并下载保存到 vault assets。

    query: 图片描述或关键词。注意：Unsplash/Pexels/Pixabay 是英文图库，
           中文地名/人名请先翻译成英文再搜索，效果更好。
           例如："黄果树瀑布" → "Huangguoshu Waterfall Guizhou"。
    max_results: 最多下载并返回的图片数（默认 1，最多 3）
    folder: 笔记所在子文件夹，用于计算相对路径（空 = vault 根目录）

    使用时机：用户需要真实照片，或搜索某人/某地/某物的图片时。
    如需 AI 生成创意配图，请改用 generate_image 工具。
    支持引擎：Unsplash > Pexels > Pixabay（按已配置 Key 自动路由）。
    插入笔记时请直接使用每张图片的 markdown_snippet（已含归属行），
    例如 ![关键词](path)\n*📷 Photo by X on Unsplash*。
    """
    try:
        settings = AgentSettings()
        n = max(1, min(max_results, 3))

        candidates, provider_errors = _pick_provider(query, n, settings)
        if not candidates:
            configured = [
                name for name, key in [
                    ("Unsplash", settings.inknote_unsplash_api_key),
                    ("Pexels", settings.inknote_pexels_api_key),
                    ("Pixabay", settings.inknote_pixabay_api_key),
                ] if key.strip()
            ]
            if not configured:
                return (
                    "搜图失败：未配置任何图库 API Key。"
                    "请在 Settings → 搜索 → 图片库 API 中配置 Unsplash、Pexels 或 Pixabay 的 Key。"
                )
            detail = "；".join(provider_errors) if provider_errors else "无匹配结果"
            return f"搜图失败：{detail}。请检查 API Key 是否正确，或尝试换一个关键词。"

        saved_list = []
        errors = []
        for item in candidates:
            if not item.get("url"):
                continue
            try:
                image_bytes, mime_type = _download_image(item["url"])
                saved = _save_asset(image_bytes, mime_type, query, folder)
                source_label = {"unsplash": "Unsplash", "pexels": "Pexels", "pixabay": "Pixabay"}.get(item["source"], item["source"])
                snippet = f"![{query}]({saved['markdown_path']})\n\n*📷 {item['attribution']}*"
                saved_list.append({
                    "markdown_path": saved["markdown_path"],
                    "absolute_path": saved["absolute_path"],
                    "source": source_label,
                    "author": item["author"],
                    "attribution": item["attribution"],
                    "markdown_snippet": snippet,
                })
            except Exception as e:
                errors.append(str(e))

        if not saved_list:
            return f"搜图失败：图片下载出错。{'; '.join(errors)}"

        lines = [f"已搜索并保存 {len(saved_list)} 张图片（关键词：{query}）："]
        lines.append(json.dumps(saved_list, ensure_ascii=False, indent=2))
        if errors:
            lines.append(f"\n注：{len(errors)} 张图片下载失败：{'; '.join(errors[:2])}")
        return "\n".join(lines)
    except Exception as exc:
        return f"搜图失败：{exc}"
