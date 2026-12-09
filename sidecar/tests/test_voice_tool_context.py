"""Full voice evidence survives planning rounds and threshold compression."""
import json
from langchain_core.messages import ToolMessage

from tlb_agent.voice import read_tools
from tlb_agent.voice.tool_context import VoiceToolContext


def _call(name, args, call_id="call-0"):
    return {"name": name, "args": args, "id": call_id}


def _body(context):
    messages, _, _ = context.model_messages()
    return "\n".join(str(m.content) for m in messages)


def test_all_results_and_arguments_survive_more_than_three_batches():
    context = VoiceToolContext({"list_mcp_tools", "call_mcp_tool"})
    schema = {"type": "object", "properties": {"pid": {"type": "integer"}}, "required": ["pid"]}
    context.append([_call("list_mcp_tools", {"server_id": "desktop", "tool": "click"}, "describe")],
                   [{"ok": True, "tool_ref": "stable", "input_schema": schema, "service_instructions": "use AX"}])
    context.append([_call("call_mcp_tool", {"tool_ref": "stable", "arguments": {"pid": 42}}, "click")],
                   [{"ok": False, "error": "mcp_tool_error", "result": "element not found", "scope_revision": 1}])
    for n in range(20):
        context.append([_call("calculator", {"expression": str(n)}, str(n))], [{"ok": True, "result": n}])
    messages, compressed, _ = context.model_messages(scope_revision=1)
    assert not compressed
    results = {m.tool_call_id: json.loads(m.content) for m in messages if isinstance(m, ToolMessage)}
    assert results["describe"]["input_schema"] == schema
    assert results["click"]["result"] == "element not found"
    assert len(results) == 22
    assert context.read(context.records[1].record_id, "result", 0)["ok"]


def test_large_file_body_and_complete_parameters_are_not_folded():
    context = VoiceToolContext({"read_file"})
    content = "PRIVATE-SCRIPT" * 3000
    path = "项目/" + "目录/" * 100 + "script.md"
    context.append([_call("read_file", {"path": path, "offset": 81})],
                   [{"tool_task_id": "large", "tool_name": "read_file", "status": "succeeded",
                     "scope_revision": 1, "result": {"content": content, "next_line": None}}])
    for n in range(5):
        context.append([_call("calculator", {"expression": str(n)}, str(n))], [{"ok": True}])
    assert content in _body(context)
    messages, _, _ = context.model_messages()
    calls = [c for m in messages for c in getattr(m, "tool_calls", [])]
    assert calls[0]["args"]["path"] == path


def test_terminal_receipt_updates_original_and_handle_restore_does_not_erase_body():
    context = VoiceToolContext({"read_file"})
    context.append([_call("read_file", {"path": "deck.script.md"}, "read")],
                   [{"tool_task_id": "job", "tool_name": "read_file", "status": "running"}])
    terminal = {"tool_task_id": "job", "tool_name": "read_file", "status": "succeeded",
                "scope_revision": 1, "result": "FULL-SCRIPT" * 1000}
    context.receipts([terminal], "done")
    context.receipts([{**terminal, "result": None, "requires_scope_check": True}], "next-utterance")
    assert len(context.records) == 1 and "FULL-SCRIPT" in _body(context)
    assert json.loads(context.records[0].arguments) == {"path": "deck.script.md"}


def test_scope_revision_change_invalidates_raw_records_and_summary():
    context = VoiceToolContext({"read_file"})
    context.append([_call("read_file", {"path": "secret"})],
                   [{"scope_revision": 1, "result": "OLD-PROJECT"}])
    record_id = context.records[0].record_id
    context.summary = "OLD-PROJECT summary"
    messages, _, _ = context.model_messages(scope_revision=2)
    assert not messages
    assert not context.summary
    assert context.read(record_id, "result", 0)["error"] == "context_record_unavailable"


def test_threshold_summary_keeps_contracts_unknown_actions_and_raw_history_readable():
    context = VoiceToolContext({"list_mcp_tools", "call_mcp_tool"})
    for n in range(10):
        result = {"ok": True, "result": "large evidence " * 300}
        name = "calculator"
        if n == 0:
            name, result = "list_mcp_tools", {"ok": True, "input_schema": {"required": ["pid"]}, "tool_ref": "ref"}
        if n == 1:
            name, result = "call_mcp_tool", {"ok": False, "submission_status": "unknown", "result": "UNKNOWN-ACTION"}
        context.append([_call(name, {}, str(n))], [result])
    raw = context.records[2]
    plan = context.compression_input(20000)
    assert plan
    source, through, signature = plan
    assert "UNKNOWN-ACTION" not in str(source)
    assert context.apply_summary("Earlier evidence checked; next step remains.", through, signature)
    messages, compressed, _ = context.model_messages()
    assert compressed
    kept = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    assert {"0", "1", "7", "8", "9"} <= kept
    assert "2" not in kept
    assert context.read(raw.record_id, "result", 0)["text"] == raw.result[:4000]
    assert len(context.records) == 10


def test_empty_or_stale_summary_never_replaces_evidence():
    context = VoiceToolContext(set())
    for n in range(8):
        context.append([_call("calculator", {}, str(n))], [{"ok": True, "result": "original"}])
    _, through, signature = context.compression_input(10000)
    assert not context.apply_summary("", through, signature)
    assert not context.apply_summary("summary", through, (("missing", "stale"),))
    assert "original" in _body(context) and not context.summary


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


def test_pending_receipt_completed_after_summary_is_not_accidentally_hidden():
    context = VoiceToolContext(set())
    context.append([_call("query_status", {"tool_task_id": "pending"}, "pending")],
                   [{"tool_task_id": "pending", "status": "running"}])
    for n in range(10):
        context.append([_call("calculator", {}, str(n))], [{"ok": True, "result": "old evidence " * 300}])
    _, through, signature = context.compression_input(20000)
    assert context.apply_summary("Earlier calculations checked.", through, signature)
    context.receipts([{"tool_task_id": "pending", "status": "succeeded", "result": "LATE-COMPLETION"}], "late")
    assert any(isinstance(m, ToolMessage) and m.tool_call_id == "pending" and "LATE-COMPLETION" in m.content
               for m in context.model_messages()[0])


def test_readback_cannot_carry_private_scope_data_into_another_project():
    context = VoiceToolContext({"read_file"})
    context.append([_call("read_file", {"path": "secret"}, "file")],
                   [{"scope_revision": 1, "result": "PRIVATE-PROJECT"}])
    read = context.read(context.records[0].record_id, "result", 0)
    context.append([_call("read_voice_tool_context", {}, "readback")], [read])
    assert "PRIVATE-PROJECT" in _body(context)
    assert not context.model_messages(scope_revision=2)[0]
