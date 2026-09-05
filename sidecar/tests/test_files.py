from inknote_agent.core import host_client


def test_write_workspace_file_posts_workspace_write(monkeypatch):
    seen = {}

    def fake_post(path, payload, *, timeout=30):
        seen["path"] = path
        seen["payload"] = payload
        return {"path": payload["path"], "created": True, "bytes": 4}

    monkeypatch.setattr(host_client, "_post", fake_post)
    out = host_client.write_workspace_file(path="docs/a.md", content="hi\n")
    assert seen["path"] == "/workspace/write"
    assert seen["payload"] == {"path": "docs/a.md", "content": "hi\n"}
    assert out["created"] is True
    assert out["path"] == "docs/a.md"
