from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr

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


class ChatToolTrace(BaseModel):
    name: str
    input: dict = Field(default_factory=dict)
    output: str = ""
    status: str = ""
    # 历史消息可能仍带已退役的 source 字段；pydantic 默认忽略未知字段，
    # 因此旧会话可正常反序列化。


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    thought: str = ""
    deep_analysis: list[DeepAnalysisHistoryRun] = Field(default_factory=list)
    mentions: list[Mention] = Field(default_factory=list)
    attachments: list[Attachment] = Field(default_factory=list)
    tool_trace: list[ChatToolTrace] = Field(default_factory=list)
    # L2 提交型交互：本回合是在界面上「提交」时带的结构化载荷（surface/组件/修订/动作/字段）。
    # 类型刻意保持 dict，不引入 a2ui 的类型：core 不反向依赖 a2ui 包（其 __init__ 会连带
    # 导入 langchain，会成环），校验由准入处 a2ui.action.parse_ui_action 完成。
    # 模型读到的内容由 a2ui.action.project_ui_action_payload 从本字段派生，见设计文档 §11。
    ui_action: dict | None = None


class ChatRequest(BaseModel):
    # Trusted voice-run adapter only; never accepted from an HTTP request body.
    _voice_context: object | None = PrivateAttr(default=None)
    # Internal snapshot: callers cannot submit a pre-resolved admission target.
    _run_llm_config: dict | None = PrivateAttr(default=None)
    _b_react_report: str = PrivateAttr(default="")
    # Internal B envelopes include history and autonomous goals. Project intent
    # checks must use the current trigger instead of that background context.
    _project_selection_text: str | None = PrivateAttr(default=None)
    # A 的任务由 B 派发：项目需求按任务事实（objective/success_signal + 任务
    # 是否固定 project_id）判定，不由委托正文里的措辞推断。None 表示沿用文本启发式。
    _project_access_required: bool | None = PrivateAttr(default=None)
    messages: list[ChatMessage]
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))  # 前端传入 convId，用于关联同一对话内创建的计划
    run_id: str = Field(default_factory=lambda: str(uuid.uuid4()))  # 本次 SSE 前台执行的取消句柄
    turn_id: str = ""  # 同一对话内的回合标识；重复请求据此幂等
    inference: InferenceOptions = Field(default_factory=InferenceOptions)
    # 对话级模型绑定：该对话本回合应使用的模型覆盖（内联快照）。
    # 缺省或 None 时回落服务端全局配置。由前端随请求下发（下一轮生效）。
    llm_override: dict | None = None
    plugin_prompts: list[str] = Field(default_factory=list)
    enabled_skills: list[str] = Field(default_factory=list)
    # Project Workspace 可选上下文（由项目页 AgentPanel 注入）
    project_id: str | None = None
    chapter_id: str | None = None
    context_scope: dict = Field(default_factory=dict)
    # 运行来源：user=用户回合；companion_loop=伙伴自循环内部轮次；
    # inner_b=伙伴 B 的 ReAct 轮次；inner_b_recon=旧版 B 的只读取证轮次；
    # inner_a=内在智能体派给伙伴 A 的执行轮次。
    # 非 user 来源的内部指令不进入用户对话历史，且由控制器过滤内部 done。
    origin: Literal["user", "companion_loop", "inner_b", "inner_b_recon", "inner_a"] = "user"
    # 工具白名单（按工具名过滤）。None 表示不额外限制。
    tool_allowlist: list[str] | None = None
    # 限制型模式：浏览器右栏仅分析显式附带的证据，不访问项目或执行工具。
    # 不授予能力；即使调用方给出 allowlist，也强制无工具。
    browser_readonly: bool = False
    # 浏览器操作员模式：宿主驱动的单步决策轮次。同样强制无工具、不访问项目，
    # 但改用操作员提示词，要求模型只输出一个 JSON 动作或最终答复。
    browser_operate: bool = False
    # 用户显式启用独立可见 Playwright 会话；现有 research_agent 获得同对话工具。
    visible_browser: bool = False


class ChatTitleRequest(BaseModel):
    messages: list[ChatMessage]


class ChatTitleResponse(BaseModel):
    title: str


class IndexNoteRequest(BaseModel):
    note_id: str
    title: str
    content: str
    # REQ-62：索引落桶的目标项目；空表示沿用进程/run 解析出的项目。
    project_id: str = ""


class IndexDocumentRequest(BaseModel):
    path: str
    title: str
    content: str
    project_id: str = ""


class DeleteIndexedDocumentRequest(BaseModel):
    path: str
    project_id: str = ""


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
