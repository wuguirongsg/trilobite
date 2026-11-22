import asyncio
import copy
import json
import time
import urllib.request
import uuid
from contextvars import ContextVar, Token
from typing import Any

from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, AIMessageChunk

from .inference import InferenceOptions, InvocationPurpose, resolve_inference_options
from .model_catalog import custom_provider, transport_root
from .provider_adapters import (
    gateway_provider,
    inference_provider,
    opencode_endpoint,
    is_opencode_deepseek_chat_model as _is_opencode_deepseek_chat_model,
    opencode_messages_base_url as _opencode_messages_base_url,
    opencode_protocol as _opencode_protocol,
    resolve_provider_adapter,
)
from .prompt_cache import apply_prompt_cache, merge_anthropic_stream_usage, retain_cache_usage
from .reasoning import reasoning_text_from_mapping
from .settings import AgentSettings

_DEPRECATED_VISION_MODELS: dict[str, str] = {
    "gemini-2.0-flash": "gemini-2.5-flash",
    "gemini-2.0-flash-exp": "gemini-2.5-flash",
    "gemini-2.0-flash-lite": "gemini-2.5-flash-lite",
}
# 自托管本地推理运行时：无 Key 时可用占位凭据直连本机端点，并施加有界的生成默认值。
# 刻意**不含 custom**——custom 是"自定义 OpenAI 兼容接口 / 聚合网关"，常指向远程
# 大模型（如 claude-sonnet-5）。把它当本地会带来两处错误行为：缺 Key 时把字面量
# "local" 当 Bearer 发给远端网关（得到难懂的 401 invalid_bearer_token，而不是
# "缺少 API Key"），并把远端回答截断到 2048 tokens / 120s 超时。
# 与 research_agent._SELF_HOSTED_PROVIDERS、Host 侧 is_local_llm_provider 语义一致。
LOCAL_PROVIDERS = frozenset({"ollama", "llama_cpp", "llamacpp", "local", "lmstudio", "vllm", "sglang"})
_LOCAL_PROVIDERS = LOCAL_PROVIDERS
_LOCAL_MAX_OUTPUT_TOKENS = 2048
_LOCAL_REQUEST_TIMEOUT_SECONDS = 120
# 云端请求的兜底时限。本地模型早已显式设了 timeout，云端却依赖各 SDK 的默认值：
# openai 默认 600s、anthropic 默认 600s、google 默认无上限，且流式请求一旦服务端
# 停止发送，连接会一直挂着。认知轮等待的是「这一轮什么时候结束」，没有上限就
# 会让 tick 与整个目标一起停在一次挂起的请求上。
_CLOUD_REQUEST_TIMEOUT_SECONDS = 600
# 流式中断检测：两次 chunk 之间超过这个时间视为连接已死。单独设它，是因为总时限
# 管不住「一直有输出但永远不结束」的慢速流。
_CLOUD_STREAM_CHUNK_TIMEOUT_SECONDS = 120
_OPENCODE_USER_AGENT = "trilobite/0.1.0"
# 与 Host 侧 is_local_llm_provider 同一口径：本地运行时不需要 Key，
# 且监听端口是动态分配的，不能沿用会话绑定里的地址快照。
_LOCAL_LLM_PROVIDERS = frozenset({"ollama", "llamacpp", "lmstudio", "vllm", "sglang"})
_llm_session_id: ContextVar[str | None] = ContextVar("tlb_llm_session_id", default=None)
# 对话级模型绑定：由 run_chat 在回合开始时按 session_id 解析后绑定。
# 结构：{"provider", "model", "baseUrl"/"base_url", "reasoningEffort", ...} 的内联快照。
# 未绑定（None）时回落到 AgentSettings 的全局配置。
_llm_override: ContextVar[dict[str, Any] | None] = ContextVar(
    "tlb_llm_override", default=None
)


def bind_llm_override(override: dict[str, Any] | None) -> Token[dict[str, Any] | None]:
    """绑定当前回合的对话级模型覆盖（下一轮生效由调用方保证）。"""
    return _llm_override.set(override or None)


def reset_llm_override(token: Token[dict[str, Any] | None]) -> None:
    _llm_override.reset(token)


def current_llm_override() -> dict[str, Any] | None:
    return _llm_override.get()


def effective_llm_settings(settings: AgentSettings | None = None) -> AgentSettings:
    """Project the bound target onto settings for routing outside get_llm()."""
    settings = settings or AgentSettings()
    override = current_llm_override()
    if not override:
        return settings
    return settings.model_copy(update={
        "tlb_llm_provider": str(override.get("provider") or settings.tlb_llm_provider),
        "tlb_llm_model": str(override.get("model") or settings.tlb_llm_model),
        "tlb_llm_base_url": override.get("baseUrl") or override.get("base_url") or "",
    })


def resolve_conversation_llm(req) -> dict[str, Any] | None:
    """Synchronous binding lookup for callers already outside the event loop."""
    override = getattr(req, "llm_override", None)
    if override:
        return copy.deepcopy(override)
    session_id = (req.session_id or "").strip()
    if session_id:
        try:
            from tlb_agent.core import host_client

            return host_client.get_conversation_llm_override(session_id)
        except Exception:
            pass
    return None


async def prepare_run_llm(req) -> dict[str, Any]:
    """Freeze one server-side target for both admission and inference."""
    cached = getattr(req, "_run_llm_config", None)
    if cached is not None:
        return copy.deepcopy(cached)
    # Only the returned result is applied on the event loop. A cancelled worker
    # must never mutate the live request after its run has stopped.
    lookup = copy.copy(req)
    lookup.llm_override = copy.deepcopy(getattr(req, "llm_override", None))
    settings = AgentSettings()
    override = await asyncio.to_thread(resolve_conversation_llm, lookup)
    config = copy.deepcopy(override or {})
    config["provider"] = str(config.get("provider") or settings.tlb_llm_provider).strip().lower()
    config["model"] = str(config.get("model") or settings.tlb_llm_model)
    # A binding without a URL uses that provider's default, not another
    # provider's globally configured endpoint.
    config["baseUrl"] = (
        (config.get("baseUrl") or config.get("base_url") or "")
        if override else (settings.tlb_llm_base_url or "")
    )
    # 本地运行时的监听端口随模型重启而变：会话绑定里的地址可能已经失效，
    # 一律以 Host 当前记录的 profile 地址为准，否则切回该对话只剩 Connection error。
    if is_local_llm_provider(config.get("provider")):
        latest = await asyncio.to_thread(
            latest_local_base_url, str(config["provider"]), str(config["model"])
        )
        if latest:
            config["baseUrl"] = latest
    req._run_llm_config = copy.deepcopy(config)
    return config


def _load_llm_keys() -> dict[str, str]:
    """解析 Rust spawn 时注入的 TLB_LLM_KEYS（JSON map: provider -> key）。

    边界：Key 由 Host 从既有 Keychain 读取后一次性注入，Python 不新增读取路径。
    """
    raw = (AgentSettings().tlb_llm_keys or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if v}


def resolve_api_key(provider: str) -> str | None:
    """按 Provider 取 API Key：优先多 Provider 表，回落全局单 Key。"""
    provider = (provider or "").lower()
    keys = _load_llm_keys()
    if provider in keys:
        return keys[provider]
    settings = AgentSettings()
    if provider == (settings.tlb_llm_provider or "").lower():
        return settings.tlb_api_key or None
    return None


def is_local_llm_provider(provider: str | None) -> bool:
    """本地/自托管 Provider：不需要 API Key，地址由本地运行时决定。"""
    return (provider or "").strip().lower() in _LOCAL_LLM_PROVIDERS


def latest_local_base_url(provider: str, model: str) -> str | None:
    """取 Host 当前记录的本地运行时地址。

    本地模型每次重启都会换端口，会话绑定里存下的 baseUrl 很快失效；此时若照旧
    发请求，用户只会看到 Connection error。取不到（或模型不匹配）时返回 None，
    由调用方保留原值，避免把地址抹成空串。
    """
    try:
        from tlb_agent.core import host_client

        snapshot = host_client.get_app_config(timeout=5)
    except Exception:
        return None
    profiles = ((snapshot.get("llm") or {}).get("profiles") or {})
    profile = profiles.get(provider) or {}
    if str(profile.get("model") or "").strip() != model.strip():
        return None
    url = str(profile.get("baseUrl") or "").strip()
    return url or None


def bind_llm_session(session_id: str | None) -> Token[str | None]:
    """Bind the current conversation id for OpenCode Go routing/caching."""
    return _llm_session_id.set((session_id or "").strip() or None)


def current_llm_session_id() -> str | None:
    """当前 run 绑定的会话 id（只读）；未绑定时为 None。"""
    return _llm_session_id.get()


def reset_llm_session(token: Token[str | None]) -> None:
    _llm_session_id.reset(token)


def _uses_opencode_go(provider: str, base_url: str | None) -> bool:
    return provider == "opencode" or gateway_provider("custom", base_url) == "opencode"


def _opencode_default_headers(session_id: str | None) -> dict[str, str]:
    resolved = (
        (session_id or "").strip()
        or (_llm_session_id.get() or "")
        or str(uuid.uuid4())
    )
    return {
        "User-Agent": _OPENCODE_USER_AGENT,
        "x-opencode-session": resolved,
    }


def _attach_opencode_headers(
    kwargs: dict,
    provider: str,
    base_url: str | None,
    session_id: str | None,
) -> dict:
    if _uses_opencode_go(provider, base_url):
        kwargs["default_headers"] = _opencode_default_headers(session_id)
    return kwargs


def _restore_deepseek_reasoning_content(
    input_: LanguageModelInput,
    payload: dict[str, Any],
    model: BaseChatModel,
) -> dict[str, Any]:
    """Replay DeepSeek's reasoning field on assistant history messages.

    DeepSeek requires the exact ``reasoning_content`` from a thinking response
    to be sent back while continuing a tool-calling turn.  Assistant turns that
    never produced thought still need the field (as an empty string).  LangChain
    stores the value in ``AIMessage.additional_kwargs`` but the OpenAI
    serializer drops it.
    """
    source_messages = model._convert_input(input_).to_messages()
    request_messages = payload.get("messages", [])
    source_assistants = [
        message for message in source_messages if isinstance(message, AIMessage)
    ]
    request_assistants = [
        message
        for message in request_messages
        if isinstance(message, dict) and message.get("role") == "assistant"
    ]
    for source, request in zip(source_assistants, request_assistants, strict=False):
        reasoning = source.additional_kwargs.get("reasoning_content")
        if reasoning is not None:
            request["reasoning_content"] = reasoning
    for request in request_assistants:
        request.setdefault("reasoning_content", "")
    return payload


def _cloud_timeouts(client: str) -> dict:
    """Request deadline per SDK, keyed by the field name that client actually accepts.

    Each LangChain chat client names this differently (``request_timeout`` /
    ``default_request_timeout`` / ``timeout``); passing all three would push the
    strangers into ``model_kwargs`` and ship them to the provider as unknown params.
    Only the field the client declares is returned, so an explicit override placed
    in ``model_kwargs`` still wins via ``setdefault`` at the call site.
    """
    if client == "anthropic":
        return {"default_request_timeout": _CLOUD_REQUEST_TIMEOUT_SECONDS}
    if client == "gemini":
        return {"timeout": _CLOUD_REQUEST_TIMEOUT_SECONDS}
    # openai / deepseek / openai_compatible
    return {
        "request_timeout": _CLOUD_REQUEST_TIMEOUT_SECONDS,
        "stream_chunk_timeout": _CLOUD_STREAM_CHUNK_TIMEOUT_SECONDS,
    }


def _deepseek_chat_model(**kwargs: Any) -> BaseChatModel:
    from langchain_deepseek import ChatDeepSeek

    class TrilobiteChatDeepSeek(ChatDeepSeek):
        def _create_chat_result(self, response, generation_info=None):
            result = super()._create_chat_result(response, generation_info)
            raw = response if isinstance(response, dict) else response.model_dump()
            for generation in result.generations:
                retain_cache_usage(generation.message, raw.get("usage"))
            return result

        def _convert_chunk_to_generation_chunk(self, chunk, default_chunk_class, base_generation_info):
            converted = super()._convert_chunk_to_generation_chunk(
                chunk, default_chunk_class, base_generation_info,
            )
            if converted is not None:
                retain_cache_usage(converted.message, chunk.get("usage"))
            return converted

        def _get_request_payload(
            self,
            input_: LanguageModelInput,
            *,
            stop: list[str] | None = None,
            **request_kwargs: Any,
        ) -> dict[str, Any]:
            payload = super()._get_request_payload(
                input_, stop=stop, **request_kwargs
            )
            return _restore_deepseek_reasoning_content(input_, payload, self)

    return TrilobiteChatDeepSeek(**kwargs)


def _anthropic_chat_model(**kwargs: Any) -> BaseChatModel:
    from langchain_anthropic import ChatAnthropic

    class TrilobiteChatAnthropic(ChatAnthropic):
        def _get_request_payload(self, input_: LanguageModelInput, *, stop=None, **request_kwargs):
            payload = super()._get_request_payload(input_, stop=stop, **request_kwargs)
            return apply_prompt_cache(payload, messages_api=True)

        def _make_message_chunk_from_anthropic_event(self, event, **event_kwargs):
            chunk, block = super()._make_message_chunk_from_anthropic_event(event, **event_kwargs)
            # Emit cumulative usage exactly once, including on SDK versions that
            # also emit input usage at message_start.
            if event.type == "message_start" and chunk is not None:
                chunk.usage_metadata = None
            return chunk, block

        def _create(self, payload):
            response = super()._create(payload)
            if not payload.get("stream"):
                return response

            def events():
                initial_usage: dict[str, Any] = {}
                try:
                    for event in response:
                        yield merge_anthropic_stream_usage(event, initial_usage)
                finally:
                    response.close()

            return events()

        async def _acreate(self, payload):
            response = await super()._acreate(payload)
            if not payload.get("stream"):
                return response

            async def events():
                initial_usage: dict[str, Any] = {}
                try:
                    async for event in response:
                        yield merge_anthropic_stream_usage(event, initial_usage)
                finally:
                    await response.close()

            return events()

    return TrilobiteChatAnthropic(**kwargs)


def _openai_compatible_chat_model(*, cache_breakpoints: bool = False, **kwargs: Any) -> BaseChatModel:
    """ChatOpenAI-compatible client that retains non-standard reasoning deltas."""
    from langchain_openai import ChatOpenAI

    class TrilobiteChatOpenAICompatible(ChatOpenAI):
        def _get_request_payload(self, input_: LanguageModelInput, *, stop=None, **request_kwargs):
            payload = super()._get_request_payload(input_, stop=stop, **request_kwargs)
            return apply_prompt_cache(payload, messages_api=False) if cache_breakpoints else payload

        def _create_chat_result(self, response, generation_info=None):
            result = super()._create_chat_result(response, generation_info)
            raw = response if isinstance(response, dict) else response.model_dump()
            for generation in result.generations:
                retain_cache_usage(generation.message, raw.get("usage"))
            return result

        def _convert_chunk_to_generation_chunk(
            self,
            chunk: dict,
            default_chunk_class: type,
            base_generation_info: dict | None,
        ):
            generation_chunk = super()._convert_chunk_to_generation_chunk(
                chunk, default_chunk_class, base_generation_info
            )
            if generation_chunk is not None:
                retain_cache_usage(generation_chunk.message, chunk.get("usage"))
            choices = chunk.get("choices")
            if not choices or generation_chunk is None:
                return generation_chunk
            message = generation_chunk.message
            if not isinstance(message, AIMessageChunk):
                return generation_chunk
            delta = choices[0].get("delta") or {}
            reasoning = reasoning_text_from_mapping(delta)
            if reasoning:
                message.additional_kwargs["reasoning_content"] = reasoning
            return generation_chunk

    return TrilobiteChatOpenAICompatible(**kwargs)


def _normalize_vision_model(model: str) -> str:
    cleaned = model.strip()
    return _DEPRECATED_VISION_MODELS.get(cleaned, cleaned)


_TEMPLATE_THINKING_PROVIDERS = frozenset({"llamacpp", "llama_cpp", "local"})
_TEMPLATE_THINKING_TTL_SECONDS = 600.0
# base_url -> (缓存时刻, 是否含 enable_thinking；None=探测失败)
_template_thinking_cache: dict[str, tuple[float, bool | None]] = {}


def _props_url(base_url: str) -> str:
    """llama-server 的 /props 挂在根路径，而 provider 的 base_url 通常以 /v1 结尾。"""
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[: -len("/v1")]
    return f"{root}/props"


def _probe_template_thinking(base_url: str) -> bool | None:
    """探测当前加载模型的模板是否接受 chat_template_kwargs.enable_thinking。

    返回 True=模板含该变量、False=明确不含、None=探测不了（端点不支持 /props、
    超时或返回非 JSON）。None 按“照常注入”处理：老版本运行时没有 /props，
    若因探测失败就不发参数，思考模型会被永久锁死在“不能思考”。
    """
    key = base_url.rstrip("/")
    now = time.monotonic()
    cached = _template_thinking_cache.get(key)
    if cached is not None and now - cached[0] < _TEMPLATE_THINKING_TTL_SECONDS:
        return cached[1]
    support: bool | None = None
    try:
        with urllib.request.urlopen(_props_url(base_url), timeout=1.5) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
        template = payload.get("chat_template") if isinstance(payload, dict) else None
        if isinstance(template, str) and template:
            support = "enable_thinking" in template
    except Exception:
        support = None
    _template_thinking_cache[key] = (now, support)
    return support


def _strip_unsupported_template_thinking(
    kwargs: dict, provider: str, base_url: str | None
) -> None:
    """明确探测到模板没有 enable_thinking 变量时，撤回该参数。

    本地跑的不止 Qwen：Gemma 3、Llama 3.x 的常规模板没有思考段，给它们塞
    chat_template_kwargs 没有意义。按模板内容判断，而不是按模型名猜测。
    """
    if provider.strip().lower() not in _TEMPLATE_THINKING_PROVIDERS or not base_url:
        return
    extra = kwargs.get("extra_body")
    if not isinstance(extra, dict):
        return
    template_kwargs = extra.get("chat_template_kwargs")
    if not isinstance(template_kwargs, dict) or "enable_thinking" not in template_kwargs:
        return
    if _probe_template_thinking(base_url) is not False:
        return
    remaining = {k: v for k, v in template_kwargs.items() if k != "enable_thinking"}
    if remaining:
        extra["chat_template_kwargs"] = remaining
    else:
        extra.pop("chat_template_kwargs", None)


def _openai_compatible_kwargs(
    provider: str,
    model: str,
    api_key: str | None,
    base_url: str | None,
    session_id: str | None = None,
) -> dict:
    """Build bounded defaults for OpenAI-compatible local runtimes."""
    kwargs: dict = {"model": model}
    if api_key:
        kwargs["api_key"] = api_key
    elif provider in _LOCAL_PROVIDERS:
        kwargs["api_key"] = "local"
    if base_url:
        kwargs["base_url"] = base_url
    _attach_opencode_headers(kwargs, provider, base_url, session_id)
    if gateway_provider(provider, base_url) == "openrouter":
        resolved_session = (session_id or _llm_session_id.get() or "").strip()
        if resolved_session:
            kwargs.setdefault("default_headers", {})["x-session-id"] = resolved_session[:256]
        # Custom endpoints otherwise disable LangChain's automatic stream usage.
        kwargs["stream_usage"] = True
    elif gateway_provider(provider, base_url) == "opencode":
        kwargs["stream_usage"] = True

    if provider in _LOCAL_PROVIDERS:
        # A malformed chat template or an over-thinking local model must not
        # keep generating indefinitely. Streaming requests still remain
        # cancellable through the per-run cancellation endpoint.
        kwargs.update(
            max_tokens=_LOCAL_MAX_OUTPUT_TOKENS,
            timeout=_LOCAL_REQUEST_TIMEOUT_SECONDS,
            max_retries=0,
        )
        if "qwen" in model.lower():
            # Qwen recommends non-greedy sampling; greedy decoding is more
            # prone to repetition loops on tool-call prompts.
            kwargs.update(
                temperature=0.7,
                top_p=0.8,
                presence_penalty=1.5,
            )
    return kwargs


def _build_chat_model(
    provider: str,
    model: str,
    api_key: str | None,
    base_url: str | None,
    inference: InferenceOptions | None = None,
    purpose: InvocationPurpose = "default",
    session_id: str | None = None,
    generation_overrides: dict[str, Any] | None = None,
) -> BaseChatModel:
    provider = provider.lower()
    base_url = base_url or None
    routed_provider = gateway_provider(provider, base_url)
    if not base_url:
        base_url = {
            "openrouter": "https://openrouter.ai/api/v1",
            "opencode": "https://opencode.ai/zen/go/v1",
        }.get(routed_provider)
    _ = generation_overrides  # context_window 等由调用方在 resolve_context_window 使用

    if provider == "deepseek" and not base_url:
        base_url = "https://api.deepseek.com"

    adapter = resolve_provider_adapter(provider, model, base_url)
    if routed_provider == "opencode" and base_url:
        base_url = opencode_endpoint(base_url, adapter.protocol)
    resolved = resolve_inference_options(
        inference_provider(routed_provider, model, adapter),
        model,
        inference,
        purpose=purpose,
    )

    if adapter.client == "anthropic":
        if routed_provider == "opencode":
            kwargs: dict = {
                "model": model,
                "base_url": _opencode_messages_base_url(base_url),
                **resolved.model_kwargs,
            }
            _attach_opencode_headers(kwargs, provider, base_url, session_id)
        else:
            kwargs = {"model_name": model, **resolved.model_kwargs}
            if base_url:
                kwargs["base_url"] = base_url.rstrip("/").removesuffix("/v1")
            if custom_provider(provider) is not None:
                # 用户自建的 Anthropic 兼容平台几乎都是「beta 代理」：即使请求走
                # 非 beta 的 /v1/messages，响应里也会带 context_management /
                # iterations 这类 beta 字段。GA 事件类型里没有这些字段，SDK 只能
                # 按 extra="allow" 留成裸 dict，而 langchain 在 message_delta 分支
                # 直接 context_management.model_dump() → AttributeError。
                # 空 betas 只是让客户端走 beta 通道（事件类型与服务端字段集一致），
                # 不启用任何 beta 特性；官方 anthropic 与 opencode 网关不在此列。
                kwargs.setdefault("betas", [])
        if api_key:
            kwargs["api_key"] = api_key
        for key, value in _cloud_timeouts("anthropic").items():
            kwargs.setdefault(key, value)
        return _anthropic_chat_model(**kwargs)

    if adapter.client == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        kwargs = {"model": model, **resolved.model_kwargs}
        if api_key:
            kwargs["google_api_key"] = api_key
        if base_url:
            # 指向非官方根地址（如 OpenCode 的 /inference/go/google）时，
            # google-genai 会拼接 /{api_version}/models/{model}:generateContent。
            kwargs["base_url"] = base_url.rstrip("/")
            root = transport_root(routed_provider, "google")
            if root is not None and root.api_version:
                kwargs["api_version"] = root.api_version
        if _uses_opencode_go(provider, base_url):
            # google 客户端用 additional_headers，而不是 default_headers。
            kwargs["additional_headers"] = _opencode_default_headers(session_id)
        for key, value in _cloud_timeouts("gemini").items():
            kwargs.setdefault(key, value)
        return ChatGoogleGenerativeAI(**kwargs)  # type: ignore[arg-type]

    if adapter.client == "deepseek":
        kwargs = {"model": model, **resolved.model_kwargs}
        if api_key:
            kwargs["api_key"] = api_key
        if base_url:
            kwargs["base_url"] = base_url
        _attach_opencode_headers(kwargs, provider, base_url, session_id)
        if routed_provider == "opencode":
            kwargs["stream_usage"] = True
        for key, value in _cloud_timeouts("deepseek").items():
            kwargs.setdefault(key, value)
        return _deepseek_chat_model(**kwargs)

    from langchain_openai import ChatOpenAI
    kwargs = _openai_compatible_kwargs(
        provider, model, api_key, base_url, session_id=session_id
    )
    kwargs.update(resolved.model_kwargs)
    # 本地运行时：模板没有思考变量时撤回 chat_template_kwargs（Gemma/Llama 等）。
    _strip_unsupported_template_thinking(kwargs, provider, base_url)
    # 本地模型已在 _openai_compatible_kwargs 里设了更紧的 timeout；再补一次
    # request_timeout 会与 timeout 别名撞车（同一字段两个值），所以只补云端。
    if provider not in _LOCAL_PROVIDERS:
        for key, value in _cloud_timeouts("openai").items():
            kwargs.setdefault(key, value)
    if adapter.use_responses_api:
        # Grok / GPT Luna / Muse Spark 只提供 OpenAI Responses 协议，用
        # chat/completions 会报 401「not supported for format oa-compat」。
        # ChatOpenAI 会在 base_url（…/zen/go/v1/）之后拼 /responses。
        kwargs["use_responses_api"] = True
        # OpenCode Go 是无状态代理网关：工具轮后若把上一轮的 reasoning item / 消息 id
        # 原样回放，网关查不到该 item 会报 400「Referenced reasoning item 'rs_…'
        # was not found or has expired」，导致 ReAct 循环一轮即断。store=False 按
        # 无状态语义丢弃这些不可解析的引用，与 provider_adapters.replay_reasoning=False
        # 的既定语义一致。
        kwargs["store"] = False
    if adapter.client == "openai_compatible":
        cache_model = model.lower().split(":", 1)[0]
        explicit_cache = routed_provider == "openrouter" and (
            cache_model.startswith(("anthropic/claude-", "~anthropic/claude-"))
            or cache_model in {
                "deepseek/deepseek-v3.2", "qwen/qwen3-max", "qwen/qwen-plus",
                "qwen/qwen3.6-plus", "qwen/qwen3-coder-plus", "qwen/qwen3-coder-flash",
            }
        )
        return _openai_compatible_chat_model(cache_breakpoints=explicit_cache, **kwargs)
    return ChatOpenAI(**kwargs)


def get_llm(
    settings: AgentSettings | None = None,
    inference: InferenceOptions | None = None,
    *,
    purpose: InvocationPurpose = "default",
    session_id: str | None = None,
) -> BaseChatModel:
    """根据环境变量返回对应 Provider 的 LangChain ChatModel 实例。

    Rust spawn 时通过 TLB_LLM_PROVIDER / TLB_LLM_MODEL /
    TLB_LLM_BASE_URL / TLB_API_KEY 注入配置，无需写 keychain。

    对话级模型绑定：若当前回合已通过 ``bind_llm_override`` 绑定了该对话的
    模型覆盖（provider/model/baseUrl/生成参数），优先使用之；未绑定时回落
    到全局 settings。切换由会话索引驱动，下一轮生效，不重启 sidecar。
    """
    if settings is None:
        settings = AgentSettings()

    ov = _llm_override.get()
    if ov:
        provider = str(ov.get("provider") or settings.tlb_llm_provider)
        model = str(ov.get("model") or settings.tlb_llm_model)
        base_url = ov.get("baseUrl") or ov.get("base_url") or None
        api_key = resolve_api_key(provider)
        if provider.lower() not in _LOCAL_PROVIDERS and not api_key:
            raise LLMConfigError(
                f"对话绑定的模型 {provider}/{model} 缺少 API Key，"
                f"请在设置中为 {provider} 配置密钥"
            )
        return _build_chat_model(
            provider,
            model,
            api_key,
            base_url,
            inference,
            purpose,
            session_id=session_id,
            generation_overrides=_generation_overrides(ov),
        )

    return _build_chat_model(
        settings.tlb_llm_provider,
        settings.tlb_llm_model,
        settings.tlb_api_key or None,
        settings.tlb_llm_base_url or None,
        inference,
        purpose,
        session_id=session_id,
    )


def _generation_overrides(ov: dict[str, Any]) -> dict[str, Any]:
    """从对话覆盖快照中提取生成参数（camelCase 或 snake_case 均接受）。"""
    out: dict[str, Any] = {}
    ctx = ov.get("contextWindowTokens") or ov.get("context_window_tokens")
    if ctx:
        out["context_window_tokens"] = int(ctx)
    return out


class LLMConfigError(RuntimeError):
    """模型配置不完整（如缺少 API Key）时抛出，避免静默回落。"""


def get_vision_llm(
    settings: AgentSettings | None = None,
    *,
    session_id: str | None = None,
) -> BaseChatModel:
    """返回专门用于图片识别的 ChatModel 实例。"""
    if settings is None:
        settings = AgentSettings()

    api_key = settings.tlb_vision_api_key or settings.tlb_api_key or None
    return _build_chat_model(
        settings.tlb_vision_provider,
        _normalize_vision_model(settings.tlb_vision_model),
        api_key,
        settings.tlb_vision_base_url or None,
        None,
        "background",
        session_id=session_id,
    )
