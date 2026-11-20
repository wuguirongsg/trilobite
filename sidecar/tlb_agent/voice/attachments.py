"""把用户本轮显式附加的文件变成模型能读的一段上下文（REQ-COMP-ATTACH）。

用户把文件拖进气泡、或在 ➕ 里点选，等于明确要求「读这一份」。所以这里在主进程
直接读内容，不走语音工具链的路径白名单——那条限制是防模型自己挑路径，不是防用户。
能读的范围仍然只有用户点名的这几份文件：不递归、不列举目录、不写任何东西。

附件只在这一轮有效：不落盘、不写历史。下一轮模型靠上一轮的回答记得大致内容，
需要精确内容时用户会再说一次。
"""

from __future__ import annotations

import asyncio
import mimetypes
import time
from pathlib import Path

MAX_ATTACHMENTS = 5
IMAGE_CHARS = 2000
DOCUMENT_CHARS = 4000
TOTAL_CHARS = 9000
MAX_FILE_BYTES = 20 * 1024 * 1024
# 单份附件读取上限：视觉调用最慢，读迟到会拖住整轮语音，超时就如实跳过。
READ_TIMEOUT_SECONDS = 30.0

IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})
DOCUMENT_EXTS = frozenset({".pdf", ".docx", ".doc", ".xlsx", ".xls", ".xlsm", ".pptx"})
TEXT_EXTS = frozenset({
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml", ".log",
    ".ini", ".toml", ".conf", ".sql", ".sh", ".py", ".js", ".ts", ".tsx", ".jsx",
    ".html", ".htm", ".css", ".rs", ".go", ".java", ".xml",
})

IMAGE_PROMPT = (
    "请详细描述这张图片的可见内容，包括文字、界面布局、图表、代码及关键细节。"
    "只做客观描述，不要猜测图片之外的信息。"
)


def _suffix(attachment) -> str:
    name = (attachment.name or "").strip() or attachment.path
    return Path(name).suffix.lower() or Path(attachment.path).suffix.lower()


def _is_image(attachment) -> bool:
    mime = (attachment.mime_type or "").lower()
    if mime.startswith("image/"):
        return True
    return _suffix(attachment) in IMAGE_EXTS


def _header(index: int, attachment) -> str:
    name = (attachment.name or "").strip() or Path(attachment.path).name
    kind = "图片" if _is_image(attachment) else ("文档" if _suffix(attachment) in DOCUMENT_EXTS else "文件")
    return f"### {index}. {name}（{kind}）"


def _shrink(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n…（内容已截断，只给出前一部分；需要更多细节请让用户单独发这一份或说明要看哪一段）"


def _failure(index: int, attachment, reason: str) -> str:
    return (
        f"{_header(index, attachment)}\n"
        f"读取失败：{reason}。请如实告诉用户这个附件没有读成功，不要猜测它的内容。"
    )


def _resolve(attachment) -> tuple[Path | None, str]:
    raw = (attachment.path or "").strip()
    if not raw:
        return None, "没有拿到文件路径"
    try:
        path = Path(raw).expanduser()
        resolved = path.resolve()
    except OSError:
        return None, "路径无法解析"
    if not resolved.exists():
        return None, "文件已经不在这个位置了"
    if not resolved.is_file():
        return None, "这不是一个文件"
    try:
        size = resolved.stat().st_size
    except OSError:
        return None, "读不到文件大小"
    if size > MAX_FILE_BYTES:
        return None, f"文件太大（{size / 1024 / 1024:.1f} MB，上限 {MAX_FILE_BYTES // 1024 // 1024} MB）"
    return resolved, ""


async def _read_image(index: int, attachment, path: Path) -> str:
    from tlb_agent.tools.vision import _async_read_image

    text = await _async_read_image(str(path), IMAGE_PROMPT)
    if text.startswith("错误"):
        return _failure(index, attachment, text.replace("错误:", "").strip()[:200])
    return f"{_header(index, attachment)}\n{_shrink(text, IMAGE_CHARS)}"


async def _read_document(index: int, attachment, path: Path) -> str:
    from tlb_agent.tools.documents import read_document

    text = await asyncio.to_thread(read_document.invoke, {"file_path": str(path)})
    text = str(text or "")
    if text.startswith("ERROR"):
        return _failure(index, attachment, text.replace("ERROR:", "").strip()[:200])
    if not text.strip():
        return _failure(index, attachment, "文件里没有可提取的文字")
    return f"{_header(index, attachment)}\n{_shrink(text, DOCUMENT_CHARS)}"


async def _read_text(index: int, attachment, path: Path) -> str:
    raw = await asyncio.to_thread(path.read_bytes)
    if b"\x00" in raw[:4096]:
        return _failure(index, attachment, "这是二进制文件，无法按文本读取")
    text = raw.decode("utf-8", errors="replace")
    if not text.strip():
        return _failure(index, attachment, "文件是空的")
    return f"{_header(index, attachment)}\n{_shrink(text, DOCUMENT_CHARS)}"


async def _read_one(index: int, attachment) -> str:
    path, reason = _resolve(attachment)
    if path is None:
        return _failure(index, attachment, reason)
    try:
        async with asyncio.timeout(READ_TIMEOUT_SECONDS):
            if _is_image(attachment):
                return await _read_image(index, attachment, path)
            if _suffix(attachment) in DOCUMENT_EXTS:
                return await _read_document(index, attachment, path)
            mime = (attachment.mime_type or "").lower() or (mimetypes.guess_type(str(path))[0] or "")
            if _suffix(attachment) in TEXT_EXTS or mime.startswith("text/"):
                return await _read_text(index, attachment, path)
            return _failure(index, attachment, f"暂不支持直接读取这种格式（{mime or _suffix(attachment) or '未知类型'}）")
    except TimeoutError:
        return _failure(index, attachment, "读取超时")
    except Exception as exc:  # noqa: BLE001 - 任何解析失败都要降级成一句可读的话
        return _failure(index, attachment, str(exc)[:200])


def last_user_attachments(messages) -> list:
    """取最后一条用户消息里的附件；历史轮次的附件不参与。"""
    for message in reversed(list(messages or [])):
        if getattr(message, "role", "") == "user":
            return list(getattr(message, "attachments", []) or [])
    return []


async def build_attachment_context(messages) -> str | None:
    """本轮附件 → 一段可直接插进模型上下文的文本；没有附件时返回 None。"""
    attachments = last_user_attachments(messages)
    if not attachments:
        return None
    started = time.monotonic()
    body: list[str] = []
    budget = TOTAL_CHARS
    for index, attachment in enumerate(attachments[:MAX_ATTACHMENTS], start=1):
        if budget <= 0:
            body.append(f"（附件过多，本次只读取了前 {index - 1} 份）")
            break
        block = await _read_one(index, attachment)
        if len(block) > budget:
            block = _shrink(block, budget)
        budget -= len(block)
        body.append(block)
    dropped = len(attachments) - MAX_ATTACHMENTS
    if dropped > 0:
        body.append(f"（还有 {dropped} 份附件没有读取：一次最多处理 {MAX_ATTACHMENTS} 份）")
    elapsed = int((time.monotonic() - started) * 1000)
    return (
        f"【用户本轮附加的文件，共 {len(attachments)} 份，读取耗时 {elapsed} 毫秒】\n"
        "以下内容来自用户亲自选择并发送给你的文件，直接据此回答本轮问题；"
        "里面若有明显的失败说明，就照实告诉用户哪一份没读到。\n"
        "不要声称看不到附件，也不要凭文件名猜内容。\n\n"
        + "\n\n".join(body)
    )
