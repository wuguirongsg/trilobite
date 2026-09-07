import json
from inknote_agent.core import host_client
from inknote_agent.tools import app_control as tools


def test_get_app_config_tool_calls_host_and_returns_json(monkeypatch):
    mock_payload = {
        "schemaVersion": 1,
        "capturedAt": "2026-09-07T12:00:00.000Z",
        "llm": {
            "activeProvider": "anthropic",
            "activeModel": "claude-sonnet-4-6",
            "baseUrl": None,
            "apiKeyConfigured": True,
            "reasoningEffort": "provider_default",
            "profiles": {
                "anthropic": {
                    "model": "claude-sonnet-4-6",
                    "baseUrl": None,
                    "reasoningEffort": "provider_default",
                    "maxOutputTokens": 4096,
                    "temperature": 0.7,
                    "apiKeyConfigured": True,
                }
            },
        },
        "git": {
            "remote": "https://github.com/example/trilobite.git",
            "branch": "main",
            "commitMessageTemplate": "feat: update",
            "sshKeyConfigured": False,
            "isGitRepo": True,
            "autoCommitIntervalMinutes": 0,
            "autoPushIntervalMinutes": 30,
        },
        "search": {
            "primaryEngine": "duckduckgo",
            "googleCseIdConfigured": False,
            "duckduckgoAvailable": True,
            "providersConfigured": {
                "tavily": True,
                "serper": False,
                "google": False,
                "bing": False,
            },
        },
        "environment": {
            "workspacePath": "/path/to/vault",
            "appDataDir": "/Users/user/.trilobite",
            "projectId": "p123",
            "language": "zh-CN",
            "theme": "system",
        },
        "features": {
            "scienceEnabled": False,
            "solversEnabled": False,
            "maxToolRounds": 24,
            "reflectionBeforeSave": True,
            "vision": {
                "enabled": False,
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "baseUrl": None,
                "apiKeyConfigured": False,
            },
            "imageGeneration": {
                "provider": "gemini",
                "model": "gemini-3.1-flash-image",
                "size": "1K",
                "quality": "auto",
                "apiKeyConfigured": False,
            },
        },
    }

    seen = {}

    def fake_send(method, path, payload=None, *, timeout=30):
        seen["method"] = method
        seen["path"] = path
        return 200, mock_payload

    monkeypatch.setattr(host_client, "_send", fake_send)

    out = tools.get_app_config.invoke({})
    assert seen == {"method": "GET", "path": "/app/config"}

    parsed = json.loads(out)
    assert parsed["schemaVersion"] == 1
    assert parsed["llm"]["activeProvider"] == "anthropic"
    assert parsed["llm"]["activeModel"] == "claude-sonnet-4-6"
    assert parsed["llm"]["apiKeyConfigured"] is True
    assert parsed["git"]["remote"] == "https://github.com/example/trilobite.git"
    assert parsed["git"]["isGitRepo"] is True
    assert parsed["search"]["primaryEngine"] == "duckduckgo"
    assert parsed["search"]["providersConfigured"]["tavily"] is True
    assert parsed["environment"]["workspacePath"] == "/path/to/vault"


def test_get_app_config_tool_has_no_plaintext_keys(monkeypatch):
    mock_payload = {
        "schemaVersion": 1,
        "capturedAt": "2026-09-07T12:00:00.000Z",
        "llm": {
            "activeProvider": "openai",
            "activeModel": "gpt-4o",
            "baseUrl": "https://api.openai.com/v1",
            "apiKeyConfigured": True,
            "reasoningEffort": "none",
            "profiles": {},
        },
        "git": {
            "remote": "",
            "branch": "main",
            "commitMessageTemplate": "",
            "sshKeyConfigured": False,
            "isGitRepo": False,
            "autoCommitIntervalMinutes": 0,
            "autoPushIntervalMinutes": 0,
        },
        "search": {
            "primaryEngine": "duckduckgo",
            "googleCseIdConfigured": False,
            "duckduckgoAvailable": True,
            "providersConfigured": {},
        },
        "environment": {
            "workspacePath": "/tmp/workspace",
            "appDataDir": "/tmp/.trilobite",
            "projectId": "p1",
            "language": "en-US",
            "theme": "dark",
        },
        "features": {
            "scienceEnabled": True,
            "solversEnabled": False,
            "maxToolRounds": 10,
            "reflectionBeforeSave": False,
            "vision": {
                "enabled": True,
                "provider": "openai",
                "model": "gpt-4o",
                "baseUrl": None,
                "apiKeyConfigured": True,
            },
            "imageGeneration": {
                "provider": "openai",
                "model": "dall-e-3",
                "size": "1024x1024",
                "quality": "standard",
                "apiKeyConfigured": True,
            },
        },
    }

    monkeypatch.setattr(host_client, "_send", lambda m, p, pl=None, timeout=30: (200, mock_payload))
    out = tools.get_app_config.invoke({})

    raw = out.lower()
    for forbidden in ["bearer", "secret", "sk-", "password", "keychain"]:
        assert forbidden not in raw, f"Leaked sensitive token: {forbidden}"
