"""MCP 官方目录只读搜索（REQ-MCP-02）。

- 只读：仅 GET 官方 registry 的 JSON 接口，超时与响应大小受限；
- 推荐条目的运行命令与包名由确定性规则从目录原始字段推导（npm → npx、pypi → uvx），
  不允许模型自行拼装；
- 推荐结果只能写入草稿（``create_draft``），不会启用或连接服务；
- 结果带来源与查询时刻。
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Any

REGISTRY_URL = "https://registry.modelcontextprotocol.io/v0/servers"
_TIMEOUT = 15
_MAX_BYTES = 2 * 1024 * 1024


class CatalogError(RuntimeError):
    pass


def _fetch(query: str, limit: int) -> dict[str, Any]:
    params = urllib.parse.urlencode({"search": query, "limit": max(1, min(limit, 20))})
    req = urllib.request.Request(
        f"{REGISTRY_URL}?{params}", headers={"Accept": "application/json", "User-Agent": "Trilobite-MCP"}
    )
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:  # noqa: S310 固定官方地址
            raw = resp.read(_MAX_BYTES + 1)
    except Exception as exc:  # noqa: BLE001
        raise CatalogError(f"目录查询失败：{exc}") from exc
    if len(raw) > _MAX_BYTES:
        raise CatalogError("目录响应过大，已放弃")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise CatalogError("目录返回非 JSON 内容") from exc
    if not isinstance(data, dict):
        raise CatalogError("目录返回结构不合法")
    return data


def _launch_from_package(pkg: dict[str, Any]) -> tuple[str, str] | None:
    """由包的原始字段确定性推导启动命令；无法识别的运行时返回 None。"""
    rtype = str(pkg.get("registryType", "")).lower()
    ident = str(pkg.get("identifier", "")).strip()
    version = str(pkg.get("version", "")).strip()
    if not ident or any(ch.isspace() for ch in ident):
        return None
    if rtype == "npm":
        target = f"{ident}@{version}" if version else ident
        return f"npx -y {target}", "stdio"
    if rtype == "pypi":
        target = f"{ident}=={version}" if version else ident
        return f"uvx {target}", "stdio"
    return None


def _env_names(items: Any) -> tuple[list[str], list[str]]:
    required: list[str] = []
    optional: list[str] = []
    for env in items or []:
        if not isinstance(env, dict):
            continue
        name = str(env.get("name", "")).strip()
        if not name:
            continue
        (required if env.get("isRequired") else optional).append(name)
    return required, optional


def search(query: str, limit: int = 8) -> dict[str, Any]:
    """搜索官方目录，返回结构化候选与来源信息。"""
    q = (query or "").strip()
    if not q:
        raise CatalogError("搜索词不能为空")
    fetched_at = time.time()
    data = _fetch(q, limit)
    items: list[dict[str, Any]] = []
    for entry in data.get("servers", []) or []:
        server = entry.get("server", entry) if isinstance(entry, dict) else {}
        if not isinstance(server, dict) or not server.get("name"):
            continue
        options: list[dict[str, Any]] = []
        for pkg in server.get("packages", []) or []:
            if not isinstance(pkg, dict):
                continue
            launch = _launch_from_package(pkg)
            if launch is None:
                continue
            command, _ = launch
            required, optional = _env_names(pkg.get("environmentVariables"))
            options.append({
                "kind": "stdio",
                "command": command,
                "registry_type": pkg.get("registryType"),
                "identifier": pkg.get("identifier"),
                "required_env": required,
                "optional_env": optional,
            })
        for remote in server.get("remotes", []) or []:
            if not isinstance(remote, dict) or not str(remote.get("url", "")).startswith("https://"):
                continue
            required, optional = _env_names(remote.get("headers"))
            options.append({
                "kind": "http",
                "url": remote.get("url"),
                "remote_type": remote.get("type"),
                "required_env": required,
                "optional_env": optional,
            })
        items.append({
            "name": server.get("name"),
            "title": server.get("title") or server.get("name"),
            "description": str(server.get("description", ""))[:300],
            "repository": (server.get("repository") or {}).get("url", ""),
            "version": server.get("version", ""),
            "options": options,
        })
    return {
        "source": {"url": REGISTRY_URL, "host": urllib.parse.urlsplit(REGISTRY_URL).hostname},
        "query": q,
        "fetched_at": fetched_at,
        "count": len(items),
        "items": items[:limit],
    }


def create_draft(catalog_name: str, option_index: int, *, scope: str = "global", project_id: str = "") -> dict[str, Any]:
    """把一个目录候选写成草稿服务（不连接、不启用）。命令与 URL 取自目录原始推导结果。"""
    from tlb_agent.mcp import store

    result = search(catalog_name, limit=20)
    match = next((it for it in result["items"] if it["name"] == catalog_name), None)
    if match is None or not (0 <= option_index < len(match["options"])):
        raise CatalogError("未在目录中找到该候选的该运行方式")
    opt = match["options"][option_index]
    kwargs: dict[str, Any] = {
        "name": str(match["title"])[:80],
        # 目录里本来就有用途说明，加入草稿时直接带上，省去用户重填。
        "description": str(match.get("description", ""))[:200],
        "transport": opt["kind"],
        "command": opt.get("command", ""),
        "url": opt.get("url", ""),
        "declared_env": list(opt.get("required_env", [])),
        "scope": scope,
        "project_id": project_id,
    }
    server = store.create_server(**kwargs)
    view = server.public_view()
    view["env_status"] = {name: "已保存" for name in server.env_names}
    view["missing_env"] = store.missing_env(server.id)
    return {"server": view, "source": result["source"], "fetched_at": result["fetched_at"]}
