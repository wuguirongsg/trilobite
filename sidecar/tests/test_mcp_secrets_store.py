"""MCP 凭据加密存储与服务配置的单测（REQ-MCP-01 / REQ-MCP-07）。"""

from __future__ import annotations

import json

import pytest

from tlb_agent.mcp import secrets as sec
from tlb_agent.mcp import store


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    return tmp_path


def test_secret_roundtrip_and_delete(data_dir):
    sec.set_secret("svc", "API_KEY", "s3cret-value")
    assert sec.get_secrets("svc") == {"API_KEY": "s3cret-value"}
    assert sec.list_secret_names("svc") == ["API_KEY"]
    assert sec.delete_secrets("svc") == 1
    assert sec.get_secrets("svc") == {}


def test_plaintext_never_on_disk(data_dir):
    sec.set_secret("svc", "TOKEN", "PLAINTEXT-MARKER-123")
    for path in (data_dir / "mcp").iterdir():
        assert "PLAINTEXT-MARKER-123" not in path.read_text(encoding="utf-8")


def test_tampered_ciphertext_fails_closed(data_dir):
    sec.set_secret("svc", "TOKEN", "abc")
    path = data_dir / "mcp" / "secrets.enc.json"
    env = json.loads(path.read_text(encoding="utf-8"))
    env["ct"] = env["ct"][:-4] + ("AAAA" if not env["ct"].endswith("AAAA") else "BBBB")
    path.write_text(json.dumps(env), encoding="utf-8")
    with pytest.raises(sec.SecretStoreError):
        sec.get_secrets("svc")


def test_corrupt_keyring_fails_closed(data_dir):
    sec.set_secret("svc", "TOKEN", "abc")
    (data_dir / "mcp" / "keyring.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(sec.SecretStoreError):
        sec.get_secrets("svc")


def test_rotate_keeps_secrets_readable(data_dir):
    sec.set_secret("svc", "TOKEN", "abc")
    old = json.loads((data_dir / "mcp" / "keyring.json").read_text())["current"]
    new = sec.rotate_master_key()
    assert new != old
    ring = json.loads((data_dir / "mcp" / "keyring.json").read_text())
    assert list(ring["keys"]) == [new]
    assert sec.get_secrets("svc") == {"TOKEN": "abc"}


def test_server_create_stores_names_only(data_dir):
    server = store.create_server(
        name="GitHub 工具",
        transport="stdio",
        command="npx -y @example/github-mcp",
        env={"GITHUB_TOKEN": "ghp_SECRET_VALUE"},
    )
    cfg_text = (data_dir / "mcp" / "servers.json").read_text(encoding="utf-8")
    assert "ghp_SECRET_VALUE" not in cfg_text
    assert server.env_names == ["GITHUB_TOKEN"]
    assert "ghp_SECRET_VALUE" not in json.dumps(server.public_view())
    assert store.missing_env(server.id) == []


def test_missing_env_reported_as_names(data_dir):
    server = store.create_server(
        name="x", transport="stdio", command="echo", env={"A_KEY": "1", "B_KEY": "2"}
    )
    sec.delete_secrets(server.id)
    assert store.missing_env(server.id) == ["A_KEY", "B_KEY"]


def test_delete_server_clears_secrets(data_dir):
    server = store.create_server(
        name="x", transport="stdio", command="echo", env={"K": "v"}
    )
    store.delete_server(server.id)
    assert sec.get_secrets(server.id) == {}
    with pytest.raises(store.McpStoreError):
        store.get_server(server.id)


def test_update_env_replaces_secrets(data_dir):
    server = store.create_server(name="x", transport="stdio", command="echo", env={"OLD": "1"})
    store.update_server(server.id, env={"NEW": "2"})
    assert sec.get_secrets(server.id) == {"NEW": "2"}
    assert store.get_server(server.id).env_names == ["NEW"]


def test_validation_rejects_bad_input(data_dir):
    with pytest.raises(store.McpStoreError):
        store.create_server(name="x", transport="stdio", command="")
    with pytest.raises(store.McpStoreError):
        store.create_server(name="x", transport="http", url="ftp://nope")
    with pytest.raises(store.McpStoreError):
        store.create_server(name="x", transport="stdio", command="echo", env={"bad-name": "1"})
    with pytest.raises(store.McpStoreError):
        store.create_server(name="x", transport="stdio", command="echo", scope="project")


def test_update_rejects_unknown_field(data_dir):
    server = store.create_server(name="x", transport="stdio", command="echo")
    with pytest.raises(store.McpStoreError):
        store.update_server(server.id, env_names=["HACK"])


def test_project_scope_filtering(data_dir):
    store.create_server(name="g", transport="stdio", command="echo", server_id="g-one")
    store.create_server(
        name="p", transport="stdio", command="echo", scope="project",
        project_id="proj-a", server_id="p-one",
    )
    ids_a = {s.id for s in store.list_servers("proj-a")}
    ids_b = {s.id for s in store.list_servers("proj-b")}
    assert ids_a == {"g-one", "p-one"}
    assert ids_b == {"g-one"}

def test_description_persists_and_is_validated(data_dir):
    server = store.create_server(
        name="demo", transport="stdio", command="echo", description="  本机操作  "
    )
    assert store.get_server(server.id).description == "本机操作"
    too_long = "长" * (store._MAX_DESCRIPTION + 1)
    with pytest.raises(store.McpStoreError):
        store.update_server(server.id, description=too_long)
    with pytest.raises(store.McpStoreError):
        store.create_server(name="x", transport="stdio", command="echo", description=too_long)


def test_legacy_config_without_description_still_loads(data_dir):
    store.create_server(name="demo", transport="stdio", command="echo")
    path = data_dir / "mcp" / "servers.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    for item in raw["servers"].values():
        item.pop("description", None)
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert [s.description for s in store.list_servers()] == [""]
