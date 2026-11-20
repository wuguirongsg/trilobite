"""语音气泡附件（REQ-COMP-ATTACH）：本轮附件怎么变成模型能读的上下文。

测的是三条边界：能读的只限用户点名的那几份；读不到时说的是实话而不是空白；
预算之外的内容不会撑爆一轮语音的上下文。视觉与文档解析都用替身，
这些测试不该依赖模型凭据或第三方解析器。
"""

import asyncio

from tlb_agent.tools import vision
from tlb_agent.voice import attachments
from tlb_agent.voice.models import DialogueAttachment, DialogueMessage


def message(*files: DialogueAttachment, text: str = "看下这些") -> DialogueMessage:
    return DialogueMessage(role="user", content=text, attachments=list(files))


def file_attachment(path, name=None, mime="text/plain") -> DialogueAttachment:
    return DialogueAttachment(path=str(path), name=name or path.name, mime_type=mime)


def test_text_attachment_content_reaches_the_model(tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("预算 120 万\n交付 12 月 3 日", encoding="utf-8")

    block = asyncio.run(attachments.build_attachment_context([message(file_attachment(note))]))

    assert block is not None
    assert "note.txt" in block
    assert "预算 120 万" in block
    assert "交付 12 月 3 日" in block


def test_image_uses_vision_description(tmp_path, monkeypatch):
    image = tmp_path / "chart.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")

    async def fake(path: str, prompt: str = "") -> str:
        assert prompt  # 没有提示词就没有「描述而不是回答」的约束
        return "### 图片识别结果: chart.png\n\n一张三根柱子的柱状图"

    monkeypatch.setattr(vision, "_async_read_image", fake)
    block = asyncio.run(
        attachments.build_attachment_context([message(file_attachment(image, mime="image/png"))])
    )

    assert block is not None
    assert "chart.png" in block
    assert "柱状图" in block


def test_missing_file_is_reported_and_never_guessed(tmp_path):
    block = asyncio.run(
        attachments.build_attachment_context([message(file_attachment(tmp_path / "gone.pdf", mime="application/pdf"))])
    )

    assert block is not None
    assert "读取失败" in block
    assert "不要猜测" in block


def test_vision_failure_is_reported_verbatim(tmp_path, monkeypatch):
    image = tmp_path / "shot.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")

    async def failing(path: str, prompt: str = "") -> str:
        return "错误: 视觉模型未配置"

    monkeypatch.setattr(vision, "_async_read_image", failing)
    block = asyncio.run(
        attachments.build_attachment_context([message(file_attachment(image, mime="image/png"))])
    )

    assert block is not None
    assert "视觉模型未配置" in block
    assert "读取失败" in block


def test_oversized_file_is_refused_before_reading(tmp_path):
    big = tmp_path / "big.txt"
    big.write_text("x" * (attachments.MAX_FILE_BYTES + 1), encoding="utf-8")

    block = asyncio.run(attachments.build_attachment_context([message(file_attachment(big))]))

    assert block is not None
    assert "文件太大" in block


def test_binary_file_is_not_dumped_as_text(tmp_path):
    blob = tmp_path / "archive.txt"
    blob.write_bytes(b"PK\x03\x04\x00\x00\x00binary")

    block = asyncio.run(attachments.build_attachment_context([message(file_attachment(blob))]))

    assert block is not None
    assert "二进制文件" in block


def test_long_document_is_truncated_within_budget(tmp_path):
    long_doc = tmp_path / "long.md"
    long_doc.write_text("段" * (attachments.DOCUMENT_CHARS + 500), encoding="utf-8")

    block = asyncio.run(attachments.build_attachment_context([message(file_attachment(long_doc))]))

    assert block is not None
    assert "内容已截断" in block
    assert len(block) < attachments.DOCUMENT_CHARS + 1000


def test_only_the_last_user_message_carries_attachments(tmp_path):
    note = tmp_path / "old.txt"
    note.write_text("上一轮的内容", encoding="utf-8")
    messages = [
        message(file_attachment(note), text="第一轮"),
        DialogueMessage(role="assistant", content="好"),
        DialogueMessage(role="user", content="第二轮没带附件"),
    ]

    assert asyncio.run(attachments.build_attachment_context(messages)) is None


def test_no_attachments_means_no_extra_context():
    assert asyncio.run(
        attachments.build_attachment_context([DialogueMessage(role="user", content="在吗")])
    ) is None


def test_attachment_count_is_capped():
    """超过五份的请求在模型层就被拒绝，不靠下游默默忽略。"""
    import pydantic
    import pytest

    files = [
        DialogueAttachment(path=f"/tmp/{index}.txt", name=f"{index}.txt", mime_type="text/plain")
        for index in range(6)
    ]
    with pytest.raises(pydantic.ValidationError):
        DialogueMessage(role="user", content="看", attachments=files)
