"""折叠索引必须让模型看出「上次查了什么、返回了什么」。"""

from tlb_agent.voice import read_tools
from tlb_agent.voice.tool_context import PREVIEW_ITEMS, VoiceToolContext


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
