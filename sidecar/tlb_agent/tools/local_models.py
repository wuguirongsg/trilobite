"""本地 AI 模型管理：列出现有模型、按地址下载、删除用户添加的模型。

下载由 Rust Host 负责（同一目录、同一进度事件），这里只做请求转发与结果整理。
"""

from __future__ import annotations

import json

from langchain_core.tools import tool

from tlb_agent.core import host_client


def _size_label(size_bytes: int) -> str:
    if size_bytes <= 0:
        return "大小未知"
    value = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


@tool
def manage_local_models(
    action: str = "list",
    url: str = "",
    display_name: str = "",
    model_id: str = "",
) -> str:
    """管理本机本地 AI 模型：列出、按下载地址安装、删除用户添加的模型。

    下载在后台进行，工具会立即返回 model_id；稍后用 action="list" 查看 installed 是否变为 true。

    Args:
        action: list（列出模型）/ install（按地址下载）/ remove（删除用户模型）
        url: install 时必填。支持 HuggingFace 直链、blob 链接，或 owner/repo/文件名 简写
        display_name: install 时可选的显示名
        model_id: remove 时必填，来自 list 返回的 id
    """
    normalized = (action or "list").strip().lower()
    try:
        if normalized == "install":
            if not url.strip():
                return "安装失败：请提供 GGUF 下载地址（url）。"
            started = host_client.install_local_model(url.strip(), display_name.strip())
            return json.dumps(
                {
                    "ok": True,
                    "model_id": started.get("model_id"),
                    "status": started.get("status", "downloading"),
                    "note": "下载在后台进行，可用 action=list 查看进度与安装结果。",
                },
                ensure_ascii=False,
            )
        if normalized == "remove":
            if not model_id.strip():
                return "删除失败：请提供 model_id（来自 list）。"
            host_client.remove_local_model(model_id.strip())
            return json.dumps({"ok": True, "removed": model_id.strip()}, ensure_ascii=False)
        if normalized != "list":
            return "未知 action：只支持 list / install / remove。"

        payload = host_client.list_local_models()
        models = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(models, list):
            return f"读取本地模型列表失败：{payload}"
        summary = [
            {
                "id": item.get("id"),
                "display_name": item.get("display_name"),
                "installed": bool(item.get("installed")),
                "size": _size_label(int(item.get("size_bytes") or 0)),
                "user_defined": bool(item.get("user_defined")),
            }
            for item in models
            if isinstance(item, dict)
        ]
        return json.dumps({"ok": True, "models": summary}, ensure_ascii=False)
    except Exception as error:  # noqa: BLE001 - 统一把 Host 失败转成可读结果
        return f"本地模型操作失败：{error}"
