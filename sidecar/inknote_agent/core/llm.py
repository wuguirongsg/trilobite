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
_llm_session_id: ContextVar[str | None] = ContextVar("inknote_llm_session_id", default=None)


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

    class InkNoteChatDeepSeek(ChatDeepSeek):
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

    return InkNoteChatDeepSeek(**kwargs)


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
) -> BaseChatModel:
    provider = provider.lower()
    base_url = base_url or None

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

    from langchain_openai import ChatOpenAI
    kwargs = _openai_compatible_kwargs(
        provider, model, api_key, base_url, session_id=session_id
    )
    kwargs.update(resolved.model_kwargs)
    return ChatOpenAI(**kwargs)


def get_llm(
    settings: AgentSettings | None = None,
    inference: InferenceOptions | None = None,
    *,
    purpose: InvocationPurpose = "default",
    session_id: str | None = None,
) -> BaseChatModel:
    """根据环境变量返回对应 Provider 的 LangChain ChatModel 实例。

    Rust spawn 时通过 INKNOTE_LLM_PROVIDER / INKNOTE_LLM_MODEL /
    INKNOTE_LLM_BASE_URL / INKNOTE_API_KEY 注入配置，无需写 keychain。
    """
    if settings is None:
        settings = AgentSettings()

    return _build_chat_model(
        settings.inknote_llm_provider,
        settings.inknote_llm_model,
        settings.inknote_api_key or None,
        settings.inknote_llm_base_url or None,
        inference,
        purpose,
        session_id=session_id,
    )


def get_vision_llm(
    settings: AgentSettings | None = None,
    *,
    session_id: str | None = None,
) -> BaseChatModel:
    """返回专门用于图片识别的 ChatModel 实例。"""
    if settings is None:
        settings = AgentSettings()

    api_key = settings.inknote_vision_api_key or settings.inknote_api_key or None
    return _build_chat_model(
        settings.inknote_vision_provider,
        _normalize_vision_model(settings.inknote_vision_model),
        api_key,
        settings.inknote_vision_base_url or None,
        None,
        "background",
        session_id=session_id,
    )
