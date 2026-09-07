from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from .inference import InferenceOptions


class Mention(BaseModel):
    path: str
    title: str


class Attachment(BaseModel):
    path: str
    name: str
    mime_type: str


class DeepAnalysisHistoryStage(BaseModel):
    id: str
    title: str = ""
    status: str = ""
    summary: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)


class DeepAnalysisHistoryRun(BaseModel):
    run_id: str
    method: str = ""
    method_display_name: str = ""
    status: str = ""
    summary: str = ""
    unresolved_questions: list[str] = Field(default_factory=list)
    stages: list[DeepAnalysisHistoryStage] = Field(default_factory=list)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    thought: str = ""
    deep_analysis: list[DeepAnalysisHistoryRun] = Field(default_factory=list)
    mentions: list[Mention] = Field(default_factory=list)
    attachments: list[Attachment] = Field(default_factory=list)


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))  # 前端传入 convId，用于关联同一对话内创建的计划
    run_id: str = Field(default_factory=lambda: str(uuid.uuid4()))  # 本次 SSE 前台执行的取消句柄
    thinking_enabled: bool = False
    inference: InferenceOptions = Field(default_factory=InferenceOptions)
    plugin_prompts: list[str] = Field(default_factory=list)
    enabled_skills: list[str] = Field(default_factory=list)
    # Project Workspace 可选上下文（由项目页 AgentPanel 注入）
    project_id: str | None = None
    chapter_id: str | None = None
    context_scope: dict = Field(default_factory=dict)


class ChatTitleRequest(BaseModel):
    messages: list[ChatMessage]


class ChatTitleResponse(BaseModel):
    title: str


class IngestOptions(BaseModel):
    use_playwright: bool = False
    language: str = "zh"
    mode: Literal["summarize", "preserve"] = "summarize"


class IngestRequest(BaseModel):
    source_type: Literal["url", "file"]
    source: str
    options: IngestOptions = Field(default_factory=IngestOptions)


class LLMSummary(BaseModel):
    title: str
    summary: str
    body_markdown: str


class IndexNoteRequest(BaseModel):
    note_id: str
    title: str
    content: str


class IndexDocumentRequest(BaseModel):
    path: str
    title: str
    content: str


class DeleteIndexedDocumentRequest(BaseModel):
    path: str


class NoteDraft(BaseModel):
    title: str
    summary: str
    body: str           # 完整 Markdown（front matter + 正文），供调试
    body_markdown: str  # 纯正文 Markdown，前端用于组装 NoteInput
    source: str


class EpubImportRequest(BaseModel):
    file_path: str
    target_folder: str = ""


class EpubChapterOut(BaseModel):
    title: str
    content: str


class LatexExportRequest(BaseModel):
    note_id: str
    markdown_body: str
    note_title: str
    compiler: Literal["xelatex", "pdflatex"] = "xelatex"
    use_llm_enhance: bool = True
    vault_root: str        # Vault 根目录绝对路径（由 Rust 读后传入）
    note_dir: str          # 笔记所在目录绝对路径
    scratch_dir: str       # agent-scratch 目录（由 Rust 传入）
