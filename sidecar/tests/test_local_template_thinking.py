"""本地 llama.cpp 的模板级思考开关（REQ-LOCAL-THINKING）。

背景：llama-server 只认模板变量 `chat_template_kwargs.enable_thinking`，顶层
`enable_thinking` 被忽略；而模板默认是“开思考”，4B 级模型会把整个 token 预算
烧在 reasoning_content 上，正文为空（实测 2048 token 仍为空）。
"""

from tlb_agent.core import llm as llm_mod
from tlb_agent.core.inference import (
    InferenceOptions,
    get_reasoning_capabilities,
    resolve_inference_options,
)


def _template_kwargs(resolved) -> dict:
    extra = resolved.model_kwargs.get("extra_body") or {}
    return extra.get("chat_template_kwargs") or {}


def test_local_default_disables_thinking():
    """Provider 默认在本地路径按“不思考”处理，否则小模型永远出不来正文。"""
    resolved = resolve_inference_options("llamacpp", "tlb-qwen3-5-4b-q4km")

    assert _template_kwargs(resolved) == {"enable_thinking": False}


def test_local_auto_enables_thinking():
    resolved = resolve_inference_options(
        "llamacpp", "tlb-qwen3-5-4b-q4km", InferenceOptions(reasoning_effort="auto")
    )

    assert _template_kwargs(resolved) == {"enable_thinking": True}


def test_local_none_disables_thinking():
    resolved = resolve_inference_options(
        "llama_cpp",
        "gemma-3-4b-it",
        InferenceOptions(reasoning_effort="none"),
    )

    assert _template_kwargs(resolved) == {"enable_thinking": False}


def test_local_provider_default_effort_is_none():
    caps = get_reasoning_capabilities("llamacpp", "llama-3.1-8b-instruct")

    assert caps.supported is True
    assert caps.default_effort == "none"
    assert caps.can_disable is True
    assert "auto" in caps.efforts


def test_ollama_untouched_by_template_switch():
    """ollama 走自己的布尔思考机制，不该被模板级开关串味。"""
    resolved = resolve_inference_options(
        "ollama", "qwen3:8b", InferenceOptions(reasoning_effort="auto")
    )

    assert _template_kwargs(resolved) == {}


def test_cloud_openai_unchanged():
    resolved = resolve_inference_options(
        "openai", "gpt-5.2", InferenceOptions(reasoning_effort="auto")
    )

    assert "chat_template_kwargs" not in (resolved.model_kwargs.get("extra_body") or {})


def test_strip_when_template_lacks_thinking(monkeypatch):
    """Gemma / Llama 常规模板：探测到不含 enable_thinking 就撤回参数。"""
    monkeypatch.setattr(llm_mod, "_probe_template_thinking", lambda url: False)
    kwargs = {
        "extra_body": {
            "chat_template_kwargs": {"enable_thinking": False},
            "temperature": 0.2,
        }
    }

    llm_mod._strip_unsupported_template_thinking(
        kwargs, "llamacpp", "http://127.0.0.1:8080/v1"
    )

    assert "chat_template_kwargs" not in kwargs["extra_body"]
    assert kwargs["extra_body"]["temperature"] == 0.2


def test_keep_param_when_probe_unavailable(monkeypatch):
    """探测失败（老运行时没有 /props）时照常注入，不能把思考模型锁死。"""
    monkeypatch.setattr(llm_mod, "_probe_template_thinking", lambda url: None)
    kwargs = {"extra_body": {"chat_template_kwargs": {"enable_thinking": True}}}

    llm_mod._strip_unsupported_template_thinking(
        kwargs, "llamacpp", "http://127.0.0.1:8080/v1"
    )

    assert kwargs["extra_body"]["chat_template_kwargs"]["enable_thinking"] is True


def test_props_url_drops_v1_suffix():
    assert llm_mod._props_url("http://127.0.0.1:54621/v1") == "http://127.0.0.1:54621/props"
    assert llm_mod._props_url("http://127.0.0.1:54621/v1/") == "http://127.0.0.1:54621/props"
