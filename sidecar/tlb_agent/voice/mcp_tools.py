"""On-demand access to MCP services already configured in Trilobite."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import sys
import threading
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

from .models import VoiceError

if TYPE_CHECKING:
    from tlb_agent.mcp.store import McpServer

MCP_TOOLS = frozenset({"list_mcp_tools", "call_mcp_tool", "list_desktop_apps"})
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


class ListDesktopApps(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(default="", max_length=160)


async def list_desktop_apps(*, query: str) -> dict:
    """Read running macOS application identities without AX or input events."""
    if sys.platform != "darwin":
        return _failure("platform_unsupported", "此应用清单接口仅适用于 macOS，请使用平台对应的已配置桌面服务。")
    script = '''ObjC.import('AppKit');
JSON.stringify(ObjC.unwrap($.NSWorkspace.sharedWorkspace.runningApplications).filter(function(a) {
  return Number(a.activationPolicy) === 0;
}).map(function(a) {
  return {pid: Number(a.processIdentifier), name: ObjC.unwrap(a.localizedName) || '',
          bundle_id: ObjC.unwrap(a.bundleIdentifier) || '',
          path: a.bundleURL ? ObjC.unwrap(a.bundleURL.path) : '', active: Boolean(a.active)};
}));'''
    process = await asyncio.create_subprocess_exec(
        "/usr/bin/osascript", "-l", "JavaScript", "-e", script,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        async with asyncio.timeout(5):
            stdout, _ = await process.communicate()
        if process.returncode:
            return _failure("desktop_apps_unavailable", "无法读取当前应用清单，请核对桌面服务返回的应用信息。")
        apps = json.loads(stdout)
    except (TimeoutError, ValueError):
        return _failure("desktop_apps_unavailable", "当前应用清单未返回可用结果。")
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if not apps:
        return _failure("desktop_apps_unavailable", "当前进程未能读取桌面应用清单，请核对桌面会话或使用已配置服务的应用发现功能。")
    keyword = query.strip().casefold()
    matches = [app for app in apps if not keyword or keyword in " ".join(
        str(app.get(key, "")) for key in ("name", "bundle_id", "path")).casefold()]
    return {"ok": True, "applications": matches,
            "message": "按真实 PID 定位已运行应用；需激活时使用 path 或 bundle_id。界面模式名可能不同于应用名。"}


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
    description: str = ""


class VoiceMcpTools:
    def __init__(self, tools, emit):
        self.tools = tools
        self.emit = emit
        session = tools.current()
        self.selected: dict[str, _SelectedTool] = session.mcp_selected if session is not None else {}

    def schemas(self) -> dict[str, dict]:
        from tlb_agent.mcp import adapter

        return {adapter._tool_name(item.server, item.name): {
            "type": "function", "function": {"name": adapter._tool_name(item.server, item.name),
                "description": item.description + "\n" + adapter._source_label(item.server),
                "parameters": item.schema}}
            for item in self.selected.values()}

    def reference(self, name: str) -> str | None:
        from tlb_agent.mcp import adapter

        return next((ref for ref, item in self.selected.items()
                     if adapter._tool_name(item.server, item.name) == name), None)

    def repeat_call(self, call: dict) -> dict:
        ref = call.get("args", {}).get("tool_ref") if call["name"] == "call_mcp_tool" else self.reference(call["name"])
        item = self.selected.get(ref)
        if item is None:
            if call["name"] == "call_mcp_tool":
                return {**call, "args": {"tool": "unselected", "arguments": call["args"].get("arguments", {})}}
            return call
        arguments = call["args"].get("arguments", {}) if call["name"] == "call_mcp_tool" else call["args"]
        return {**call, "name": "call_mcp_tool", "args": {
            "server_id": item.server.id, "tool": item.name, "arguments": arguments}}

    async def restore(self) -> None:
        from tlb_agent.mcp import store

        try:
            project_id = await self._project_id() if any(s.server.scope == "project" for s in self.selected.values()) else None
        except VoiceError as error:
            if error.code in {"stale_turn", "session_inactive"}:
                raise
            project_id = None
        for ref, item in tuple(self.selected.items()):
            try:
                current = store.get_server(item.server.id)
            except store.McpStoreError:
                del self.selected[ref]
                continue
            if (current.status != "connected" or current != item.server
                    or current.scope == "project" and current.project_id != project_id):
                del self.selected[ref]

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
            ref = next((ref for ref, item in self.selected.items()
                        if item.server == server and item.name == tool), uuid.uuid4().hex)
            self.selected[ref] = _SelectedTool(server, tool, schema, record["description"])
            conn = client.connection(server.id)
            instructions = getattr(conn, "instructions", "") or ""
            if server.instructions_digest != adapter.instructions_digest(instructions):
                instructions = ""
            return {"ok": True, "tool_ref": ref, "server": server.name, "tool": tool,
                    "call_name": adapter._tool_name(server, tool),
                    "tier": policy.effective_tier(server, tool), "description": record["description"][:1200],
                    "input_schema": schema, "service_instructions": instructions[:adapter.MAX_INSTRUCTIONS_CHARS],
                    "message": "下一轮可直接调用 call_name，参数按 input_schema；无需再次查询工具引用。"}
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
                **({"message": "没有匹配工具。桌面服务通常不含目标应用名；去掉query列目录，用list_desktop_apps核对应用真实PID。"} if not matches else {})}

    async def call(self, *, tool_ref: str, arguments: dict, call_id: str = "", call_name: str = "call_mcp_tool") -> dict:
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
        except (ValueError, TypeError) as exc:
            return _failure("invalid_mcp_arguments", str(exc), submission_status="not_sent")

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
            from tlb_agent.core import approval

            mode = await approval.prepare_run_mode(self.tools.req)
            if mode == approval.MODE_FULL:
                # 完全访问档跳过审批直接执行（不是沙箱）。
                policy.grant_once(server.id, selected.name, session_id)
                policy.audit(server.id, selected.name, tier, "full_access", "approved", list(arguments))
                approved = True
            elif mode == approval.MODE_AUTO_REVIEW:
                # 帮我批准档不弹窗：审查器就地判定，放行则补一次性授权供执行处消费。
                from tlb_agent.mcp import gate

                intent = ""
                if turn.tool_context is not None and turn.turn_id:
                    intent = str(turn.tool_context.turn_intents.get(turn.turn_id) or "")
                verdict = await gate.resolve_review({
                    "server_id": server.id,
                    "server_name": server.name,
                    "tool": selected.name,
                    "tool_name": f"mcp:{server.name}:{selected.name}",
                    "tier": tier,
                    "arg_names": sorted(arguments.keys()),
                    "args": arguments,
                    "session_id": session_id,
                    "user_intent": intent,
                })
                if verdict.get("kind") != "allow":
                    return _failure("auth_denied", str(verdict.get("message") or "MCP 调用未获批准。"))
                approved = True
            else:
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
        evidence_context, evidence_scope = turn.tool_context, turn.scope.revision
        evidence_turn = str(turn.turn_id or "")
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError:
            stopped.set()
            if call_id and evidence_context is not None:
                def record_late(finished):
                    if finished.cancelled() or finished.exception() is not None or turn.tool_context is not evidence_context or turn.closed:
                        return
                    result = {**finished.result(), "server_id": server.id, "tool_name": selected.name,
                              "scope_revision": evidence_scope}
                    args = {"tool_ref": tool_ref, "arguments": arguments} if call_name == "call_mcp_tool" else arguments
                    evidence_context.append([{"name": call_name, "id": call_id, "args": args}], [result], turn_id=evidence_turn)
                task.add_done_callback(record_late)
            raise
        if result.get("submission_status") != "unknown":
            turn.mcp_unsettled.discard(key)
        return {**result, "server_id": server.id, "tool_name": selected.name,
                "scope_revision": turn.scope.revision}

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
        except ValidationError as exc:
            path = ".".join(map(str, exc.absolute_path)) or "arguments"
            detail = ("缺少必填字段：" + ", ".join(
                str(key) for key in exc.validator_value if key not in exc.instance)
                if exc.validator == "required" else f"字段 {path} 不满足 {exc.validator} 约束")
            raise ValueError("MCP参数无效，未发送。" + detail + "；按工具定义修正后再调用。") from exc
        except (SchemaError, Unresolvable, RecursionError) as exc:
            raise ValueError("MCP参数定义无法校验，请重新加载已确认的工具定义。") from exc

        properties = schema.get("properties", {})
        pid = properties.get("pid", {})
        if isinstance(pid, dict) and pid.get("type") in ("number", "integer") and re.search(r"\bPID\b|process", pid.get("description", ""), re.I):
            value = arguments.get("pid")
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not math.isfinite(value) or value <= 0 or value != int(value)):
                raise ValueError("pid必须是真实的正整数进程ID。先用list_desktop_apps核对，不能用0占位。")
            if {"element", "x", "y"} <= properties.keys() and not arguments.get("element") and not (
                "x" in arguments and "y" in arguments):
                raise ValueError("点击缺少目标：必须提供element，或同时提供x/y。坐标须来自辅助功能树，不能从截图估算。")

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
        failure = {}
        if is_error:
            failure["error"] = "mcp_tool_error"
            if "Application not found" in rendered:
                failure.update(diagnostic="application_not_found", message="用list_desktop_apps核对真实PID、路径和bundle_id，不要重复猜应用名。")
            elif "appNotFound" in rendered:
                failure.update(diagnostic="invalid_pid", message="目标进程不存在，用list_desktop_apps重新核对真实PID。")
            elif "No visible element matching" in rendered:
                failure.update(diagnostic="element_not_found", message="按工具说明刷新辅助功能树并读取返回的文件，再用真实元素或坐标定位。")
        return {"ok": not is_error, "submission_status": "received", "result": rendered, **failure}
