"""视觉识别工具：读取本地图片并利用 Vision 模型进行视觉理解。"""

from __future__ import annotations

import base64
import hashlib
import mimetypes
from contextvars import ContextVar, Token
from pathlib import Path

from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

from tlb_agent.core.llm import get_llm, get_vision_llm
from tlb_agent.core.settings import AgentSettings
from tlb_agent.tools.files import IMAGE_EXTS, _safe

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10MB
SUPPORTED_IMAGE_EXTS = IMAGE_EXTS
_image_run_cache: ContextVar[dict | None] = ContextVar("image_run_cache", default=None)


def bind_image_run_cache() -> Token:
    """每次 Agent 运行独立缓存，绝不跨会话或跨运行复用。"""
    return _image_run_cache.set({"generation": 0, "results": {}})


def reset_image_run_cache(token: Token) -> None:
    _image_run_cache.reset(token)


def invalidate_image_run_cache() -> None:
    cache = _image_run_cache.get()
    if cache is not None:
        cache["generation"] += 1
        cache["results"].clear()


def _resolve_image_path(raw_path: str) -> Path:
    cleaned = raw_path.strip().strip("'\"")
    if not cleaned:
        raise ValueError("图片路径不能为空")

    p = Path(cleaned)
    # 如果是绝对路径且存在
    if p.is_absolute():
        if not p.exists():
            raise ValueError(f"图片文件不存在: {cleaned}")
        if not p.is_file():
            raise ValueError(f"指定路径不是文件: {cleaned}")
        return p.resolve()

    # 优先尝试作为 Vault 相对路径解析
    try:
        target = _safe(cleaned)
        if target.exists() and target.is_file():
            return target
    except ValueError:
        pass

    # 尝试作为当前工作目录相对路径解析（方便本地开发/测试）
    cwd_target = Path(cleaned).resolve()
    if cwd_target.exists() and cwd_target.is_file():
        return cwd_target

    raise ValueError(f"图片文件不存在: {cleaned}")


def _get_image_mime(path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(path))
    if mime and mime.startswith("image/"):
        return mime
    ext = path.suffix.lower()
    if ext in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    if ext == ".gif":
        return "image/gif"
    if ext == ".bmp":
        return "image/bmp"
    return "image/png"


def _image_to_data_url(path: Path) -> str:
    data = path.read_bytes()
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"图片文件过大 ({len(data)} 字节)，超过 10MB 限制")
    mime = _get_image_mime(path)
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _run_coroutine_sync(coro):
    import asyncio
    import concurrent.futures
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


async def _async_read_image(
    path: str,
    prompt: str = "请详细描述这张图片的可见内容，包括文字、UI 布局、图表、代码及关键细节。",
) -> str:
    try:
        file_path = _resolve_image_path(path)
    except ValueError as e:
        return f"错误: {e}"
    except Exception as e:
        return f"错误: 解析图片路径失败: {e}"

    ext = file_path.suffix.lower()
    if ext not in SUPPORTED_IMAGE_EXTS:
        return (
            f"错误: 不支持的图片格式「{ext}」。"
            f"当前支持的格式为: {', '.join(sorted(SUPPORTED_IMAGE_EXTS))}"
        )

    try:
        data_url = _image_to_data_url(file_path)
    except ValueError as e:
        return f"错误: {e}"
    except Exception as e:
        return f"错误: 读取图片文件失败: {e}"

    settings = AgentSettings()
    is_dedicated = False
    if settings.tlb_vision_enabled and settings.tlb_vision_model.strip():
        vision_llm = get_vision_llm(settings)
        is_dedicated = True
    else:
        vision_llm = get_llm(settings, purpose="background")

    clean_prompt = prompt.strip() if prompt and prompt.strip() else "请详细描述这张图片的可见内容，包括文字、UI 布局、图表、代码及关键细节。"
    cache = _image_run_cache.get()
    cache_key = (hashlib.sha256(data_url.encode("ascii")).hexdigest(), clean_prompt,
                 settings.tlb_vision_enabled, settings.tlb_vision_provider, settings.tlb_vision_model,
                 settings.tlb_vision_base_url, settings.tlb_llm_provider, settings.tlb_llm_model,
                 settings.tlb_llm_base_url)
    generation = cache["generation"] if cache is not None else None
    if cache is not None and cache_key in cache["results"]:
        return f"### 图片识别结果: {file_path.name}\n\n{cache['results'][cache_key]}"
    messages = [
        HumanMessage(content=[
            {"type": "text", "text": clean_prompt},
            {"type": "image_url", "image_url": {"url": data_url}},
        ])
    ]

    try:
        response = await vision_llm.ainvoke(messages)
        text = response.content if isinstance(response.content, str) else str(response.content)
        text = text.strip()
        if cache is not None and cache["generation"] == generation:
            if len(cache["results"]) >= 16:
                cache["results"].pop(next(iter(cache["results"])))
            cache["results"][cache_key] = text
        return f"### 图片识别结果: {file_path.name}\n\n{text}"
    except Exception as e:
        if is_dedicated:
            return (
                f"错误: 独立 Vision 模型识别失败: {e}。\n"
                "请检查【设置 → LLM 服务 → 图片识别】中的模型名称与 API Key 是否正确。"
            )
        return (
            f"错误: 视觉识别失败: {e}。\n"
            f"当前直接调用主模型（{settings.tlb_llm_provider}/{settings.tlb_llm_model}）进行识别。"
            "若当前主模型不支持多模态视觉，请前往【设置 → LLM 服务 → 图片识别】开启独立 Vision 模型（如 gemini-2.5-flash、gpt-4o-mini 等）。"
        )


def _sync_read_image(
    path: str,
    prompt: str = "请详细描述这张图片的可见内容，包括文字、UI 布局、图表、代码及关键细节。",
) -> str:
    return _run_coroutine_sync(_async_read_image(path=path, prompt=prompt))


from langchain_core.tools import StructuredTool

read_image = StructuredTool.from_function(
    func=_sync_read_image,
    coroutine=_async_read_image,
    name="read_image",
    description="读取本地图片文件并使用 Vision 视觉模型进行识别与理解。\n\npath: 图片路径（支持工作区相对路径，如 docs/arch.png，或用户指定的外部绝对路径）。\nprompt: 可选。指定你希望视觉模型重点观察或提取的内容（例如“提取图中的报错堆栈信息”、“分析架构图中的调用流程”）。\n只是判断（是/否、选一个、打分、找位置）时改用 judge_image：更快更省，结果带概率。",
)
