import asyncio
from types import SimpleNamespace

from langchain_core.messages import AIMessage, AIMessageChunk

from tlb_agent.agents.research_agent import (
    _BROWSER_OPERATOR_POLICY,
    _LIGHT_SYSTEM_PROMPT,
    _SYSTEM_PROMPT,
    _TINY_SYSTEM_PROMPT,
    _build_capability_guidance,
    _build_context_message,
    _coerce_dsml_tool_calls,
    _find_dsml_start,
    _has_unexecuted_tool_call_text,
    _normalize_dsml_tags,
    _parse_dsml_tool_calls,
    _needs_unbound_project_selection,
    _request_tools,
    _attach_visible_browser_tools,
    _astream_filtered_events,
    _astream_message_with_thought,
    _tool_binding_kwargs,
    _user_text_with_mentions,
    _visible_answer_from_ai_message,
)
from tlb_agent.core.models import ChatMessage, ChatRequest, Mention


def test_unbound_project_selection_only_follows_explicit_task_fact():
    """未绑定会话不再用关键词猜意图：只有 A 派发的任务事实强制先选项目。

    历史实现扫「访问动词 + 项目/仓库/文件名」，于是「开源项目」「AI 深度分析」
    这类日常措辞被判成「要读项目文件」，对话与日程还没开跑就被拦成选项目。
    """
    file_request = ChatRequest(messages=[ChatMessage(
        role="user",
        content="2026-09-10-human-centered-intent-reasoning.md 看下这个需求文档并分析",
    )])
    project_request = ChatRequest(messages=[ChatMessage(
        role="user",
        content="帮我修改这个项目的登录页",
    )])
    plain_question = ChatRequest(messages=[ChatMessage(
        role="user",
        content="解释一下什么是依赖注入",
    )])
    # 公众号运营日程的真实措辞：同时含「分析」与「开源项目」，也不该被拦。
    schedule_like = ChatRequest(messages=[ChatMessage(
        role="user",
        content="每周日写开源项目推荐，另做一篇 AI 深度分析",
    )])

    for req in (file_request, project_request, plain_question, schedule_like):
        assert not _needs_unbound_project_selection(req, req.messages[0].content)

    # A 派发的任务事实仍是确定性门控（模型不得替用户猜项目作用域）。
    a_task = ChatRequest(messages=[ChatMessage(role="user", content="帮我修改这个项目的登录页")])
    a_task._project_access_required = True
    assert _needs_unbound_project_selection(a_task, a_task.messages[0].content)
    a_free = ChatRequest(messages=[ChatMessage(role="user", content="你好")])
    a_free._project_access_required = False
    assert not _needs_unbound_project_selection(a_free, a_free.messages[0].content)

    home_request = ChatRequest(session_id="companion:b:home", messages=project_request.messages)
    assert not _needs_unbound_project_selection(home_request, home_request.messages[0].content)
    home_guidance = _build_capability_guidance([
        SimpleNamespace(name="list_projects"), SimpleNamespace(name="inspect_project"),
        SimpleNamespace(name="read_project_file"),
    ])
    assert "inspect_project" in home_guidance
    assert "read_project_file" in home_guidance
    assert "suggest_project_binding" not in home_guidance


def test_browser_readonly_skips_project_discovery_and_never_gets_tools():
    req = ChatRequest(browser_readonly=True, tool_allowlist=["shell_exec"], messages=[
        ChatMessage(role="user", content="分析本次网页里的测试项目和 README.md 标签")
    ])
    assert not _needs_unbound_project_selection(req, req.messages[0].content)
    tools = [SimpleNamespace(name="shell_exec"), SimpleNamespace(name="read_file")]
    assert _request_tools(req, tools) == []
    ordinary = ChatRequest(messages=req.messages, tool_allowlist=["read_file"])
    assert _request_tools(ordinary, tools) == [tools[1]]
    ordinary.tool_allowlist = None
    ordinary_tools = _request_tools(ordinary, tools)
    assert ordinary_tools[:len(tools)] == tools
    assert [tool.name for tool in ordinary_tools[len(tools):]] == ["speak_text"]


def test_browser_operate_skips_project_discovery_and_never_gets_tools():
    req = ChatRequest(browser_operate=True, tool_allowlist=["shell_exec"], messages=[
        ChatMessage(role="user", content="搜索 项目 README.md 并点击第一条结果")
    ])
    assert not _needs_unbound_project_selection(req, req.messages[0].content)
    tools = [SimpleNamespace(name="shell_exec"), SimpleNamespace(name="read_file")]
    assert _request_tools(req, tools) == []
    # The operator contract is strict JSON, forbids tools and arbitrary JS.
    assert "浏览器操作员" in _BROWSER_OPERATOR_POLICY
    assert '"kind":"act"' in _BROWSER_OPERATOR_POLICY
    assert '"kind":"final"' in _BROWSER_OPERATOR_POLICY
    assert "工具" in _BROWSER_OPERATOR_POLICY


def test_visible_browser_mode_uses_current_conversation_tool():
    tools = [SimpleNamespace(name="playwright_browse"), SimpleNamespace(name="playwright_interact"), SimpleNamespace(name="shell_exec")]
    ordinary = ChatRequest(messages=[ChatMessage(role="user", content="打开网页")])
    assert _attach_visible_browser_tools(ordinary, tools) is tools
    visible = ChatRequest(visible_browser=True, session_id="browser-conversation", messages=ordinary.messages)
    selected = _attach_visible_browser_tools(visible, tools)
    names = [item.name for item in selected]
    # 浏览器模式是追加：全量工具保留，浏览器工具加在后面。
    assert names[:3] == ["playwright_browse", "playwright_interact", "shell_exec"]
    assert "visible_browser" in names and "browser_workflow" in names
    available = _request_tools(visible, selected)
    assert available[:len(selected)] == selected
    assert [tool.name for tool in available[len(selected):]] == ["speak_text"]
    readonly = ChatRequest(visible_browser=True, browser_readonly=True, messages=ordinary.messages)
    assert _request_tools(readonly, _attach_visible_browser_tools(readonly, tools)) == []


def test_parse_deepseek_namespaced_dsml_tool_call():
    content = (
        "我来读取。"
        "<｜DSML｜tool_calls>"
        "<｜DSML｜invoke name=\"read_note\">"
        "<｜DSML｜parameter name=\"path\" string=\"true\">"
        "skills/Marketing Plan.md"
        "</｜DSML｜parameter>"
        "</｜DSML｜invoke>"
        "</｜DSML｜tool_calls>"
    )

    calls = _parse_dsml_tool_calls(content)

    assert len(calls) == 1
    assert calls[0]["name"] == "read_note"
    assert calls[0]["args"] == {"path": "skills/Marketing Plan.md"}
    assert calls[0]["id"].startswith("dsml-")


def test_parse_dsml_supports_slash_inside_namespace_and_json_values():
    content = (
        "<|DSML|function_calls>"
        "<|DSML|invoke name='example_tool'>"
        "<|DSML|parameter name='limit'>3<|DSML|/parameter>"
        "<|DSML|parameter name='enabled'>true<|DSML|/parameter>"
        "<|DSML|/invoke>"
        "<|DSML|/function_calls>"
    )

    calls = _parse_dsml_tool_calls(content)

    assert calls[0]["args"] == {"limit": 3, "enabled": True}


def test_dsml_marker_detection_covers_standard_and_namespaced_forms():
    assert _find_dsml_start("before <tool_calls>") == 7
    assert _find_dsml_start("before <｜DSML｜tool_calls>") == 7
    assert _find_dsml_start("ordinary answer") is None
    assert "<invoke name=\"read_note\">" in _normalize_dsml_tags(
        "<｜DSML｜invoke name=\"read_note\">"
    )


def test_dsml_content_is_coerced_to_standard_ai_message_tool_calls():
    message = AIMessage(content=(
        "<｜DSML｜tool_calls>"
        "<｜DSML｜invoke name=\"read_note\">"
        "<｜DSML｜parameter name=\"path\" string=\"true\">note.md"
        "</｜DSML｜parameter></｜DSML｜invoke></｜DSML｜tool_calls>"
    ))

    converted = _coerce_dsml_tool_calls(message)

    assert converted.content == ""
    assert converted.tool_calls[0]["name"] == "read_note"
    assert converted.tool_calls[0]["args"] == {"path": "note.md"}


def test_at_mention_loads_note_body_into_context(tmp_path, monkeypatch):
    note_dir = tmp_path / "skills"
    note_dir.mkdir()
    (note_dir / "Marketing Plan.md").write_text("marketing body", encoding="utf-8")
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    request = ChatRequest(messages=[ChatMessage(
        role="user",
        content="翻译这篇文章",
        mentions=[Mention(path="skills/Marketing Plan.md", title="Marketing Plan")],
    )])

    context = _build_context_message(request)

    assert context is not None
    assert "【引用笔记正文已加载】Marketing Plan" in context.content
    assert "marketing body" in context.content
    assert "不要再次调用 list_dir/read_file" in context.content


def test_at_mention_is_anchored_next_to_the_user_question():
    message = ChatMessage(
        role="user",
        content="看这篇文章主要讲的什么",
        mentions=[Mention(path="skills/Marketing Plan.md", title="Marketing Plan")],
    )

    text = _user_text_with_mentions(message)

    assert "Marketing Plan（路径：skills/Marketing Plan.md）" in text
    assert "这篇文章 / 这篇笔记 / 该文" in text
    assert "不要声称不知道是哪一篇" in text
    assert text.endswith("【用户问题】\n看这篇文章主要讲的什么")


def test_user_text_without_mentions_is_unchanged():
    message = ChatMessage(role="user", content="普通问题")

    assert _user_text_with_mentions(message) == "普通问题"


def test_local_tool_selection_pass_has_a_tiered_output_budget():
    assert _tool_binding_kwargs("tiny", "llamacpp") == {"max_tokens": 512}
    assert _tool_binding_kwargs("light", "ollama") == {"max_tokens": 1024}
    assert _tool_binding_kwargs("full", "lmstudio") == {"max_tokens": 1536}
    assert _tool_binding_kwargs("full", "openai") == {}


def test_plain_tool_narration_remains_visible_as_thought():
    class FakeLlm:
        async def astream(self, _messages):
            yield AIMessageChunk(content="我会直接阅读你 @ 的 Marketing Plan。")

    async def collect():
        return [
            event
            async for event in _astream_message_with_thought(FakeLlm(), [])
        ]

    events = asyncio.run(collect())
    thoughts = "".join(
        event["content"] for event in events if event["type"] == "thought"
    )
    assert thoughts == "我会直接阅读你 @ 的 Marketing Plan。"


def test_visible_answer_reuses_tool_round_content_instead_of_leaving_bubble_empty():
    message = AIMessage(content="先确认你说的 OPC 是一人公司还是工业协议。")
    assert _visible_answer_from_ai_message(message) == (
        "先确认你说的 OPC 是一人公司还是工业协议。"
    )


def test_visible_answer_never_falls_back_to_reasoning_when_content_empty():
    message = AIMessage(
        content="",
        additional_kwargs={"reasoning_content": "目标市场还不清楚，需要先问用户。"},
    )
    assert _visible_answer_from_ai_message(message) == ""


def test_unexecuted_tool_call_text_is_not_a_final_answer():
    tool_names = {"read_file", "fetch_webpage"}
    model_text = (
        "Let me write the tool calls:\n"
        "1. read_file(path=\"sidecar/tlb_agent/a2ui/catalog.py\")\n"
        "2. fetch_webpage(url=\"https://www.radix-ui.com/themes/docs/components\")"
    )
    assert _has_unexecuted_tool_call_text(model_text, tool_names)
    assert not _has_unexecuted_tool_call_text(
        "read_file 已返回目录内容，以下是核对结果。", tool_names
    )


def test_visible_answer_strips_think_tags_and_dsml():
    message = AIMessage(content=(
        "<think>内部推理</think>"
        "这是给用户的回复。"
        "<tool_calls><invoke name=\"web_search\"></invoke></tool_calls>"
    ))
    assert _visible_answer_from_ai_message(message) == "这是给用户的回复。"


def test_at_mention_prompt_skips_redundant_note_lookup():
    for prompt in (_SYSTEM_PROMPT, _TINY_SYSTEM_PROMPT, _LIGHT_SYSTEM_PROMPT):
        assert "不得再次调用 list_dir/read_file" in prompt
        assert "【引用笔记读取失败】" in prompt
        assert "【引用笔记过长已截取】" in prompt
        assert "mermaid 代码围栏" in prompt


def test_system_prompt_identity_is_trilobite_not_note_assistant():
    for prompt in (_SYSTEM_PROMPT, _TINY_SYSTEM_PROMPT, _LIGHT_SYSTEM_PROMPT):
        assert "你是 Trilobite" in prompt
        assert "认知与行动核心" in prompt
        assert "交互对话模式" in prompt
        assert "感知、推理、规划、行动、验证与记忆" in prompt
        assert "InkAgent" not in prompt
        assert "笔记助手" in prompt


def test_capability_guidance_routes_only_bound_capabilities():
    guidance = _build_capability_guidance([
        SimpleNamespace(name=name)
        for name in (
            "read_file",
            "write_file",
            "edit_file",
            "shell_exec",
            "web_search",
            "analyze_dataset",
            "plot_chart",
            "correlation_matrix",
            "python_repl",
            "create_plan",
            "submit_analysis_outline",
            "submit_analysis_checkpoint",
            "load_skill",
            "load_tool_pack",
        )
    ])

    for route in (
        "代码与文件",
        "研究取证",
        "数据与科学分析",
        "多步骤规划",
        "深度分析",
        "技能",
        "工具包",
    ):
        assert route in guidance
    assert "运行测试、构建或检查命令" in guidance
    assert "analyze_dataset" in guidance
    assert "start_plan" in guidance


def test_capability_guidance_does_not_advertise_unbound_tools():
    guidance = _build_capability_guidance([
        SimpleNamespace(name="read_file"),
        SimpleNamespace(name="python_repl"),
    ])

    assert "工作区文件" in guidance
    assert "数据处理" in guidance
    assert "应用内导航" not in guidance
    assert "数据与科学分析" not in guidance
    assert "create_plan" not in guidance
    assert "submit_analysis_outline" not in guidance
    assert "load_skill" not in guidance
    assert "load_tool_pack" not in guidance


def test_system_prompt_is_compact_and_excludes_legacy_product_workflows():
    assert len(_SYSTEM_PROMPT) < 4000
    assert "不要默认先搜索工作区" in _SYSTEM_PROMPT
    assert "只调一次" not in _SYSTEM_PROMPT
    for legacy_section in (
        "长文本拆分策略",
        "写入工作区文件时的格式规范",
        "创建手写风格视觉笔记",
        "创建程序化视频",
        "场景 P",
        "Z3 逻辑推理",
        "深度分析（系统思考）",
    ):
        assert legacy_section not in _SYSTEM_PROMPT


def test_project_guidance_is_injected_only_for_bound_conversations():
    unbound = _build_context_message(
        ChatRequest(messages=[ChatMessage(role="user", content="查看项目")])
    )
    spoofed_unbound = _build_context_message(
        ChatRequest(
            messages=[ChatMessage(role="user", content="查看项目")],
            project_id="project-1",
            context_scope={"workspace_path": "/not-authoritative"},
        )
    )
    bound = _build_context_message(
        ChatRequest(
            messages=[ChatMessage(role="user", content="查看项目")],
            project_id="project-1",
            context_scope={"project_title": "Trilobite", "workspace_type": "code"},
        ),
        is_project_bound=True,
        project_id="project-1",
        context_scope={"project_title": "Trilobite", "workspace_type": "code"},
    )

    assert unbound is None
    assert spoofed_unbound is None
    assert bound is not None
    assert "【项目工作空间协同环境已挂载】" in bound.content
    assert "update_project_overview" in bound.content
    assert "【项目工作空间协同环境已挂载】" not in _SYSTEM_PROMPT


def test_at_mention_long_note_injects_summary_not_full_body(tmp_path, monkeypatch):
    note_dir = tmp_path / "skills"
    note_dir.mkdir()
    body = "# Skill\n\n" + ("长" * 9000)
    (note_dir / "Big.md").write_text(body, encoding="utf-8")
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    request = ChatRequest(messages=[ChatMessage(
        role="user",
        content="翻译这篇文章",
        mentions=[Mention(path="skills/Big.md", title="Big")],
    )])
    context = _build_context_message(request)
    assert context is not None
    assert "【引用笔记过长已截取】" in context.content
    assert body not in context.content
    assert f"total_chars={len(body)}" in context.content
    assert "read_file" in context.content
    assert "Skill" in context.content
    assert "长" * 10 in context.content


def test_system_prompt_documents_segmented_read_and_edit():
    for prompt in (_SYSTEM_PROMPT, _LIGHT_SYSTEM_PROMPT):
        assert "分段" in prompt or "offset" in prompt
        assert "str_replace" in prompt
        assert "shell" in prompt.lower() or "禁止" in prompt



def test_dsml_detection_covers_drifted_outer_tag_and_namespaced_inner_tags():
    """REQ-77：外层标签漂移成 calls（双全角竖线）时仍须判定为泄漏起点。"""
    assert _find_dsml_start("<｜｜DSML｜｜ calls>") == 0
    assert _find_dsml_start("before <｜｜DSML｜｜ invoke name=\"x\">") == 7
    # 命名空间下的内层标签单独出现也是泄漏起点
    assert _find_dsml_start("before <|DSML|parameter name=\"limit\">") == 7
    # 无命名空间的旧行为保持兼容
    assert _find_dsml_start("before <tool_calls>") == 7
    # 正文里的普通 XML 举例不误判
    assert _find_dsml_start("示例：<invoke name=\"x\"></invoke> 是普通 XML") is None
    assert _find_dsml_start("ordinary answer") is None


def test_drifted_dsml_is_salvaged_into_structured_tool_calls():
    """REQ-77：同一个漂移输入要被救回成结构化 tool_calls，而不是零执行。"""
    content = (
        "我来看一下仓库状态。\n"
        "<｜｜DSML｜｜ calls>"
        "<｜｜DSML｜｜ invoke name=\"shell_exec\">"
        "<｜｜DSML｜｜ parameter name=\"command\" string=\"true\">git status --short"
        "</｜｜DSML｜｜ parameter>"
        "</｜｜DSML｜｜ invoke>"
        "</｜｜DSML｜｜ calls>"
    )

    calls = _parse_dsml_tool_calls(content)

    assert len(calls) == 1
    assert calls[0]["name"] == "shell_exec"
    assert calls[0]["args"] == {"command": "git status --short"}

    converted = _coerce_dsml_tool_calls(AIMessage(content=content))
    assert converted.content == ""
    assert converted.tool_calls[0]["name"] == "shell_exec"


def test_visible_answer_drops_drifted_dsml_block():
    """REQ-77：漂移标记不得进入可见正文。"""
    message = AIMessage(content=(
        "结论如下。"
        "<｜｜DSML｜｜ calls>"
        "<｜｜DSML｜｜ invoke name=\"shell_exec\">"
        "<｜｜DSML｜｜ parameter name=\"command\" string=\"true\">git status"
        "</｜｜DSML｜｜ parameter></｜｜DSML｜｜ invoke></｜｜DSML｜｜ calls>"
    ))

    assert _visible_answer_from_ai_message(message) == "结论如下。"


def test_streaming_filter_drops_drifted_dsml_split_across_chunks():
    """REQ-77：标记跨 chunk 分片时，流式 token 仍不得漏出协议片段。"""
    chunks = [
        "<｜｜DSML",
        "｜｜ calls><｜｜DSML｜｜ invoke name=\"shell_",
        "exec\"><｜｜DSML｜｜ parameter name=\"command\" string=\"true\">git status",
        "</｜｜DSML｜｜ parameter></｜｜DSML｜｜ invoke></｜｜DSML｜｜ calls>",
    ]

    class FakeLlm:
        async def astream(self, _messages):
            yield AIMessageChunk(content="先看结论。")
            for chunk in chunks:
                yield AIMessageChunk(content=chunk)

    async def collect():
        return [event async for event in _astream_filtered_events(FakeLlm(), [])]

    events = asyncio.run(collect())
    visible = "".join(
        event.get("content", "") for event in events if event["type"] == "token"
    )

    assert visible == "先看结论。"
    assert "DSML" not in visible
    assert "invoke" not in visible


def test_narration_thought_stream_drops_drifted_dsml():
    """REQ-77：旁白（思考过程）走同一套截断，漂移标记不能从过程里漏出。"""
    class FakeLlm:
        async def astream(self, _messages):
            yield AIMessageChunk(content="我先看结论。")
            yield AIMessageChunk(content="<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke")
            yield AIMessageChunk(content=" name=\"shell_exec\"></｜｜DSML｜｜ calls>")

    async def collect():
        return [event async for event in _astream_message_with_thought(FakeLlm(), [])]

    events = asyncio.run(collect())
    narration = "".join(
        event["content"]
        for event in events
        if event["type"] == "thought" and event.get("source") == "agent_narration"
    )

    assert narration == "我先看结论。"
