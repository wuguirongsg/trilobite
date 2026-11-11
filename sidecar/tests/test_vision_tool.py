from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.messages import AIMessage

from tlb_agent.core import llm as llm_mod
from tlb_agent.tools import vision as vision_mod
from tlb_agent.tools.vision import read_image


def _vault(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))
    return vault


# 1x1 透明 PNG 图像的最小字节
TINY_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def test_read_image_file_not_found(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    res = asyncio.run(read_image.ainvoke({"path": "non_existent.png"}))
    assert "错误" in res
    assert "图片文件不存在" in res


def test_read_image_unsupported_format(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    bad_file = vault / "test.xyz"
    bad_file.write_text("not an image", encoding="utf-8")

    res = asyncio.run(read_image.ainvoke({"path": "test.xyz"}))
    assert "错误: 不支持的图片格式「.xyz」" in res


def test_read_image_oversized_file(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    large_file = vault / "huge.png"
    # 模拟超过限制
    monkeypatch.setattr(vision_mod, "MAX_IMAGE_BYTES", 10)
    large_file.write_bytes(b"x" * 50)

    res = asyncio.run(read_image.ainvoke({"path": "huge.png"}))
    assert "错误" in res
    assert "图片文件过大" in res


def test_read_image_path_escape(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    res = asyncio.run(read_image.ainvoke({"path": "../escape.png"}))
    assert "错误" in res
    assert "图片文件不存在" in res


def test_read_image_main_llm_failure_suggests_vision_config(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    img = vault / "sample.png"
    img.write_bytes(TINY_PNG_BYTES)

    # 未开启 vision，且主模型调用失败（例如纯文本模型报错）
    monkeypatch.setenv("TLB_VISION_ENABLED", "0")
    monkeypatch.setenv("TLB_LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("TLB_LLM_MODEL", "deepseek-chat")

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(side_effect=RuntimeError("400 Bad Request: Model does not support image input"))
    monkeypatch.setattr(vision_mod, "get_llm", lambda settings, purpose="default": mock_llm)

    res = asyncio.run(read_image.ainvoke({"path": "sample.png"}))
    assert "错误: 视觉识别失败" in res
    assert "400 Bad Request" in res
    assert "设置 → LLM 服务 → 图片识别" in res


def test_read_image_success_with_vision_llm(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    img = vault / "sample.png"
    img.write_bytes(TINY_PNG_BYTES)

    monkeypatch.setenv("TLB_VISION_ENABLED", "1")
    monkeypatch.setenv("TLB_VISION_MODEL", "gemini-2.5-flash")

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=AIMessage(content="这是一张测试图片，包含单像素黑色。"))
    monkeypatch.setattr(vision_mod, "get_vision_llm", lambda settings: mock_llm)

    res = asyncio.run(read_image.ainvoke({"path": "sample.png", "prompt": "分析图片"}))
    assert "### 图片识别结果: sample.png" in res
    assert "这是一张测试图片，包含单像素黑色。" in res

    # 验证传入的内容结构
    called_messages = mock_llm.ainvoke.call_args[0][0]
    assert len(called_messages) == 1
    content_list = called_messages[0].content
    assert content_list[0] == {"type": "text", "text": "分析图片"}
    assert content_list[1]["type"] == "image_url"
    assert content_list[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_read_image_success_fallback_to_main_llm(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    img = vault / "photo.jpg"
    img.write_bytes(TINY_PNG_BYTES)

    # 未开启独立 vision，主模型是 doubao（支持多模态，不再受 provider 白名单拦截）
    monkeypatch.setenv("TLB_VISION_ENABLED", "0")
    monkeypatch.setenv("TLB_LLM_PROVIDER", "doubao")
    monkeypatch.setenv("TLB_LLM_MODEL", "doubao-seed-2-1-turbo-260628")

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=AIMessage(content="由主模型直接识别成功。"))
    monkeypatch.setattr(vision_mod, "get_llm", lambda settings, purpose="default": mock_llm)

    res = asyncio.run(read_image.ainvoke({"path": "photo.jpg"}))
    assert "### 图片识别结果: photo.jpg" in res
    assert "由主模型直接识别成功。" in res


def test_read_file_redirects_image_to_read_image(tmp_path, monkeypatch):
    from tlb_agent.tools import files as files_mod

    vault = _vault(tmp_path, monkeypatch)
    img = vault / "logo.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\xff\xfe")

    out = files_mod.read_file.invoke({"path": "logo.png"})
    assert "not utf-8" in out
    assert "read_image" in out
    assert "检测到图片文件" in out


def test_image_cache_is_scoped_to_run_and_invalidated_on_other_actions(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    (vault / "same.png").write_bytes(TINY_PNG_BYTES)
    monkeypatch.setenv("TLB_VISION_ENABLED", "0")
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=AIMessage(content="same image"))
    monkeypatch.setattr(vision_mod, "get_llm", lambda settings, purpose="default": mock_llm)

    async def exercise():
        token = vision_mod.bind_image_run_cache()
        try:
            first = await read_image.ainvoke({"path": "same.png", "prompt": "what is this?"})
            assert await read_image.ainvoke({"path": "same.png", "prompt": "what is this?"}) == first
            assert mock_llm.ainvoke.await_count == 1
            await vision_mod._async_read_image("same.png", "different question")
            assert mock_llm.ainvoke.await_count == 2
            vision_mod.invalidate_image_run_cache()
            await vision_mod._async_read_image("same.png", "what is this?")
            assert mock_llm.ainvoke.await_count == 3
        finally:
            vision_mod.reset_image_run_cache(token)
        token = vision_mod.bind_image_run_cache()
        try:
            await vision_mod._async_read_image("same.png", "what is this?")
            assert mock_llm.ainvoke.await_count == 4
        finally:
            vision_mod.reset_image_run_cache(token)

    asyncio.run(exercise())


def test_inflight_image_result_does_not_repopulate_invalidated_cache(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    (vault / "same.png").write_bytes(TINY_PNG_BYTES)
    monkeypatch.setenv("TLB_VISION_ENABLED", "0")
    mock_llm = MagicMock()

    async def exercise():
        entered, resume = asyncio.Event(), asyncio.Event()
        async def invoke(_messages):
            entered.set()
            await resume.wait()
            return AIMessage(content="image")
        mock_llm.ainvoke = AsyncMock(side_effect=invoke)
        monkeypatch.setattr(vision_mod, "get_llm", lambda settings, purpose="default": mock_llm)
        token = vision_mod.bind_image_run_cache()
        try:
            task = asyncio.create_task(vision_mod._async_read_image("same.png", "describe"))
            await entered.wait()
            vision_mod.invalidate_image_run_cache()
            resume.set()
            await task
            await vision_mod._async_read_image("same.png", "describe")
            assert mock_llm.ainvoke.await_count == 2
        finally:
            vision_mod.reset_image_run_cache(token)

    asyncio.run(exercise())
