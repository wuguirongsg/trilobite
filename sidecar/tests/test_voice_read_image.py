"""语音侧 read_image（REQ-205）：路径边界与失败如实回报。

视觉模型被替换掉，测的是「哪些路径允许读、读不到时怎么说」——
这两件事决定它会不会变成一条绕过文件边界的读通路。
"""

import asyncio

from tlb_agent.tools import vision
from tlb_agent.voice.read_tools import VoiceReadTools
from tlb_agent.voice.tool_tasks import QueryScope


def tools() -> VoiceReadTools:
    # read_image 不依赖实例状态（不走 worker、不读 session），直接绕过 __init__。
    return VoiceReadTools.__new__(VoiceReadTools)


def scope(tmp_path) -> QueryScope:
    return QueryScope(1, "project", (str(tmp_path),))


def test_reads_image_inside_project_and_returns_description(tmp_path, monkeypatch):
    (tmp_path / "chart.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    async def fake(path: str, prompt: str = "") -> str:
        return f"### 图片识别结果: {path.rsplit('/', 1)[-1]}\n\n一张柱状图"

    monkeypatch.setattr(vision, "_async_read_image", fake)
    result = asyncio.run(tools().read_image({"path": "chart.png"}, scope(tmp_path)))
    assert result["ok"] is True
    assert "柱状图" in result["result"]
    assert result["path"].endswith("chart.png")


def test_rejects_path_outside_scope(tmp_path, monkeypatch):
    async def fake(path: str, prompt: str = "") -> str:
        raise AssertionError("越界路径不该读到文件")

    monkeypatch.setattr(vision, "_async_read_image", fake)
    result = asyncio.run(tools().read_image({"path": "/etc/hosts"}, scope(tmp_path)))
    assert result["ok"] is False
    assert result["error"] == "path_outside_scope"


def test_reports_missing_image_without_calling_vision(tmp_path, monkeypatch):
    async def fake(path: str, prompt: str = "") -> str:
        raise AssertionError("文件不存在时不该调用视觉模型")

    monkeypatch.setattr(vision, "_async_read_image", fake)
    result = asyncio.run(tools().read_image({"path": "missing.png"}, scope(tmp_path)))
    assert result["ok"] is False
    assert result["error"] == "image_not_found"


def test_reports_vision_failure_instead_of_empty_description(tmp_path, monkeypatch):
    (tmp_path / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    async def fake(path: str, prompt: str = "") -> str:
        return "错误: 视觉识别失败: 未配置模型"

    monkeypatch.setattr(vision, "_async_read_image", fake)
    result = asyncio.run(tools().read_image({"path": "shot.png"}, scope(tmp_path)))
    assert result["ok"] is False
    assert result["error"] == "vision_failed"
    assert "未配置模型" in result["message"]
