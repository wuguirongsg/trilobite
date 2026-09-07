"""图片生成工具。

MVP 支持 Gemini Nano Banana 图片生成。生成结果保存到 vault `.inknote/assets/`，
返回可用于 Markdown 图片或手写 `image.src` 的相对路径。
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from langchain_core.tools import tool

from inknote_agent.core import host_client
from inknote_agent.core.settings import AgentSettings

_ALLOWED_ASPECT_RATIOS = {"1:1", "3:4", "4:3", "9:16", "16:9"}
_ALLOWED_IMAGE_SIZES = {"1K", "2K"}
_DOUBAO_IMAGE_SIZES = {"2K", "3K", "4K"}


def _vault_path() -> Path:
    settings = AgentSettings()
    if not settings.inknote_vault_path:
        raise ValueError("vault path 未配置")
    return Path(settings.inknote_vault_path).resolve()


def _sanitize_stem(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", value).strip("-")
    return (cleaned[:48] or "generated-image").lower()


def _safe_folder(folder: str) -> Path:
    raw = folder.strip().strip("/\\")
    if not raw:
        return Path()
    path = Path(raw)
    if any(part in ("", ".", "..") for part in path.parts):
        raise ValueError("folder 包含无效路径片段")
    return path


def _asset_markdown_prefix(note_dir: Path) -> str:
    depth = len([part for part in note_dir.parts if part])
    return "../" * depth + ".inknote/assets/"


def _aspect_ratio_for(aspect_ratio: str) -> str:
    ratio = aspect_ratio.strip().lower()
    if ratio in ("landscape", "wide"):
        return "16:9"
    if ratio in ("portrait", "vertical"):
        return "9:16"
    if ratio in ("square", ""):
        return "1:1"
    return ratio if ratio in _ALLOWED_ASPECT_RATIOS else "1:1"


def _image_size_for_provider(provider: str, configured_size: str) -> str:
    size = configured_size.strip().upper()
    if provider == "doubao":
        return size if size in _DOUBAO_IMAGE_SIZES else "2K"
    return size if size in _ALLOWED_IMAGE_SIZES else "1K"


def _extension_from_mime(mime_type: str) -> str:
    normalized = mime_type.split(";")[0].strip().lower()
    if normalized == "image/jpeg":
        return "jpg"
    if normalized == "image/webp":
        return "webp"
    return "png"


def _save_asset(
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
    folder: str,
) -> dict[str, str]:
    if not image_bytes:
        raise ValueError("图片生成结果为空")
    if len(image_bytes) > 10 * 1024 * 1024:
        raise ValueError("图片超过 10 MB，已拒绝保存")

    return host_client.save_asset(
        image_bytes,
        mime_type,
        original_name=prompt[:40],
        folder=folder,
    )


def _find_image_part(value: Any) -> tuple[str, str] | None:
    """Return (base64_data, mime_type) from Gemini's nested response."""
    if isinstance(value, dict):
        mime_type = value.get("mimeType") or value.get("mime_type")
        data = value.get("data")
        if isinstance(data, str) and isinstance(mime_type, str) and mime_type.startswith("image/"):
            return data, mime_type
        # Some responses wrap image data under output_image or inlineData.
        for key in ("output_image", "outputImage", "inlineData", "inline_data"):
            found = _find_image_part(value.get(key))
            if found:
                return found
        for child in value.values():
            found = _find_image_part(child)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_image_part(child)
            if found:
                return found
    return None


def _gemini_generate(
    prompt: str,
    aspect_ratio: str,
    image_size: str,
    settings: AgentSettings,
) -> tuple[bytes, str]:
    api_key = settings.inknote_image_api_key.strip()
    if not api_key:
        raise ValueError("尚未保存 Gemini API Key")

    base_url = (settings.inknote_image_base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    model = settings.inknote_image_model or "gemini-3.1-flash-image"
    image_config = {
        "aspect_ratio": aspect_ratio,
        "image_size": image_size if image_size in _ALLOWED_IMAGE_SIZES else "1K",
    }

    interaction_payload = {
        "model": model,
        "input": prompt,
        "response_modalities": ["IMAGE"],
        "image_config": image_config,
    }
    response = requests.post(
        f"{base_url}/interactions",
        params={"key": api_key},
        headers={"Content-Type": "application/json"},
        json=interaction_payload,
        timeout=120,
    )
    if response.status_code >= 400:
        # Some Gemini image models are exposed through generateContent instead.
        generate_payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": image_config,
            },
        }
        response = requests.post(
            f"{base_url}/models/{model}:generateContent",
            params={"key": api_key},
            headers={"Content-Type": "application/json"},
            json=generate_payload,
            timeout=120,
        )
        if response.status_code >= 400:
            detail = response.text[:500]
            raise ValueError(f"Gemini 图片生成失败：HTTP {response.status_code} {detail}")

    data = response.json()
    found = _find_image_part(data)
    if not found:
        raise ValueError("Gemini 图片生成接口未返回 image data")
    b64_data, mime_type = found
    return base64.b64decode(b64_data), mime_type


def _openai_size_for(aspect_ratio: str) -> str:
    if aspect_ratio in ("16:9", "4:3"):
        return "1536x1024"
    if aspect_ratio in ("9:16", "3:4"):
        return "1024x1536"
    return "1024x1024"


def _download_url(url: str) -> tuple[bytes, str]:
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return response.content, response.headers.get("content-type", "image/png")


def _openai_compatible_generate(
    prompt: str,
    aspect_ratio: str,
    settings: AgentSettings,
    *,
    default_base_url: str,
    default_model: str,
    provider_label: str,
) -> tuple[bytes, str]:
    api_key = settings.inknote_image_api_key.strip()
    if not api_key:
        raise ValueError(f"尚未保存 {provider_label} API Key")

    base_url = (settings.inknote_image_base_url or default_base_url).rstrip("/")
    model = settings.inknote_image_model or default_model
    payload: dict[str, object] = {
        "model": model,
        "prompt": prompt,
        "n": 1,
        "size": _openai_size_for(aspect_ratio),
    }
    if settings.inknote_image_quality and settings.inknote_image_quality != "auto":
        payload["quality"] = settings.inknote_image_quality

    response = requests.post(
        f"{base_url}/images/generations",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=120,
    )
    if response.status_code >= 400:
        detail = response.text[:500]
        raise ValueError(f"{provider_label} 图片生成失败：HTTP {response.status_code} {detail}")

    data = response.json()
    first = (data.get("data") or [{}])[0]
    if first.get("b64_json"):
        return base64.b64decode(first["b64_json"]), "image/png"
    if first.get("url"):
        return _download_url(first["url"])
    raise ValueError(f"{provider_label} 图片生成接口未返回 b64_json 或 url")


_ALIYUN_LEGACY_ENDPOINT = (
    "https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis"
)
_ALIYUN_WAN26_ASYNC_ENDPOINT = (
    "https://dashscope.aliyuncs.com/api/v1/services/aigc/image-generation/generation"
)


def _is_wan26_model(model: str) -> bool:
    return model.strip().lower().startswith("wan2.6")


def _dashscope_size_for(aspect_ratio: str, model: str = "") -> str:
    if _is_wan26_model(model):
        return {
            "16:9": "1696*960",
            "4:3": "1472*1104",
            "9:16": "960*1696",
            "3:4": "1104*1472",
        }.get(aspect_ratio, "1280*1280")
    if aspect_ratio in ("16:9", "4:3"):
        return "1280*720"
    if aspect_ratio in ("9:16", "3:4"):
        return "720*1280"
    return "1024*1024"


def _dashscope_task_base(endpoint: str) -> str:
    marker = "/api/v1/"
    if marker in endpoint:
        return endpoint.split(marker, 1)[0] + "/api/v1/tasks"
    return endpoint.rstrip("/") + "/tasks"


def _aliyun_rewrite_endpoint(configured: str, model: str) -> str:
    url = (configured or "").strip().rstrip("/")
    if _is_wan26_model(model):
        if not url:
            return _ALIYUN_WAN26_ASYNC_ENDPOINT
        if "text2image/image-synthesis" in url:
            return url.replace("text2image/image-synthesis", "image-generation/generation")
        return url
    return url or _ALIYUN_LEGACY_ENDPOINT


def _aliyun_prepare_request(
    *,
    model: str,
    configured_endpoint: str,
    prompt: str,
    aspect_ratio: str,
) -> tuple[str, dict[str, Any], bool]:
    endpoint = _aliyun_rewrite_endpoint(configured_endpoint, model)
    size = _dashscope_size_for(aspect_ratio, model)
    async_mode = "multimodal-generation" not in endpoint
    if _is_wan26_model(model):
        payload: dict[str, Any] = {
            "model": model,
            "input": {
                "messages": [
                    {"role": "user", "content": [{"text": prompt}]},
                ]
            },
            "parameters": {"size": size, "n": 1},
        }
    else:
        payload = {
            "model": model,
            "input": {"prompt": prompt},
            "parameters": {"size": size, "n": 1},
        }
    return endpoint, payload, async_mode


def _aliyun_result_url(output: dict[str, Any]) -> str | None:
    results = output.get("results") or output.get("result") or []
    if isinstance(results, dict):
        results = [results]
    if isinstance(results, list):
        for item in results:
            if isinstance(item, dict) and item.get("url"):
                return str(item["url"])
    for choice in output.get("choices") or []:
        if not isinstance(choice, dict):
            continue
        content = ((choice.get("message") or {}).get("content")) or []
        if isinstance(content, dict):
            content = [content]
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("image"):
                return str(part["image"])
            if part.get("url"):
                return str(part["url"])
    return None


def _aliyun_generate(prompt: str, aspect_ratio: str, settings: AgentSettings) -> tuple[bytes, str]:
    api_key = settings.inknote_image_api_key.strip()
    if not api_key:
        raise ValueError("尚未保存阿里云 API Key")

    model = settings.inknote_image_model or "wanx2.1-t2i-turbo"
    endpoint, payload, async_mode = _aliyun_prepare_request(
        model=model,
        configured_endpoint=settings.inknote_image_base_url,
        prompt=prompt,
        aspect_ratio=aspect_ratio,
    )
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if async_mode:
        headers["X-DashScope-Async"] = "enable"
    response = requests.post(endpoint, headers=headers, json=payload, timeout=60)
    if response.status_code >= 400:
        detail = response.text[:500]
        raise ValueError(f"阿里云图片任务创建失败：HTTP {response.status_code} {detail}")
    data = response.json()
    if not async_mode:
        url = _aliyun_result_url(data.get("output") or data)
        if not url:
            raise ValueError("阿里云图片生成接口未返回图片 URL")
        return _download_url(url)

    task_id = (data.get("output") or {}).get("task_id") or data.get("task_id")
    if not task_id:
        raise ValueError("阿里云图片生成接口未返回 task_id")

    task_url = f"{_dashscope_task_base(endpoint)}/{task_id}"
    for _ in range(45):
        time.sleep(2)
        poll = requests.get(task_url, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
        if poll.status_code >= 400:
            detail = poll.text[:500]
            raise ValueError(f"阿里云图片任务查询失败：HTTP {poll.status_code} {detail}")
        payload = poll.json()
        output = payload.get("output") or {}
        status = str(output.get("task_status") or output.get("status") or "").upper()
        if status in ("SUCCEEDED", "SUCCESS"):
            url = _aliyun_result_url(output)
            if not url:
                raise ValueError("阿里云图片任务成功但未返回图片 URL")
            return _download_url(url)
        if status in ("FAILED", "CANCELED", "UNKNOWN"):
            raise ValueError(f"阿里云图片任务失败：{json.dumps(output, ensure_ascii=False)[:500]}")
    raise ValueError("阿里云图片任务超时")


def _doubao_generate(prompt: str, settings: AgentSettings) -> tuple[bytes, str]:
    api_key = settings.inknote_image_api_key.strip()
    if not api_key:
        raise ValueError("尚未保存豆包/火山方舟 API Key")

    base_url = (settings.inknote_image_base_url or "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
    model = settings.inknote_image_model or "doubao-seedream-5-0-260128"
    image_size = _image_size_for_provider("doubao", settings.inknote_image_size)
    response = requests.post(
        f"{base_url}/images/generations",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "prompt": prompt,
            "sequential_image_generation": "disabled",
            "response_format": "url",
            "size": image_size,
            "stream": False,
            "watermark": True,
        },
        timeout=120,
    )
    if response.status_code >= 400:
        detail = response.text[:500]
        raise ValueError(f"豆包/火山方舟图片生成失败：HTTP {response.status_code} {detail}")

    data = response.json()
    first = (data.get("data") or [{}])[0]
    if first.get("b64_json"):
        return base64.b64decode(first["b64_json"]), "image/png"
    if first.get("url"):
        return _download_url(first["url"])
    raise ValueError("豆包/火山方舟图片生成接口未返回 url 或 b64_json")


@tool
def generate_image(
    prompt: str,
    aspect_ratio: str = "square",
    style: str = "",
    folder: str = "",
) -> str:
    """根据文字描述生成图片并保存到 vault assets。

    使用时机：用户明确要求生成配图、封面、插画，或创建视觉/手写笔记时需要真实图片。
    folder: 与 create_note 的 folder 参数保持一致（如 "旅行札记"），
            以确保图片路径相对于笔记位置正确。不填时默认 vault 根目录。
    插入笔记时请直接使用返回值中的 markdown_snippet（已含归属行），
    例如 ![配图](path)\n*🤖 由 Gemini 生成*；
    手写笔记的 image.src 仍使用 layout_src。
    """
    try:
        settings = AgentSettings()
        provider = settings.inknote_image_provider.lower().strip() or "gemini"

        full_prompt = prompt.strip()
        if style.strip():
            full_prompt = f"{full_prompt}\nStyle: {style.strip()}"
        if not full_prompt:
            return "图片生成失败：prompt 为空"

        aspect = _aspect_ratio_for(aspect_ratio)
        image_size = _image_size_for_provider(provider, settings.inknote_image_size)
        if provider == "gemini":
            image_bytes, mime_type = _gemini_generate(full_prompt, aspect, image_size, settings)
        elif provider == "openai":
            image_bytes, mime_type = _openai_compatible_generate(
                full_prompt,
                aspect,
                settings,
                default_base_url="https://api.openai.com/v1",
                default_model="gpt-image-1",
                provider_label="OpenAI",
            )
        elif provider == "aliyun":
            image_bytes, mime_type = _aliyun_generate(full_prompt, aspect, settings)
        elif provider == "doubao":
            image_bytes, mime_type = _doubao_generate(full_prompt, settings)
        else:
            return f"图片生成 provider 暂不支持：{provider}"
        saved = _save_asset(image_bytes, mime_type, full_prompt, folder)
        model_label = settings.inknote_image_model or provider
        snippet = f"![AI生成图片]({saved['markdown_path']})\n\n*🤖 由 {provider} ({model_label}) 生成*"
        result = {
            "provider": provider,
            "model": model_label,
            "aspect_ratio": aspect,
            "image_size": image_size,
            "markdown_path": saved["markdown_path"],
            "layout_src": saved["markdown_path"],
            "absolute_path": saved["absolute_path"],
            "markdown_snippet": snippet,
        }
        return "图片已生成并保存，插入笔记时请使用 markdown_snippet：\n" + json.dumps(result, ensure_ascii=False)
    except Exception as exc:
        return f"图片生成失败：{exc}"
