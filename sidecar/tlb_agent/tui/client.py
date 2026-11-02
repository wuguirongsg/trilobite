"""sidecar HTTP/SSE 协议客户端（TUI 专用，不改服务端契约）。

只包装两种交互：

- 一次性 JSON 请求：建 run、查 run、取消、审批应答、技能/记忆/计划只读列表；
- SSE 事件流：``GET /chat/runs/{id}/events?after_seq=N`` 按 ``seq`` 去重、断线续读。

服务端 ``chat_run_supervisor`` 的账本保证事件 seq 单调且可回放，所以这里只要
「记住最后消费的 seq，断开后带着它重连」就不会重复或丢事件。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

import httpx

TERMINAL_EVENT_TYPES = frozenset({"done", "error", "cancelled"})
STREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=None, write=15.0, pool=15.0)
REQUEST_TIMEOUT = httpx.Timeout(30.0)


class ServerError(RuntimeError):
    """sidecar 返回非 2xx，或事件流无法继续。"""

    def __init__(self, message: str, *, status: int = 0, detail: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.detail = detail


class TuiClient:
    """一个 :class:`~tlb_agent.tui.instance.Instance` 的协议客户端。"""

    def __init__(self, base_url: str, *, request_timeout: httpx.Timeout | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout = request_timeout or REQUEST_TIMEOUT
        self._http: httpx.AsyncClient | None = None

    # ── 生命周期 ────────────────────────────────────────────────────────────

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(base_url=self.base_url, timeout=self._timeout)
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def __aenter__(self) -> "TuiClient":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    # ── 基础请求 ────────────────────────────────────────────────────────────

    async def _get(self, path: str, **params: Any) -> Any:
        return await self._request("GET", path, params=params)

    async def _post(self, path: str, payload: dict | None = None) -> Any:
        return await self._request("POST", path, json=payload)

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        clean = {k: v for k, v in kwargs.get("params", {}).items() if v is not None}
        if "params" in kwargs:
            kwargs["params"] = clean
        try:
            response = await self._client().request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ServerError(f"连接 sidecar 失败：{exc}") from exc
        if response.status_code >= 400:
            raise ServerError(
                f"{method} {path} → HTTP {response.status_code}",
                status=response.status_code,
                detail=_short(response.text),
            )
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            return {"raw": response.text}

    # ── 对话 ────────────────────────────────────────────────────────────────

    async def health(self) -> dict:
        return await self._get("/health")

    async def start_run(
        self,
        messages: list[dict],
        *,
        conversation_id: str,
        turn_id: str = "",
        llm_override: dict | None = None,
    ) -> dict:
        """建一轮 run。``messages`` 为完整历史 + 本条用户消息（服务端就是这么吃的）。

        ``llm_override`` 是会话级模型绑定（``/model`` 选的）：服务端
        ``ChatRequest.llm_override`` 用它覆盖 provider/model/baseUrl，只影响本会话，
        不改全局配置，也不需要重启 sidecar。
        """
        payload = {
            "messages": messages,
            "session_id": conversation_id,
            "turn_id": turn_id,
        }
        if llm_override:
            payload["llm_override"] = dict(llm_override)
        return await self._post("/chat/runs", payload)

    async def get_run(self, run_id: str) -> dict:
        return await self._get(f"/chat/runs/{run_id}")

    async def list_active_runs(self) -> dict:
        return await self._get("/chat/runs", status="active")

    async def cancel(self, run_id: str) -> dict:
        return await self._post(f"/chat/runs/{run_id}/cancel")

    async def decide_auth(self, request_id: str, approved: bool) -> dict:
        return await self._post(f"/auth/{request_id}/decision", {"approved": bool(approved)})

    async def suggest_title(self, messages: list[dict]) -> str:
        result = await self._post("/chat/title", {"messages": messages})
        return str(result.get("title") or "")

    # ── 只读面板 ────────────────────────────────────────────────────────────

    async def list_skills(self) -> Any:
        return await self._get("/skills")

    async def list_plans(self) -> Any:
        return await self._get("/plans")

    # ── SSE 事件流 ──────────────────────────────────────────────────────────

    async def events(
        self,
        run_id: str,
        *,
        after_seq: int = 0,
        max_reconnects: int = 5,
    ) -> AsyncIterator[dict]:
        """按 seq 消费事件；断线带上最后 seq 重连，直到收到终态事件。

        终态：``done`` / ``error`` / ``cancelled``。重连上限用完仍无终态时抛
        :class:`ServerError`——调用方据此告知用户「事件流中断，可用 run 回放续看」。
        """
        last_seq = int(after_seq or 0)
        reconnects = 0
        while True:
            try:
                async with self._client().stream(
                    "GET",
                    f"/chat/runs/{run_id}/events",
                    params={"after_seq": last_seq},
                    timeout=STREAM_TIMEOUT,
                ) as response:
                    if response.status_code == 404:
                        raise ServerError(
                            f"run {run_id} 不存在", status=404, detail=_short(await response.aread())
                        )
                    if response.status_code >= 400:
                        raise ServerError(
                            f"事件流 HTTP {response.status_code}",
                            status=response.status_code,
                            detail=_short(await response.aread()),
                        )
                    async for line in response.aiter_lines():
                        event = _parse_sse_line(line)
                        if event is None:
                            continue
                        seq = event.get("seq")
                        if isinstance(seq, int) and seq <= last_seq:
                            continue
                        if isinstance(seq, int):
                            last_seq = seq
                        yield event
                        if event.get("type") in TERMINAL_EVENT_TYPES:
                            return
            except httpx.HTTPError as exc:
                reconnects += 1
                if reconnects > max_reconnects:
                    raise ServerError(f"事件流中断：{exc}") from exc
                await asyncio.sleep(min(0.4 * reconnects, 2.0))
                continue

            # 服务端关流但没给终态：run 可能已终态，或连接被中途掐断。
            status = await self._run_status(run_id)
            if status in {"completed", "failed", "cancelled"}:
                return
            reconnects += 1
            if reconnects > max_reconnects:
                raise ServerError(f"事件流在没有终态事件的情况下结束（run 状态 {status or '未知'}）")
            await asyncio.sleep(min(0.4 * reconnects, 2.0))

    async def _run_status(self, run_id: str) -> str:
        try:
            record = await self.get_run(run_id)
        except ServerError:
            return ""
        return str(record.get("status") or "")


def _parse_sse_line(line: str) -> dict | None:
    if not line or not line.startswith("data:"):
        return None
    raw = line[5:].strip()
    if not raw:
        return None
    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


def _short(payload: Any, limit: int = 300) -> str:
    text = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else str(payload or "")
    text = text.strip()
    return text if len(text) <= limit else f"{text[:limit]}…"


def tool_output_text(output: Any) -> str:
    """工具输出统一成可读文本（事件里可能是字符串或 dict）。"""
    if output is None:
        return ""
    if isinstance(output, str):
        return output
    try:
        return json.dumps(output, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return str(output)
