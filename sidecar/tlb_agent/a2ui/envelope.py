"""A2UI envelope 校验（server → client 四种消息）——第一道闸门。

字段名以本模块为准（单一 adapter 层）：我们只实现设计文档 §2 确定的子集，
与官方 `server_to_client.json` 的逐字段差异核对记在设计文档的"核查说明"中。
"""

from __future__ import annotations

from typing import Any

from tlb_agent.a2ui.catalog import PROTOCOL_VERSION

MESSAGE_KINDS: tuple[str, ...] = (
    "createSurface",
    "updateComponents",
    "updateDataModel",
    "deleteSurface",
)

_ALLOWED_KEYS = frozenset({"version", *MESSAGE_KINDS})


def validation_error(message: str, *, path: str = "", surface_id: str = "") -> dict[str, str]:
    """A2UI 标准校验错误格式：模型可直接读懂并自纠。"""
    error: dict[str, str] = {"code": "VALIDATION_FAILED", "message": message}
    if path:
        error["path"] = path
    if surface_id:
        error["surfaceId"] = surface_id
    return error


def message_kind(message: Any) -> str | None:
    if not isinstance(message, dict):
        return None
    kinds = [kind for kind in MESSAGE_KINDS if kind in message]
    return kinds[0] if len(kinds) == 1 else None


def validate_envelope(message: Any, *, index: int) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    """校验单条消息的外层结构，返回 (归一化消息, 错误列表)。"""
    path = f"/messages/{index}"
    if not isinstance(message, dict):
        return None, [validation_error("每条消息必须是对象", path=path)]

    errors: list[dict[str, str]] = []
    unknown = sorted(set(message) - _ALLOWED_KEYS)
    if unknown:
        errors.append(validation_error(f"未知字段：{', '.join(unknown)}", path=path))

    kinds = [kind for kind in MESSAGE_KINDS if kind in message]
    if len(kinds) != 1:
        errors.append(
            validation_error(
                "每条消息必须且只能包含 createSurface / updateComponents / "
                "updateDataModel / deleteSurface 之一",
                path=path,
            )
        )
        return None, errors

    version = message.get("version")
    if version is not None and version != PROTOCOL_VERSION:
        errors.append(
            validation_error(f"version 只能是 {PROTOCOL_VERSION}", path=f"{path}/version")
        )

    kind = kinds[0]
    payload = message[kind]
    if not isinstance(payload, dict):
        errors.append(validation_error(f"{kind} 的内容必须是对象", path=f"{path}/{kind}"))
        return None, errors

    return {"kind": kind, "payload": payload, "path": f"{path}/{kind}"}, errors
