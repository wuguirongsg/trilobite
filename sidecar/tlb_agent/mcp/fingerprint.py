"""MCP 工具指纹：名称 + 参数 schema + 描述的稳定哈希，用于检测服务升级后工具悄悄变化（REQ-MCP-04）。"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def _tool_record(tool: Any) -> dict[str, Any]:
    if isinstance(tool, dict):
        name = tool.get("name", "")
        desc = tool.get("description", "") or ""
        schema = tool.get("inputSchema") or tool.get("input_schema") or {}
    else:
        name = getattr(tool, "name", "")
        desc = getattr(tool, "description", "") or ""
        schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {}
    return {"name": str(name), "description": str(desc), "schema": schema}


def compute_fingerprint(tools: list[Any]) -> str:
    """对工具列表计算稳定指纹（与顺序无关，键已排序）。"""
    records = sorted((_tool_record(t) for t in tools), key=lambda r: r["name"])
    canonical = json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def diff_tools(old: list[dict[str, Any]], new: list[Any]) -> dict[str, list[str]]:
    """比较旧快照（``_tool_record`` 形态）与新工具，返回新增/删除/修改的工具名。"""
    old_map = {r["name"]: r for r in old}
    new_records = {r["name"]: r for r in (_tool_record(t) for t in new)}
    added = sorted(set(new_records) - set(old_map))
    removed = sorted(set(old_map) - set(new_records))
    changed = sorted(
        name
        for name in set(old_map) & set(new_records)
        if json.dumps(old_map[name], sort_keys=True) != json.dumps(new_records[name], sort_keys=True)
    )
    return {"added": added, "removed": removed, "changed": changed}


def snapshot(tools: list[Any]) -> list[dict[str, Any]]:
    """保存工具快照（不含任何密钥），供下次连接比对。"""
    return [_tool_record(t) for t in tools]
