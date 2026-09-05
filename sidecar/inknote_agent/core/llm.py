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
) -> dict:
    """Build bounded defaults for OpenAI-compatible local runtimes."""
    kwargs: dict = {"model": model}
    if api_key:
        kwargs["api_key"] = api_key
    elif provider in _LOCAL_PROVIDERS:
        kwargs["api_key"] = "local"
    if base_url:
        kwargs["base_url"] = base_url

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
        return _deepseek_chat_model(**kwargs)

    from langchain_openai import ChatOpenAI
    kwargs = _openai_compatible_kwargs(provider, model, api_key, base_url)
    kwargs.update(resolved.model_kwargs)
    return ChatOpenAI(**kwargs)


def get_llm(
    settings: AgentSettings | None = None,
    inference: InferenceOptions | None = None,
    *,
    purpose: InvocationPurpose = "default",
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
    )


def get_vision_llm(settings: AgentSettings | None = None) -> BaseChatModel:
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
    )
