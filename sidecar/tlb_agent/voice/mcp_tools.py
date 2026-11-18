"""On-demand access to MCP services already configured in Trilobite."""
from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

from .models import VoiceError

if TYPE_CHECKING:
    from tlb_agent.mcp.store import McpServer

MCP_TOOLS = frozenset({"list_mcp_tools", "call_mcp_tool"})
_PAGE_SIZE = 12
_TEXT_LIMIT = 10_000


class ListMcpTools(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(default="", max_length=160)
    server_id: str = Field(default="", max_length=48)
    tool: str = Field(default="", max_length=200)
    offset: int = Field(default=0, ge=0)


class CallMcpTool(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tool_ref: str = Field(min_length=1, max_length=48)
    arguments: dict = Field(default_factory=dict)


def _failure(error: str, message: str, **details) -> dict:
    return {"ok": False, "error": error, "message": message, **details}


def _identity(server) -> tuple:
    return (server.id, server.scope, server.project_id, server.transport, server.command, server.url,
            server.policy_version, server.fingerprint)


@dataclass
class _SelectedTool:
    server: McpServer
    name: str
    schema: dict


class VoiceMcpTools:
    def __init__(self, tools, emit):
        self.tools = tools
        self.emit = emit
        self.selected: dict[str, _SelectedTool] = {}

    async def _project_id(self) -> str | None:
        if self.tools.current().project_selected:
            return (await self.tools.file_scope()).project_id
        return None

    async def list_tools(self, *, query: str, server_id: str, tool: str, offset: int) -> dict:
        from tlb_agent.mcp import adapter, client, policy, store

        project_id = await self._project_id()
        servers = [server for server in store.list_servers(project_id) if server.status == "connected"
                   and server.fingerprint and (not server_id or server_id == server.id)]
        if tool:
            if not server_id:
                return _failure("mcp_server_required", "查看单个工具时，请同时提供服务 ID。")
            server = next(iter(servers), None)
            record = next((item for item in server.tool_snapshot if item["name"] == tool), None) if server else None
            if record is None:
                return _failure("mcp_tool_unavailable", "当前范围内找不到这个已确认的 MCP 工具。")
            schema = record["schema"]
            if len(json.dumps(schema, ensure_ascii=False)) > _TEXT_LIMIT:
                return _failure("mcp_schema_too_large", "该工具的参数定义超出语音上下文预算。")
            ref = uuid.uuid4().hex
            self.selected[ref] = _SelectedTool(server, tool, schema)
            if len(self.selected) > 32:
                del self.selected[next(iter(self.selected))]
            conn = client.connection(server.id)
            instructions = getattr(conn, "instructions", "") or ""
            if server.instructions_digest != adapter.instructions_digest(instructions):
                instructions = ""
            return {"ok": True, "tool_ref": ref, "server": server.name, "tool": tool,
                    "tier": policy.effective_tier(server, tool), "description": record["description"][:1200],
                    "input_schema": schema, "service_instructions": instructions[:3000]}
        keyword = query.strip().casefold()
        matches = []
        for server in servers:
            for record in server.tool_snapshot:
                haystack = " ".join((server.id, server.name, server.description, record["name"],
                                     record["description"])).casefold()
                if not keyword or keyword in haystack:
                    matches.append({"server_id": server.id, "server": server.name[:80], "tool": record["name"],
                                    "description": record["description"][:180],
                                    "tier": policy.effective_tier(server, record["name"])})
        end = offset + _PAGE_SIZE
        return {"ok": True, "tools": matches[offset:end], "next_offset": end if end < len(matches) else None,
                **({"message": "没有匹配的已确认服务工具，可在设置的 MCP 服务中查看连接状态。"} if not matches else {})}

    async def call(self, *, tool_ref: str, arguments: dict) -> dict:
        from tlb_agent.mcp import policy, store

        selected = self.selected.get(tool_ref)
        if selected is None:
            return _failure("mcp_tool_not_selected", "先用 list_mcp_tools 查看本轮所需工具的参数定义。")
        server = selected.server
        project_id = await self._project_id() if server.scope == "project" else None
        if server.scope == "project" and (not project_id or project_id != server.project_id):
            return _failure("mcp_scope_changed", "此 MCP 服务不属于当前语音项目。")
        try:
            current = store.get_server(server.id)
        except store.McpStoreError:
            return _failure("mcp_service_changed", "服务配置已不可用。")
        if (current.status != "connected" or _identity(current) != _identity(server)
                or current.instructions_digest != server.instructions_digest):
            return _failure("mcp_service_changed", "MCP 服务已变化，请重新查看工具后再决定。")
        try:
            self._validate(selected.schema, arguments)
            payload = json.dumps(arguments, sort_keys=True, ensure_ascii=False, allow_nan=False)
        except (ValueError, TypeError):
            return _failure("invalid_mcp_arguments", "MCP 参数不符合工具定义，请检查字段、类型和必填项。")

        turn = self.tools.current()
        scope = turn.scope if server.scope == "project" else None
        key = hashlib.sha256(json.dumps([server.id, selected.name, payload]).encode()).hexdigest()
        if key in turn.mcp_unsettled:
            return _failure("mcp_outcome_unknown", "相同调用尚无确定回执，请先核对外部状态。",
                            submission_status="unknown")
        if len(turn.mcp_unsettled) >= 128:
            return _failure("mcp_receipt_limit", "本会话存在过多未确认的 MCP 调用，请先核对外部状态。")

        session_id = f"voice:{turn.session_id}"
        action, tier = policy.decide(current, selected.name, session_id, consume=False)
        if action == "deny":
            return _failure("mcp_unavailable", "当前 MCP 服务不可用。")
        approved = False
        if tier != "read" or action != "allow":
            policy.audit(server.id, selected.name, tier, "need_approval", "pending", list(arguments))
            approved = self.emit is not None and await self.tools.service.auth_bridge.request(
                session_id=turn.session_id, emit=self.emit,
                payload={"tool": f"MCP · {server.name[:80]}", "summary": selected.name[:200],
                         "reason": f"MCP 工具权限档：{tier}，授权仅用于这次调用。"})
            if not approved:
                policy.audit(server.id, selected.name, tier, "user_denied", "blocked", list(arguments))
                return _failure("auth_denied", "MCP 调用未获批准。")
        if scope is not None:
            await self._project_id()
            if self.tools.current().scope != scope:
                return _failure("mcp_scope_changed", "审批期间语音项目已变化。")
        self.tools.current()
        if key in turn.mcp_unsettled:
            return _failure("mcp_outcome_unknown", "相同调用尚无确定回执。", submission_status="unknown")
        turn.mcp_unsettled.add(key)
        stopped = threading.Event()
        task = asyncio.create_task(self._finish(turn, key, current, selected.name, arguments,
                                               session_id, approved, scope, stopped))
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError:
            stopped.set()
            raise
        if result.get("submission_status") != "unknown":
            turn.mcp_unsettled.discard(key)
        return result

    @staticmethod
    def _validate(schema: dict, arguments: dict) -> None:
        from jsonschema.exceptions import SchemaError, ValidationError
        from jsonschema.validators import validator_for
        from referencing import Registry
        from referencing.exceptions import Unresolvable

        try:
            validator = validator_for(schema, default=None) if "$schema" in schema else validator_for(schema)
            if validator is None:
                raise ValueError("unknown MCP schema dialect")
            validator.check_schema(schema)
            validator(schema, registry=Registry()).validate(arguments)
        except (SchemaError, ValidationError, Unresolvable, RecursionError) as exc:
            raise ValueError("invalid MCP tool arguments") from exc

    async def _finish(self, turn, key, server, tool, arguments, session_id, approved, scope, stopped):
        try:
            result = await asyncio.to_thread(self._send, server, tool, arguments, session_id, approved, scope, stopped)
        except Exception:
            # Preserve the dispatch guard even if a local I/O error hid the receipt.
            return _failure("mcp_outcome_unknown", "MCP 调用回执不可用，请先核对外部状态。", submission_status="unknown")
        if result.get("submission_status") == "not_sent":
            turn.mcp_unsettled.discard(key)
        return result

    def _send(self, original, tool, arguments, session_id, approved, scope, stopped) -> dict:
        from tlb_agent.mcp import adapter, client, policy, store

        tier = policy.effective_tier(original, tool)
        sent = False

        def before_send(conn):
            nonlocal sent
            if stopped.is_set():
                raise VoiceError("stale_turn", "语音轮次已结束。")
            active = self.tools.current()
            current = store.get_server(original.id)
            instructions = getattr(conn, "instructions", "") or ""
            confirmed_instructions = (current.instructions_digest == original.instructions_digest
                                      and adapter.instructions_digest(instructions) == original.instructions_digest)
            if original.instructions_digest is None and not instructions:
                confirmed_instructions = current.instructions_digest in (None, adapter.instructions_digest(""))
            elif original.instructions_digest is None and current.instructions_digest is None:
                # Legacy connected services can run with their confirmed tool
                # list. Their unconfirmed instructions were omitted above.
                confirmed_instructions = True
            if (current.status != "connected" or _identity(current) != _identity(original)
                    or conn.fingerprint != original.fingerprint
                    or not confirmed_instructions
                    or (conn.endpoint and conn.endpoint != client.endpoint(original))
                    or (scope is not None and (not active.project_selected or active.scope != scope))):
                raise VoiceError("mcp_service_changed", "MCP 服务或语音项目已变化，未发送调用。")
            if not approved and policy.decide(current, tool, session_id, consume=not sent)[0] != "allow":
                raise VoiceError("auth_denied", "MCP 授权已失效，未发送调用。")
            sent = True

        try:
            current = store.get_server(original.id)
            if current != original or stopped.is_set():
                return _failure("mcp_service_changed", "MCP 服务或语音轮次已变化，未发送调用。",
                                submission_status="not_sent")
            result = client.call_tool(current, tool, arguments, before_send=before_send)
        except (client.McpClientError, store.McpStoreError, VoiceError):
            status = "unknown" if sent else "not_sent"
            policy.audit(original.id, tool, tier, "allow" if sent else "deny", status, list(arguments))
            hint = "MCP 调用可能已经执行，请核对外部状态，避免重复提交。" if sent else "MCP 调用未发送，请核对服务连接或授权。"
            return _failure("mcp_outcome_unknown" if sent else "mcp_not_sent", hint, submission_status=status)

        is_error = bool(getattr(result, "isError", False))
        policy.audit(original.id, tool, tier, "voice_user_once" if approved else "allow",
                     "error" if is_error else "ok", list(arguments))
        try:
            rendered = adapter.render_result(original.id, result)
        except (OSError, ValueError, TypeError):
            return _failure("mcp_output_unavailable", "MCP 已返回，但结果无法显示。已收到回执，请勿重复提交。",
                            submission_status="received")
        return {"ok": not is_error, "submission_status": "received", "result": rendered,
                **({"error": "mcp_tool_error"} if is_error else {})}
