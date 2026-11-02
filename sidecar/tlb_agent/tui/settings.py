"""TUI 本地设置：``<数据根>/tui/settings.json``。

**只放界面偏好，不放任何凭据**：模型选择只记 ``provider/model`` 名，密钥始终由
sidecar 自己的环境变量 / Keychain 决定——TUI 既不读也不写密钥。

读取一律容错：文件缺失、JSON 损坏、字段类型不对都退回默认值。设置文件坏掉
不该让人打不开终端（这类"偏好文件把主功能拖死"的坑在桌面端很常见）。
写入用「临时文件 + ``os.replace``」，避免中途崩溃留下半截 JSON。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

SETTINGS_NAME = "settings.json"


@dataclass
class TuiSettings:
    """TUI 的持久偏好（不含任何密钥）。"""

    # textual 内置主题名；空字符串表示不覆盖，用 textual 默认主题。
    theme: str = ""
    # 正文之后是否折叠显示"思考过程"。关掉只影响显示，思考仍在事件流里。
    show_thoughts: bool = True
    # 仅用于显示与回填的 "provider/model"（真正的绑定存在会话文件的 llm_override 里）。
    model: str = ""


def settings_path(data_root: Path) -> Path:
    return Path(data_root) / "tui" / SETTINGS_NAME


def load_settings(data_root: Path) -> TuiSettings:
    """读设置；任何异常都退回默认值（调用方不需要 try）。"""
    path = settings_path(data_root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return TuiSettings()
    if not isinstance(payload, dict):
        return TuiSettings()
    show_thoughts = payload.get("show_thoughts")
    return TuiSettings(
        theme=str(payload.get("theme") or ""),
        show_thoughts=show_thoughts if isinstance(show_thoughts, bool) else True,
        model=str(payload.get("model") or ""),
    )


def save_settings(data_root: Path, settings: TuiSettings) -> Path:
    path = settings_path(data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path
