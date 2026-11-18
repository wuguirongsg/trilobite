"""Scoped, bounded readers for voice. No Host credentials or memory writes."""
from __future__ import annotations

import ast
import hashlib
from io import BytesIO
import json
import math
import operator
from pathlib import Path
import re
import zipfile

from .query_worker import open_scoped, read_bytes, safe_parts


ERRORS = {"document_type_mismatch", "document_archive_too_large", "document_read_failed", "index_unavailable",
          "history_scope_mismatch", "history_anchor_missing", "invalid_project_scope", "invalid_calculation",
          "knowledge_unavailable"}
HISTORY_SOURCE_BYTES = 16 * 1024 * 1024


def _json_file(root: Path, path: str, *, limit: int = 2 * 1024 * 1024):
    return json.loads(read_bytes(root, safe_parts(path, root), limit=limit))


def _project(project_id: str | None) -> str:
    if not project_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", project_id):
        raise ValueError("invalid_project_scope")
    return project_id


def document(name: str, args: dict, root: Path) -> dict:
    from tlb_agent.tools import documents
    extensions = {"read_pdf": ".pdf", "read_word": ".docx", "read_excel": ".xlsx", "read_pptx": ".pptx"}
    path = args["file_path"]
    if Path(path).suffix.lower() != extensions[name]:
        raise ValueError("document_type_mismatch")
    raw = read_bytes(root, safe_parts(path, root), limit=20 * 1024 * 1024)
    if name != "read_pdf":
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            infos = archive.infolist()
            if len(infos) > 10000 or sum(info.file_size for info in infos) > 50 * 1024 * 1024:
                raise ValueError("document_archive_too_large")
    try:
        # These libraries accept streams. Parse the descriptor-owned snapshot,
        # never reopen a model path after checking it (link replacement race).
        if name == "read_pdf":
            text = documents.extract_pdf_text(BytesIO(raw), with_page_markers=True)
        elif name == "read_word":
            text = documents.extract_word_markdown(BytesIO(raw))
        elif name == "read_pptx":
            text = documents.extract_pptx_text(BytesIO(raw))
        else:
            text = documents.read_excel.func(file_path=BytesIO(raw))
        if text.startswith("ERROR:"):
            raise ValueError("document_read_failed")
    except Exception as error:
        raise ValueError("document_read_failed") from error
    offset, limit = args["offset"], args["limit"]
    content = text[offset:offset + limit]
    more = offset + len(content) < len(text)
    return {"path": str(root.joinpath(*safe_parts(path, root))), "content": content, "offset": offset,
            "next_offset": offset + len(content) if more else None, "truncated": more,
            "content_hash": hashlib.sha256(raw).hexdigest(), "total_chars": len(text)}


def calculate(expression: str) -> dict:
    binary = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
    def value(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            result = node.value
        elif isinstance(node, ast.UnaryOp) and type(node.op) in (ast.UAdd, ast.USub):
            result = value(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        elif isinstance(node, ast.BinOp) and type(node.op) in binary:
            result = binary[type(node.op)](value(node.left), value(node.right))
        else:
            raise ValueError("invalid_calculation")
        if not math.isfinite(result) or abs(result) > 10**15:
            raise ValueError("invalid_calculation")
        return result
    try:
        tree = ast.parse(expression.strip(), mode="eval")
        if len(list(ast.walk(tree))) > 64:
            raise ValueError("invalid_calculation")
        return {"value": value(tree.body)}
    except Exception as error:
        raise ValueError("invalid_calculation") from error


def _history_meta(data: Path) -> dict:
    entries = _json_file(data, "conversations/_index.json")
    if not isinstance(entries, list):
        raise ValueError("history_scope_mismatch")
    return {entry["id"]: entry for entry in entries if isinstance(entry, dict)
            and re.fullmatch(r"[A-Za-z0-9_:-]{1,128}", str(entry.get("id", "")))}


def history(name: str, args: dict, data: Path, thread_id: str | None = None) -> dict:
    """历史对话检索/回读：先语音自有账本，再主智能体的会话索引。

    两套账本必须分开呈现。语音轮次落在 ``memory/events-v1/voice-turns.jsonl``，
    主智能体的对话落在 ``conversations/``；原来这里只查后者，所以机器人问「我们
    昨天聊过啥」命中的全是主智能体的协作对话，还把别人的内容说成"我们聊的"。
    """
    from .voice_history import read_thread, search_threads
    from tlb_agent.rag.conversation_index import (
        ConversationSemanticIndex, _ensure_message_ids, _project_of, is_visible, visible_text,
    )

    if name == "search_conversation_history":
        voice_hits = search_threads(data, args["query"], k=args["k"],
                                    current_thread_id=thread_id or args.get("thread_id") or None)
        index_ready = (data / "memory/conversations-v1/lancedb").is_dir()
        if not index_ready and not voice_hits:
            # 两条通道都没有可用来源：如实报不可用，不要返回空结果冒充"没有历史"。
            raise ValueError("index_unavailable")
        safe: list[dict] = []
        skipped: dict[str, int] = {}
        if index_ready:
            meta = _history_meta(data)
            hits = ConversationSemanticIndex.get(data).search(args["query"], k=args["k"], project_scope=None)
            for hit in hits:
                identity = hit.get("conversation_id")
                # Index windows normally contain both visible roles ("mixed").
                # Validate the actual source anchor below, not a single-role label.
                if identity not in meta or hit.get("speaker") not in {"user", "assistant", "mixed"}:
                    continue
                try:
                    messages = _json_file(data, f"conversations/{identity}.json", limit=HISTORY_SOURCE_BYTES)
                    if not isinstance(messages, list):
                        continue
                    anchor = next((m for m in _ensure_message_ids(messages, identity)
                                   if m.get("messageId") == hit.get("start_message_id") and is_visible(m)), None)
                except (ValueError, OSError) as error:
                    reason = "source_too_large" if str(error) == "file_too_large" else "source_unavailable"
                    skipped[reason] = skipped.get(reason, 0) + 1
                    continue
                current_meta = _history_meta(data).get(identity)
                if anchor is None or current_meta is None:
                    skipped["stale_source"] = skipped.get("stale_source", 0) + 1
                    continue
                # The index locates a hit; the current source supplies its text.
                # Deleted/edited messages must not leak through a stale projection.
                safe.append({"conversation_id": identity, "start_message_id": hit["start_message_id"],
                             "project_id": _project_of(current_meta) or None,
                             "owner": current_meta.get("owner", "main_agent"),
                             "channel": "main_agent",
                             "channel_label": "主智能体（协作工作台里的对话）与用户的历史",
                             "title": str(current_meta.get("title", ""))[:120], "created_at": hit.get("created_at"),
                             "speaker": anchor["role"], "text": visible_text(anchor)[:400]})
        return {"scope": "all_projects", "source": "voice_turns+conversation_json", "includes_unbound": True,
                "channels": {"robot_voice": {"label": "你（小T）与用户的语音对话", "hits": len(voice_hits)},
                             "main_agent": {"label": "主智能体（协作工作台里的对话）与用户的历史", "hits": len(safe)}},
                "index_ready": index_ready,
                "hits": voice_hits + safe, "candidate_only": True, "partial": bool(skipped),
                "skipped_candidates": skipped}
    identity = args["conversation_id"]
    spoken = read_thread(data, identity, args.get("anchor_message_id", ""),
                        args.get("before", 2), args.get("after", 3))
    if spoken is not None:
        return spoken
    meta = _history_meta(data)
    if identity not in meta:
        raise ValueError("history_scope_mismatch")
    messages = _json_file(data, f"conversations/{identity}.json", limit=HISTORY_SOURCE_BYTES)
    if not isinstance(messages, list):
        raise ValueError("history_anchor_missing")
    visible = [m for m in _ensure_message_ids(messages, identity) if is_visible(m)]
    anchor = next((i for i, m in enumerate(visible) if m.get("messageId") == args["anchor_message_id"]), None)
    if anchor is None:
        raise ValueError("history_anchor_missing")
    start, end = max(0, anchor - args["before"]), anchor + args["after"] + 1
    current_meta = meta.get(identity)
    if current_meta is None:
        raise ValueError("history_scope_mismatch")
    return {"scope": "all_projects", "project_id": _project_of(current_meta) or None,
            "owner": current_meta.get("owner", "main_agent"),
            "channel": "main_agent",
            "channel_label": "主智能体（协作工作台里的对话）与用户的历史",
            "title": str(current_meta.get("title", ""))[:120],
            "conversation_id": identity,
            "messages": [{"role": m["role"], "message_id": m["messageId"], "content": visible_text(m)[:600],
                          "truncated": len(visible_text(m)) > 600} for m in visible[start:end]],
            "windowed": True, "start": start, "total_visible": len(visible)}


def read_context(name: str, args: dict, root: Path | None, project_id: str | None,
                 thread_id: str | None = None) -> dict:
    from .read_tools import DOCUMENT_TOOLS, PROJECT_CONTEXT_TOOLS
    if name in DOCUMENT_TOOLS:
        if root is None:
            raise ValueError("workspace_unavailable")
        return document(name, args, root)
    if name == "calculator":
        return calculate(args["expression"])
    from tlb_agent.core.paths import data_root
    data = data_root()
    if not data.is_absolute():
        raise ValueError("invalid_root")
    if name in PROJECT_CONTEXT_TOOLS:
        project_id = _project(project_id)
    if name in {"search_conversation_history", "read_conversation_history"}:
        # thread_id 只用于标注「这段是当前对话」，不参与权限判定。
        return history(name, args, data, thread_id)
    if name == "search_workspace_semantic":
        from tlb_agent.rag.store import WorkspaceSemanticIndex
        if root is None or not (data / "projects" / project_id / "retrieval/vector-v2/lancedb").is_dir():
            raise ValueError("index_unavailable")
        index = WorkspaceSemanticIndex.for_project(project_id)
        hits = index.search(args["query"], k=args["k"], background_sync=False)
        found = []
        for hit in hits:
            try:
                parts = safe_parts(hit["path"], root)
                with open_scoped(root, parts):
                    pass
            except (OSError, ValueError):
                continue
            found.append({"path": str(root.joinpath(*parts)), "title": str(hit.get("title", ""))[:120],
                          "text": str(hit.get("text", ""))[:600]})
        return {"project_id": project_id, "hits": found, "indexed_evidence": True, "verify_source": True}
    if name in {"search_local_kb", "read_local_kb_article"}:
        from tlb_agent.rag.zim_library import ZimLibrary
        library = ZimLibrary.get()
        if name == "search_local_kb":
            hits = library.search(args["query"], k=args["k"])
            return {"source": "registered_zim", "hits": [{"book_id": h["book_id"], "path": h["path"],
                    "title": str(h.get("title", ""))[:120], "snippet": str(h.get("snippet", ""))[:500]} for h in hits]}
        if library.get_book(args["book_id"]) is None:
            raise ValueError("knowledge_unavailable")
        text = library.get_entry_text(args["book_id"], args["path"], max_chars=2500)
        return {"source": "registered_zim", "book_id": args["book_id"], "path": args["path"],
                "content": text, "excerpt_only": True}
    raise ValueError("unknown_context_query")
