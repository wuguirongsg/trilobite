"""折叠索引必须让模型看出「上次查了什么、返回了什么」。"""

import json
from langchain_core.messages import ToolMessage

from tlb_agent.voice import read_tools
from tlb_agent.voice.tool_context import PREVIEW_ITEMS, RECENT_CHARS, VoiceToolContext


def _call(name: str, args: dict, call_id: str = "call-0") -> dict:
    return {"name": name, "args": args, "id": call_id}


def _search_result() -> dict:
    return {"ok": True, "hits": [
        {"title": "语音延迟排查记录", "url": "https://example.com/a"},
        {"title": "前缀缓存与首字延迟", "url": "https://example.com/b"},
        {"title": "第三条标题", "url": "https://example.com/c"},
        {"title": "超出预览上限的标题", "url": "https://example.com/d"},
    ]}


def _folded_index(context: VoiceToolContext) -> str:
    messages, has_index, _ = context.model_messages()
    assert has_index, "预期至少有一批记录被折叠进索引"
    return str(messages[0].content)


def test_async_file_completion_keeps_all_script_parts_and_original_arguments():
    context = VoiceToolContext({"read_file"})
    for index in range(3):
        task_id = f"part-{index}"
        args = {"path": "deck.script.md", "offset": index * 80 + 1, "limit": 80}
        context.append([_call("read_file", args, task_id)],
                       [{"tool_task_id": task_id, "tool_name": "read_file", "status": "running", "result": None}])
        context.receipts([{"tool_task_id": task_id, "tool_name": "read_file", "status": "succeeded",
                           "scope_revision": 1, "result": json.dumps({"ok": True, "data": {
                               "content": f"SCRIPT-PART-{index}-" * 30, "offset": args["offset"],
                               "content_hash": "same-file", "next_line": args["offset"] + 80 if index < 2 else None,
                               "next_char_offset": 0, "total_lines": 234}})}], task_id)
    for index in range(4):
        context.append([_call("calculator", {"expression": str(index)}, f"other-{index}")], [{"ok": True}])
    messages, _, chars = context.model_messages()
    body = "\n".join(str(m.content) for m in messages if isinstance(m, ToolMessage))
    assert all(f"SCRIPT-PART-{index}-" in body for index in range(3))
    assert chars <= RECENT_CHARS + 5000
    file_calls = [call for m in messages for call in getattr(m, "tool_calls", []) if call["name"] == "read_file"]
    assert [call["args"]["offset"] for call in file_calls] == [1, 81, 161]
    assert len([r for r in context.records if r.receipt.get("tool_task_id", "").startswith("part-")]) == 3


def test_folded_file_receipt_preserves_nonempty_counts_and_paging_without_old_text():
    context = VoiceToolContext({"read_file"})
    context.append([_call("read_file", {"path": "script.md", "offset": 81, "limit": 80, "char_offset": 0})],
                   [{"tool_task_id": "large", "tool_name": "read_file", "status": "succeeded",
                     "result": json.dumps({"ok": True, "data": {"content": "PRIVATE-SCRIPT" * 2000,
                         "content_hash": "revision-a", "offset": 81, "next_line": None,
                         "next_char_offset": 0, "total_lines": 234, "truncated": False}})}])
    entry = json.loads(_folded_index(context).splitlines()[1])
    assert entry["offset"] == 81 and entry["limit"] == 80
    assert entry["result_ref"]["data"]["content_chars"] == 28000
    assert entry["result_ref"]["data"]["next_line"] is None
    assert "PRIVATE-SCRIPT" not in str(entry)


def test_retained_script_is_removed_when_scope_revision_changes():
    context = VoiceToolContext({"read_file"})
    context.append([_call("read_file", {"path": "script.md"})],
                   [{"tool_name": "read_file", "tool_task_id": "old-job", "scope_revision": 1,
                     "result": json.dumps({"ok": True, "data": {"content": "OLD-PROJECT-SCRIPT"}})}])
    record_id = context.records[0].record_id
    messages, _, _ = context.model_messages(scope_revision=2)
    assert not messages
    assert context.read(record_id, "result", 0)["error"] == "context_record_unavailable"


def test_folded_index_keeps_query_argument_and_result_preview():
    context = VoiceToolContext(set())
    context.append([_call("search_conversation_history", {"query": "语音首字延迟"})], [_search_result()])
    # 再补三批，把第一批挤出「最近批次」窗口，迫使其折叠进索引。
    for index in range(3):
        context.append([_call("read_conversation_history", {"session_id": f"s{index}"}, f"call-{index + 1}")],
                       [{"ok": True, "messages": []}])

    content = _folded_index(context)
    assert "语音首字延迟" in content, "索引里必须有调用参数，否则模型会重复检索"
    assert "语音延迟排查记录" in content, "索引里必须能看到结果标题"
    assert "超出预览上限的标题" not in content, f"预览最多 {PREVIEW_ITEMS} 条"


def test_long_argument_survives_as_excerpt():
    context = VoiceToolContext(set())
    long_path = "项目/" + "深层目录/" * 60 + "文件.md"
    context.append([_call("read_document", {"file_path": long_path})], [{"ok": True}])
    for index in range(3):
        context.append([_call("list_dir", {"path": f"d{index}"}, f"call-{index + 1}")], [{"ok": True}])

    content = _folded_index(context)
    assert "file_path_excerpt" in content, "超长路径应按 excerpt 保留而不是整条丢弃"


def test_scoped_result_keeps_no_cached_preview():
    context = VoiceToolContext({"inspect_screen"})
    context.append([_call("inspect_screen", {"prompt": "看屏幕"})],
                   [{"ok": True, "hits": [{"title": "旧标题"}]}])
    for index in range(3):
        context.append([_call("list_dir", {"path": f"d{index}"}, f"call-{index + 1}")], [{"ok": True}])

    content = _folded_index(context)
    assert "旧标题" not in content, "范围性工具需重新核对，不能沿用旧标题"


def test_tool_schemas_are_sorted_by_name():
    names = frozenset({"web_search", "calculator", "list_dir"})
    ordered = [entry["function"]["name"] for entry in read_tools.tool_schemas(names=names)]
    assert ordered == sorted(ordered)


def test_ordered_schemas_keep_exact_order():
    order = ["current_time", "calculator", "list_dir"]
    assert [s["function"]["name"] for s in read_tools.tool_schemas(names=order)] == order


def test_unordered_schemas_are_sorted():
    names = frozenset({"current_time", "calculator", "list_dir"})
    ordered = [s["function"]["name"] for s in read_tools.tool_schemas(names=names)]
    assert ordered == sorted(ordered)


def test_appending_a_tool_keeps_the_existing_prefix():
    """新包只能追加到尾部：既有工具的位置一动，tool schema 段就整段换掉，前缀缓存全废。"""
    core = ["load_tool_pack", "current_time", "calculator"]
    before = [s["function"]["name"] for s in read_tools.tool_schemas(names=core)]
    after = [s["function"]["name"]
             for s in read_tools.tool_schemas(names=core + ["list_dir", "read_file"])]
    assert after[:len(before)] == before
