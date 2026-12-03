"""文档采集工具：读取本地文件，返回纯文本或 Markdown 预览内容。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from langchain_core.tools import tool


def extract_pdf_text(file_path: str, *, with_page_markers: bool = False) -> str:
    """读取本地 PDF 文件，返回可复制的文本内容。"""
    from pypdf import PdfReader

    reader = PdfReader(file_path)
    pages: list[str] = []
    for index, page in enumerate(reader.pages, 1):
        text = (page.extract_text() or "").strip()
        if not text:
            continue
        pages.append(f"## Page {index}\n\n{text}" if with_page_markers else text)
    return "\n\n".join(pages)


def extract_word_markdown(file_path: str) -> str:
    """读取本地 Word (.docx) 文件，返回 Markdown 化预览。"""
    from docx import Document

    doc = Document(file_path)
    parts: list[str] = []

    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style_name = (paragraph.style.name if paragraph.style else "").lower()
        if style_name.startswith("heading"):
            level_text = style_name.replace("heading", "").strip()
            try:
                level = max(1, min(6, int(level_text)))
            except ValueError:
                level = 2
            parts.append(f"{'#' * level} {text}")
        elif "list bullet" in style_name:
            parts.append(f"- {text}")
        elif "list number" in style_name:
            parts.append(f"1. {text}")
        else:
            parts.append(text)

    for table in doc.tables:
        rows: list[list[str]] = []
        for row in table.rows:
            rows.append([cell.text.strip().replace("\n", " ") for cell in row.cells])
        if not rows:
            continue
        column_count = max(len(row) for row in rows)
        normalized = [row + [""] * (column_count - len(row)) for row in rows]
        header = normalized[0]
        parts.append("| " + " | ".join(header) + " |")
        parts.append("| " + " | ".join(["---"] * column_count) + " |")
        for row in normalized[1:]:
            parts.append("| " + " | ".join(row) + " |")

    return "\n\n".join(parts)


def _slide_notes(slide: Any) -> str:
    """取该页的演讲者备注正文；没有备注页或读取失败都返回空串。"""
    try:
        if not slide.has_notes_slide:
            return ""
        frame = slide.notes_slide.notes_text_frame
        return (frame.text or "").strip() if frame is not None else ""
    except Exception:  # noqa: BLE001 - 备注是附加信息，坏了不该影响整篇读取
        return ""


def _script_hint(file_path: Any) -> str:
    """同目录存在 ``<stem>.script.md`` 时提示一句：那是口播稿，比页面文字更适合讲。

    只报告文件是否存在，不代读者读取——内容仍要走 read_document，避免出现
    第二条读取通道，讲稿和正文各说一套。
    """
    try:
        path = Path(file_path)
        script = path.with_name(path.stem + ".script.md")
        if script.is_file():
            return (f"\n\n[讲稿] 同目录存在 {script.name}：这是口播稿，"
                    f"正式演讲优先读它，按页取用。")
    except Exception:  # noqa: BLE001 - 只是附加提示
        return ""
    return ""


def extract_pptx_text(file_path: Any, *, include_notes: bool = True) -> str:
    """读取 PowerPoint (.pptx) 文件，返回带幻灯片标记的文本。

    默认附带该页的演讲者备注，前缀 ``[演讲者备注]``：发布会式讲解要的是讲稿，
    页上文字只是要点，缺了备注模型就只能照着页面念。
    """
    from pptx import Presentation

    presentation = Presentation(file_path)
    slides: list[str] = []
    for index, slide in enumerate(presentation.slides, 1):
        texts = [
            shape.text.strip()
            for shape in slide.shapes
            if shape.has_text_frame and shape.text.strip()
        ]
        block = [f"### Slide {index}"]
        if texts:
            block.append("\n".join(texts))
        if include_notes:
            notes = _slide_notes(slide)
            if notes:
                block.append(f"[演讲者备注]\n{notes}")
        if len(block) > 1:
            slides.append("\n".join(block))
    return "\n\n".join(slides)


def extract_excel_csv(file_path: str, sheet: str | None = None) -> str:
    """读取 Excel 各 Sheet 为 CSV 文本；指定 sheet 时只返回该表。"""
    import openpyxl

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        targets = list(wb.worksheets)
        if sheet:
            by_name = {ws.title.casefold(): ws for ws in wb.worksheets}
            target = by_name.get(sheet.strip().casefold())
            if target is None:
                names = ", ".join(ws.title for ws in wb.worksheets)
                return f"ERROR: 未找到工作表 '{sheet}'，可用：{names}"
            targets = [target]
        parts: list[str] = []
        for ws in targets:
            rows: list[str] = []
            for row in ws.iter_rows(values_only=True):
                cells = [str(c) if c is not None else "" for c in row]
                rows.append(",".join(cells))
            if rows:
                parts.append(f"## {ws.title}\n" + "\n".join(rows))
        return "\n\n".join(parts)
    finally:
        wb.close()


@tool
def read_document(file_path: str, sheet: str | None = None) -> str:
    """读取本地文档并返回文本，按扩展名自动选择解析器。

    PDF→全文纯文本；.docx→Markdown（含表格）；.xlsx/.xls→各 Sheet 的 CSV
    （用 sheet 参数只取一张表）；.pptx→分页文字并附演讲者备注；其他→纯文本原文。
    返回结构随文件类型而不同：表格类返回 CSV，其余返回连续文本。
    """
    suffix = Path(file_path).suffix.lower()
    try:
        if suffix == ".pdf":
            return extract_pdf_text(file_path)
        if suffix == ".docx":
            return extract_word_markdown(file_path)
        if suffix in {".xlsx", ".xls", ".xlsm"}:
            return extract_excel_csv(file_path, sheet)
        if suffix == ".pptx":
            return extract_pptx_text(file_path)
        if suffix == ".doc":
            return "ERROR: 不支持旧版 .doc，请先另存为 .docx"
        return Path(file_path).read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"ERROR: {e}"


@tool
def read_pdf(file_path: str) -> str:
    """读取本地 PDF 文件，返回全文纯文本。"""
    try:
        return extract_pdf_text(file_path)
    except Exception as e:
        return f"ERROR: {e}"


@tool
def read_word(file_path: str) -> str:
    """读取本地 Word (.docx) 文件，返回全文纯文本（保留段落换行）。"""
    try:
        return extract_word_markdown(file_path)
    except Exception as e:
        return f"ERROR: {e}"


@tool
def read_excel(file_path: str) -> str:
    """读取本地 Excel (.xlsx/.xls) 文件，返回各 Sheet 的 CSV 格式文本。

    已并入 read_document，保留本工具仅为兼容旧调用。
    """
    try:
        return extract_excel_csv(file_path)
    except Exception as e:
        return f"ERROR: {e}"


@tool
def read_pptx(file_path: str) -> str:
    """读取本地 PowerPoint (.pptx) 文件，返回各幻灯片文字内容。

    每页附 `[演讲者备注]` 段落（PPT 里写的演讲者备注）。要按发布会/演讲的方式讲，
    先看备注：那是口播词，页上文字只是要点。
    """
    try:
        return extract_pptx_text(file_path) + _script_hint(file_path)
    except Exception as e:
        return f"ERROR: {e}"


@tool
def read_text(file_path: str) -> str:
    """读取本地纯文本文件（.txt / .md / .csv 等），返回原始内容。"""
    try:
        return Path(file_path).read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"ERROR: {e}"
