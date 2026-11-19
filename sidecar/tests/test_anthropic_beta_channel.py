"""自定义 Anthropic 兼容平台走 beta 通道的回归测试。

背景：ICreatAI / commandcode 这类第三方平台会把 Anthropic **beta** 字段
（context_management / iterations / safeguard_results）透传到非 beta 的
/v1/messages 响应里。GA 事件类型没有这些字段，anthropic SDK 按
extra="allow" 留成裸 dict，langchain 在 message_delta 分支直接
``context_management.model_dump()`` → ``'dict' object has no attribute
'model_dump'``，整轮对话作废。

修法不是升级 SDK（最新 anthropic 的 GA 类型仍然没有该字段），而是让这些
平台的客户端走 beta 通道（``betas=[]``，不启用任何 beta 特性），使客户端
事件类型与服务端字段集一致。

这里不需要真实凭据：只验证模型路由与事件解析。
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from anthropic._models import construct_type
from anthropic.types.beta import BetaRawMessageDeltaEvent
from langchain_core.messages import HumanMessage

from tlb_agent.core.llm import _build_chat_model

CREATAI = "https://api.icreat.ai"

# 真实抓包：ICreatAI 对非 beta /v1/messages 的 message_delta 事件仍然带
# context_management（beta 字段）。值原样保留，用于回归。
REAL_MESSAGE_DELTA = {
    "type": "message_delta",
    "delta": {
        "stop_reason": "max_tokens",
        "stop_sequence": None,
        "stop_details": None,
        "container": None,
        "safeguard_results": [
            {"type": "dangerous_tool_use", "status": {"type": "available", "tool_uses": {}}}
        ],
    },
    "usage": {
        "input_tokens": 34,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "output_tokens": 32,
        "output_tokens_details": {"thinking_tokens": 0},
        "iterations": [{"type": "message"}],
    },
    "context_management": {"applied_edits": []},
}


def _register(monkeypatch, items):
    monkeypatch.setenv("TLB_LLM_CUSTOM_PROVIDERS", json.dumps(items))


def test_custom_anthropic_platform_routes_through_beta_channel(monkeypatch):
    _register(monkeypatch, [{"id": "icreatai", "label": "ICreatAI", "base_url": CREATAI}])
    model = _build_chat_model("icreatai", "claude-opus-5-5", "test-key", CREATAI)

    # 空 betas 让 ChatAnthropic 的 _create/_acreate 走 client.beta.messages，
    # 而不是 client.messages（见 langchain_anthropic chat_models.py 的
    # `if "betas" in payload`）。
    assert model.betas == []
    payload = model._get_request_payload([HumanMessage("hi")])
    assert "betas" in payload


@pytest.mark.parametrize(
    "provider,model_name,base_url",
    [
        ("anthropic", "claude-sonnet-5", "https://native.example/v1"),
        ("opencode", "claude-sonnet-5", "https://opencode.ai/zen/go/v1"),
        ("custom", "claude-sonnet-5", "https://api.teamorouter.com/v1"),
    ],
)
def test_builtin_and_gateway_providers_keep_ga_channel(monkeypatch, provider, model_name, base_url):
    _register(monkeypatch, [{"id": "icreatai", "base_url": CREATAI}])
    model = _build_chat_model(provider, model_name, "test-key", base_url)

    # 官方 anthropic、opencode 网关与内置 custom 都不改通道：它们的响应里不会
    # 夹带 beta 字段，保持 GA 行为以免引入未验证的 beta 路由。
    assert model.betas is None
    assert "betas" not in model._get_request_payload([HumanMessage("hi")])


def test_beta_message_delta_with_context_management_builds_chunk(monkeypatch):
    _register(monkeypatch, [{"id": "icreatai", "label": "ICreatAI", "base_url": CREATAI}])
    model = _build_chat_model("icreatai", "claude-opus-5-5", "test-key", CREATAI)

    # 沿用 SDK 解析 SSE 时的宽松构造路径（construct_type），与线上一致。
    event = construct_type(type_=BetaRawMessageDeltaEvent, value=REAL_MESSAGE_DELTA)
    chunk, _ = model._make_message_chunk_from_anthropic_event(
        event,
        coerce_content_to_string=False,
    )

    assert chunk is not None
    assert chunk.response_metadata["context_management"] == {"applied_edits": []}
    assert chunk.response_metadata["stop_reason"] == "max_tokens"



MESSAGE_START = {
    "type": "message_start",
    "message": {
        "id": "msg_mock",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 12, "output_tokens": 1},
    },
}

MOCK_STREAM = [
    ("message_start", MESSAGE_START),
    ("content_block_start", {"type": "content_block_start", "index": 0,
                             "content_block": {"type": "text", "text": ""}}),
    ("content_block_delta", {"type": "content_block_delta", "index": 0,
                             "delta": {"type": "text_delta", "text": "mock-ok"}}),
    ("content_block_stop", {"type": "content_block_stop", "index": 0}),
    ("message_delta", REAL_MESSAGE_DELTA),
    ("message_stop", {"type": "message_stop"}),
]


async def _collect(model):
    return [chunk async for chunk in model.astream([("human", "hi")])]


def test_beta_channel_end_to_end_stream(monkeypatch):
    """整条链路：自定义平台 → beta 通道 → 带 context_management 的流不再崩。"""
    _register(monkeypatch, [{"id": "icreatai", "label": "ICreatAI", "base_url": CREATAI}])
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server 约定
            length = int(self.headers["content-length"] or 0)
            self.rfile.read(length)
            seen["path"] = self.path
            seen["has_beta_header"] = "anthropic-beta" in self.headers
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for name, payload in MOCK_STREAM:
                self.wfile.write(
                    ("event: %s\ndata: %s\n\n" % (name, json.dumps(payload))).encode()
                )
                self.wfile.flush()

        def log_message(self, *args):  # 静默，避免污染测试输出
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        model = _build_chat_model(
            "icreatai", "claude-opus-5-5", "test-key",
            "http://127.0.0.1:%d" % server.server_address[1],
        )
        chunks = asyncio.run(_collect(model))
    finally:
        server.shutdown()
        server.server_close()

    # beta 客户端会在路径上带 ?beta=true（这是网关识别 beta 请求的方式）。
    assert seen["path"].startswith("/v1/messages")
    text = "".join(str(chunk.content) for chunk in chunks)
    assert text == "mock-ok"
    final = chunks[-1]
    assert final.response_metadata["context_management"] == {"applied_edits": []}
    assert final.response_metadata["stop_reason"] == "max_tokens"
