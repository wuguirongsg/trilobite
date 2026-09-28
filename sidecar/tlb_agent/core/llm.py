import json
import uuid
from contextvars import ContextVar, Token
from typing import Any

from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage

from .settings import AgentSettings
from .inference import InferenceOptions, InvocationPurpose, resolve_inference_options

_DEPRECATED_VISION_MODELS: dict[str, str] = {
    "gemini-2.0-flash": "gemini-2.5-flash",
    "gemini-2.0-flash-exp": "gemini-2.5-flash",
    "gemini-2.0-flash-lite": "gemini-2.5-flash-lite",
}
_LOCAL_PROVIDERS = frozenset(
    {"ollama", "llamacpp", "lmstudio", "vllm", "sglang", "custom"}
)
_LOCAL_MAX_OUTPUT_TOKENS = 2048
_LOCAL_REQUEST_TIMEOUT_SECONDS = 120
_OPENCODE_USER_AGENT = "trilobite/0.1.0"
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


def bind_llm_session(session_id: str | None) -> Token[str | None]:
    """Bind the current conversation id for OpenCode Go routing/caching."""
    return _llm_session_id.set((session_id or "").strip() or None)


def reset_llm_session(token: Token[str | None]) -> None:
    _llm_session_id.reset(token)


def _uses_opencode_go(provider: str, base_url: str | None) -> bool:
    if provider == "opencode":
        return True
    url = (base_url or "").lower()
    return "opencode.ai" in url and "/zen/go" in url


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


# OpenCode Go 按模型把请求分发到三种不同协议的后端端点，客户端必须自行
# 选择正确的协议，否则网关对该模型无对应路由会直接返回 500。
# 参考 https://opencode.ai/docs/zh-cn/go/ 的「API 端点」表。
#
#   messages  -> https://opencode.ai/zen/go/v1/messages   （Anthropic Messages）
#   responses -> https://opencode.ai/zen/go/v1/responses  （OpenAI Responses）
#   chat      -> https://opencode.ai/zen/go/v1/chat/completions（OpenAI 兼容，默认）
_OPENCODE_MESSAGES_PREFIXES: tuple[str, ...] = (
    "union-alpha",
    "minimax-",
    "qwen3.6-plus",
    "qwen3.7-",
    "qwen3.8-",
)
_OPENCODE_RESPONSES_PREFIXES: tuple[str, ...] = (
    "grok-",
    "gpt-5.6-luna",
    "muse-spark-",
)


def _opencode_protocol(model: str) -> str:
    """按模型 ID 判断 OpenCode Go 应使用的协议：messages / responses / chat。

    采用宽松前缀匹配，因为网关同时接受文档中的完整 ID（如 deepseek-v4-flash）
    与短别名（如 deepseek-flash）。未命中任何特殊前缀时回落到 chat（OpenAI 兼容），
    这也是绝大多数模型（GLM / Kimi / DeepSeek / MiMo / LongCat / Hy）的协议。
    """
    model_l = model.strip().lower()
    if model_l.startswith(_OPENCODE_MESSAGES_PREFIXES):
        return "messages"
    if model_l.startswith(_OPENCODE_RESPONSES_PREFIXES):
        return "responses"
    return "chat"


def _is_opencode_deepseek_chat_model(model: str) -> bool:
    """Return whether an OpenCode model needs DeepSeek's chat adapter."""
    return (
        _opencode_protocol(model) == "chat"
        and model.strip().lower().startswith("deepseek-")
    )


def _opencode_messages_base_url(base_url: str | None) -> str:
    """把 OpenCode Go 的 base_url 归一化为 Anthropic SDK 期望的形式。

    Anthropic SDK 会在 base_url 之后自动拼接 ``/v1/messages``，而配置里的
    base_url 通常是 ``https://opencode.ai/zen/go/v1/``，直接传入会得到
    ``…/v1/v1/messages``。因此这里剥掉结尾的 ``/v1``。
    """
    url = (base_url or "https://opencode.ai/zen/go/v1/").strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[: -len("/v1")]
    return url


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


def _deepseek_chat_model(**kwargs: Any) -> BaseChatModel:
    from langchain_deepseek import ChatDeepSeek

    class TrilobiteChatDeepSeek(ChatDeepSeek):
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


def _normalize_vision_model(model: str) -> str:
    cleaned = model.strip()
    return _DEPRECATED_VISION_MODELS.get(cleaned, cleaned)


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
    _ = generation_overrides  # context_window 等由调用方在 resolve_context_window 使用

    if provider == "deepseek" and not base_url:
        base_url = "https://api.deepseek.com"

    resolved = resolve_inference_options(
        provider, model, inference, purpose=purpose
    )

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        kwargs: dict = {"model_name": model, **resolved.model_kwargs}
        if api_key:
            kwargs["api_key"] = api_key
        return ChatAnthropic(**kwargs)  # type: ignore[arg-type]

    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI
        kwargs = {"model": model, **resolved.model_kwargs}
        if api_key:
            kwargs["google_api_key"] = api_key
        return ChatGoogleGenerativeAI(**kwargs)  # type: ignore[arg-type]

    if provider == "deepseek":
        kwargs = {"model": model, **resolved.model_kwargs}
        if api_key:
            kwargs["api_key"] = api_key
        if base_url:
            kwargs["base_url"] = base_url
        _attach_opencode_headers(kwargs, provider, base_url, session_id)
        return _deepseek_chat_model(**kwargs)

    if provider == "opencode" and _is_opencode_deepseek_chat_model(model):
        # OpenCode exposes DeepSeek through an OpenAI-compatible chat endpoint,
        # but its streaming response still carries DeepSeek's non-standard
        # ``reasoning_content`` field.  ChatOpenAI intentionally ignores that
        # field; ChatDeepSeek preserves it and also replays it on tool turns.
        kwargs = {"model": model, **resolved.model_kwargs}
        if api_key:
            kwargs["api_key"] = api_key
        if base_url:
            kwargs["base_url"] = base_url
        _attach_opencode_headers(kwargs, provider, base_url, session_id)
        return _deepseek_chat_model(**kwargs)

    if provider == "opencode" and _opencode_protocol(model) == "messages":
        # Union Alpha / MiniMax / Qwen 系列只提供 Anthropic Messages 协议，
        # 用 OpenAI 兼容端点会 500。这里改走 ChatAnthropic，
        # base_url 归一化为 …/zen/go，由 SDK 拼出 …/zen/go/v1/messages。
        from langchain_anthropic import ChatAnthropic
        kwargs = {
            "model": model,
            "base_url": _opencode_messages_base_url(base_url),
            **resolved.model_kwargs,
        }
        if api_key:
            kwargs["api_key"] = api_key
        _attach_opencode_headers(kwargs, provider, base_url, session_id)
        return ChatAnthropic(**kwargs)  # type: ignore[arg-type]

    from langchain_openai import ChatOpenAI
    kwargs = _openai_compatible_kwargs(
        provider, model, api_key, base_url, session_id=session_id
    )
    kwargs.update(resolved.model_kwargs)
    if provider == "opencode" and _opencode_protocol(model) == "responses":
        # Grok / GPT Luna / Muse Spark 只提供 OpenAI Responses 协议，用
        # chat/completions 会报 401「not supported for format oa-compat」。
        # ChatOpenAI 会在 base_url（…/zen/go/v1/）之后拼 /responses。
        kwargs["use_responses_api"] = True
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
