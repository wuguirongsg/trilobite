"""TUI 本地会话存储。

**为什么 TUI 自己存一份**：``<数据根>/conversations/`` 的索引与消息文件由 Host 维护
（``_index.json`` + ``<conversation_id>.json``）。TUI 直接写它会与 Host 双写、竞争同一份
索引，且 Host 文件格式属其私有契约；只读复用它又不足以让 TUI 在 GUI 未启过对话时恢复。
所以 TUI 只落「自己发起过的对话」到 ``<数据根>/tui/sessions/<id>.json``：

- 每轮请求都把完整 ``messages`` 回传给 ``POST /chat/runs``，因此本文件即恢复所需的最小事实；
- 不与 Host 会话索引交叉写入，二者互不影响；
- GUI↔TUI 共享历史是后续待议项（见设计文档）。

写入用「临时文件 + ``os.replace``」，避免中途崩溃留下半截 JSON。
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .instance import default_data_root

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


class SessionError(RuntimeError):
    """会话文件不可用（id 非法、内容损坏等）。"""


def session_root(data_root: Path) -> Path:
    """``<数据根>/tui/sessions``——:class:`SessionStore` 的 root 是「sessions 目录本身」。

    单独抽成函数，避免调用方把数据根直接传给 ``SessionStore``（那会把会话写到
    ``<根>/<id>.json``，与 ``<根>/tui/sessions/<id>.json`` 两处分裂）。
    """
    return Path(data_root) / "tui" / "sessions"


@dataclass
class SessionMeta:
    id: str
    title: str
    created_at: float
    updated_at: float
    message_count: int


@dataclass
class Session:
    id: str
    title: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    # 只保留 role/content：这正是重放给 /chat/runs 需要的字段。
    messages: list[dict] = field(default_factory=list)
    # 最近一轮 run 的结局（completed / cancelled / failed / interrupted）。
    # 取消或断线后重开 TUI，用户要能看出上次是「取消了」还是「跑完了」，而不只是没回答。
    run_status: str = ""
    # 会话级模型绑定（/model 选的 {"provider","model","baseUrl"}）。
    # 存在会话文件里：重开/换会话都记得这个会话用的是哪个模型；None 表示用服务端全局配置。
    llm_override: dict | None = None

    def append_user(self, content: str) -> None:
        self.messages.append({"role": "user", "content": content})
        self.touch()

    def append_assistant(self, content: str) -> None:
        self.messages.append({"role": "assistant", "content": content})
        self.touch()

    def touch(self) -> None:
        self.updated_at = time.time()

    def chat_messages(self) -> list[dict]:
        return [
            {"role": item.get("role", "user"), "content": item.get("content", "")}
            for item in self.messages
            if isinstance(item, dict) and item.get("content")
        ]

    def last_user_text(self) -> str:
        for item in reversed(self.messages):
            if item.get("role") == "user":
                return str(item.get("content") or "")
        return ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "run_status": self.run_status,
            "llm_override": self.llm_override,
            "messages": self.messages,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "Session":
        session_id = str(payload.get("id") or "").strip()
        if not SESSION_ID_RE.match(session_id):
            raise SessionError(f"非法会话 id：{session_id!r}")
        messages = payload.get("messages")
        override = payload.get("llm_override")
        return cls(
            id=session_id,
            title=str(payload.get("title") or ""),
            created_at=float(payload.get("created_at") or time.time()),
            updated_at=float(payload.get("updated_at") or time.time()),
            messages=[item for item in (messages or []) if isinstance(item, dict)],
            run_status=str(payload.get("run_status") or ""),
            # 只有 dict 才算绑定：手改坏的会话文件不该让整轮请求带上垃圾 override。
            llm_override=override if isinstance(override, dict) and override else None,
        )


class SessionStore:
    """``<数据根>/tui/sessions/`` 下的会话读写。"""

    def __init__(self, root: Path | None = None) -> None:
        self._root = Path(root) if root is not None else session_root(default_data_root())

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, session_id: str) -> Path:
        if not SESSION_ID_RE.match(str(session_id or "")):
            raise SessionError(f"非法会话 id：{session_id!r}")
        return self._root / f"{session_id}.json"

    def create(self, title: str = "") -> Session:
        session = Session(id=uuid.uuid4().hex[:16], title=title)
        self.save(session)
        return session

    def save(self, session: Session) -> Path:
        path = self.path_for(session.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        payload = json.dumps(session.to_dict(), ensure_ascii=False, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, path)
        return path

    def load(self, session_id: str) -> Session:
        path = self.path_for(session_id)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise SessionError(f"会话不存在：{session_id}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise SessionError(f"会话文件损坏：{path}（{exc}）") from exc
        if not isinstance(payload, dict):
            raise SessionError(f"会话文件格式不对：{path}")
        return Session.from_dict(payload)

    def list(self) -> list[SessionMeta]:
        if not self._root.exists():
            return []
        metas: list[SessionMeta] = []
        for path in self._root.glob("*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict):
                continue
            messages = payload.get("messages") or []
            metas.append(
                SessionMeta(
                    id=str(payload.get("id") or path.stem),
                    title=str(payload.get("title") or ""),
                    created_at=float(payload.get("created_at") or 0.0),
                    updated_at=float(payload.get("updated_at") or 0.0),
                    message_count=len(messages) if isinstance(messages, list) else 0,
                )
            )
        metas.sort(key=lambda meta: meta.updated_at, reverse=True)
        return metas

    def latest(self) -> Session | None:
        metas = self.list()
        if not metas:
            return None
        try:
            return self.load(metas[0].id)
        except SessionError:
            return None
