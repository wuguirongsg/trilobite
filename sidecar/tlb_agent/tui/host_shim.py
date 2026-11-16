"""终端模式的 Host shim：让「在哪个目录启动，那个目录就是工作区」真的成立。

## 为什么需要它

独立 sidecar（``launcher`` 自起的那个）原本没有 Host：``host_client`` 的每个调用都
会失败。于是 ``project_tools.resolve_scope_for_session`` 拿不到 conversation binding，
``research_agent._resolve_run_workspace`` 把工作区根回落成 unbound scratch（数据根里
的空草稿桶），后果是：

- 在**未登记**目录里问「读取 ./x.py」，被判定成未绑定对话 → 触发项目选择门控 →
  ``list_project_discoveries`` 失败 → 回一句「暂时无法获取项目列表」，这一轮结束；
- ``write_file`` / ``edit_file`` 走 ``host_client.write_workspace_file(_scoped)``，
  没有 Host 就写不了。

``tools/project_tools.host_available()`` 只看 ``TLB_HOST_PORT`` / ``TLB_HOST_TOKEN``
是否配置：一旦配上，原来那条 ``standalone_scope`` 回落会自动失活。所以本模块不是
「再补一条回落路径」，而是**如实充当 Host 的最小可用面**，让那些 host_client 调用
真的成功。

## 它做什么（严格只读默认 + 单根写入）

- ``GET /projects/discovery``（兼容 ``/projects/discoveries``）：项目发现，返回已登记
  项目的摘要（id/标题/类型/状态/阶段），**不含路径与正文**。
- ``GET /conversations/{id}/project-scope``：返回本实例的 binding。**binding 如实反映
  启动目录**——已登记目录→该项目的真实 id 与根；未登记目录→一个稳定的合成终端工作区
  id（``terminal-<hash>``），标题写明「未登记」，绝不冒充任何真实项目。
- ``GET /projects/{id}/snapshot``：只返回本实例项目的快照（``workspaceProfile.rootPath``
  就是工作区根），需求/任务/材料/白板一律空列表——终端工作区没有这些登记数据。
- ``GET /conversations/{id}/llm``：恒 ``null``（没有对话级模型绑定；模型来自环境变量）。
- ``GET /conversations/{id}/approval-mode``：**恒 ``user``**，不从请求体读、不提供写入口。
- ``POST /workspace/write`` / ``POST /workspace/write-scoped``：写入**工作区根之内**
  的文本文件，父目录自动创建；越界（``..``、绝对路径、符号链接逃逸）一律拒绝并给出
  人话提示。
- 其余端点（截屏/摄像头/浏览器/app 控制/数据库/伙伴任务作用域/开发日志…）一律
  ``503 host_unavailable``：终端没有这些能力，保持失败是**正确的降级表现**，
  ``tui.render.host_only_hint`` 会据此给用户一行「请回 GUI」。

## 边界

- 只监听 ``127.0.0.1``，端口由系统分配；token 每次随机，**只经环境变量**传给 sidecar
  子进程，不落盘、不打印、不进日志。
- 不伪造 companion 任务 scope（``/companion/task-scopes`` 直接 503），审批档位不上调。
- 项目发现与 binding 都来自 ``<数据根>/trilobite.db`` 的只读查询：登记仍然只能在 GUI 做。
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .workspace import DB_NAME, PROJECTS_TABLE, WorkspaceBinding, workspace_binding

__all__ = [
    "APPROVAL_MODE",
    "DISCOVERY_PATHS",
    "HOST_UNAVAILABLE_MARKER",
    "HostShim",
    "ShimUnavailable",
    "ShimProject",
    "TERMINAL_PROJECT_PREFIX",
    "terminal_project_id",
]

#: 终端实例的审批档位：人工逐次确认。**不提供任何写入口**，也不从请求体读。
APPROVAL_MODE = "user"

#: 项目发现的路径（Host 侧叫 ``discovery``；本模块兼容复数写法）。
DISCOVERY_PATHS = ("/projects/discovery", "/projects/discoveries")

#: 未登记目录合成的终端工作区 id 前缀（一眼能看出它不是真实登记项目）。
TERMINAL_PROJECT_PREFIX = "terminal-"

#: 未实现端点的错误标记：``tui.render.HOST_FAILURE_MARKERS`` 认得出它，
#: 于是 TUI 会给出一行「终端独立模式不支持 X，请回 GUI」而不是干巴巴的连接错误。
HOST_UNAVAILABLE_MARKER = "host_unavailable"

#: binding 里的 vault 标签（终端实例不隶属于任何 Host vault）。
TERMINAL_VAULT_ID = "terminal"

#: 读登记库的超时：库被 GUI 持有写锁时不能把终端卡住。
DB_TIMEOUT_SECONDS = 1.0

#: 请求体上限：写文件的内容走 JSON，给足够余量但不无限收。
MAX_BODY_BYTES = 32 * 1024 * 1024

_CONVERSATION_RE = re.compile(
    r"^/conversations/(?P<sid>[^/]+)/(?P<what>project-scope|llm|approval-mode)$"
)
_SNAPSHOT_RE = re.compile(r"^/projects/(?P<pid>[^/]+)/snapshot$")


class ShimUnavailable(RuntimeError):
    """shim 起不来（端口占用 / 工作区不可用）；启动器据此打印显式回落说明。"""


class _PlainText:
    """错误响应体：给人看的纯文本（Host 侧的错误体也是文本，这里保持同样的读法）。"""

    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        self.text = text


@dataclass(frozen=True)
class ShimProject:
    """本实例服务的工作区项目：真实登记项目，或未登记目录合成的终端工作区。"""

    project_id: str
    title: str
    root: Path
    kind: str = "blank"
    status: str = "active"
    stage: str = "development"
    #: ``True`` = 由未登记目录合成，不是登记库里的项目。
    terminal: bool = False

    def snapshot(self) -> dict[str, Any]:
        return {
            "project": {
                "id": self.project_id,
                "title": self.title,
                "path": str(self.root),
                "kind": self.kind,
                "status": self.status,
                "stage": self.stage,
            },
            "workspaceProfile": {
                "rootPath": str(self.root),
                "workspaceType": "general",
            },
            # 终端工作区没有项目空间数据：空列表是事实，不是占位。
            "requirements": [],
            "tasks": [],
            "materials": [],
            "whiteboards": [],
            "scopeRevision": 1,
            "terminalWorkspace": self.terminal,
        }

    def discovery_item(self) -> dict[str, Any]:
        """项目发现条目：刻意**不含路径**（Host 的 discovery 也不暴露路径）。"""
        return {
            "id": self.project_id,
            "title": self.title,
            "kind": self.kind,
            "status": self.status,
            "stage": self.stage,
            "terminal": True,
        }


def terminal_project_id(root: Path | str) -> str:
    """未登记目录 → 稳定可复现的终端工作区 id（同一路径永远同一 id）。"""
    digest = hashlib.sha1(str(Path(root)).encode("utf-8")).hexdigest()[:12]
    return f"{TERMINAL_PROJECT_PREFIX}{digest}"


def resolve_shim_project(workspace: Path | str, data_root: Path | str) -> ShimProject:
    """启动目录 → :class:`ShimProject`。

    命中登记库就如实返回**登记项目**（id 与根都来自库）；命不中就合成终端工作区，
    ``terminal=True`` 且标题写明未登记——不冒充任何真实项目。
    """
    binding: WorkspaceBinding = workspace_binding(workspace, Path(data_root))
    if binding.project is not None:
        root = Path(binding.project.path)
        try:
            root = root.expanduser().resolve()
        except OSError:  # 登记路径不可解析：仍按登记文本服务，不伪造别的根
            root = Path(binding.project.path)
        return ShimProject(
            project_id=binding.project.project_id,
            title=binding.project.title or root.name or binding.project.project_id,
            root=root,
        )
    root = Path(workspace)
    try:
        root = root.expanduser().resolve()
    except OSError:
        root = root.expanduser().absolute()
    return ShimProject(
        project_id=terminal_project_id(root),
        title=f"终端工作区：{root.name or root}（未登记目录）",
        root=root,
        terminal=True,
    )


def _discovery_rows(
    data_root: Path, *, query: str, limit: int, offset: int
) -> tuple[list[dict[str, Any]], int]:
    """只读查登记库，返回 ``(当页条目, 总数)``；库/表/列缺失一律空结果。"""
    path = Path(data_root) / DB_NAME
    if not path.is_file():
        return [], 0
    try:
        connection = sqlite3.connect(
            f"file:{path}?mode=ro", uri=True, timeout=DB_TIMEOUT_SECONDS
        )
    except sqlite3.Error:
        return [], 0
    rows: list[tuple[Any, ...]] = []
    try:
        try:
            rows = connection.execute(
                f"SELECT id, title, kind, status, stage FROM {PROJECTS_TABLE}"
            ).fetchall()
        except sqlite3.Error:
            # 老库可能没有 kind/status/stage：只取判定必需的两列。
            rows = connection.execute(
                f"SELECT id, title FROM {PROJECTS_TABLE}"
            ).fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        try:
            connection.close()
        except sqlite3.Error:
            pass

    needle = (query or "").strip().lower()
    items: list[dict[str, Any]] = []
    for row in rows:
        values = [str(cell or "").strip() for cell in row]
        values += [""] * (5 - len(values))
        project_id, title, kind, status, stage = values[:5]
        if not project_id:
            continue
        haystack = " ".join(values).lower()
        if needle and needle not in haystack:
            continue
        items.append(
            {
                "id": project_id,
                "title": title or project_id,
                "kind": kind,
                "status": status,
                "stage": stage,
            }
        )
    items.sort(key=lambda item: (item["title"], item["id"]))
    total = len(items)
    page = items[offset : offset + max(0, limit)]
    return page, total


def _resolve_within(root: Path, raw_path: str) -> Path | None:
    """把 ``raw_path`` 解析到 ``root`` 之内；越界返回 ``None``。

    相对路径相对 ``root``；绝对路径必须本身就在 ``root`` 内。符号链接按解析后的
    真实路径判断，所以「根内一个指向根外的链接」同样被拒。
    """
    text = (raw_path or "").strip()
    if not text:
        return None
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        resolved = candidate.resolve()
        base = Path(root).resolve()
    except OSError:
        return None
    if resolved == base or base in resolved.parents:
        return resolved
    return None


def _escape_message(raw_path: str, root: Path) -> str:
    return (
        f"path_outside_workspace: 拒绝写入 {raw_path!r} —— 目标不在工作区根 {root} 之内。"
        "终端模式只在工作区根内落盘；请改用工作区内的相对路径"
        "（例如 notes/plan.md），不要把 ../ 或工作区外的绝对路径交给 write_file。"
    )


@dataclass
class _ShimState:
    """请求处理需要的全部状态（挂在 HTTP server 上，避免全局变量）。"""

    project: ShimProject
    data_root: Path
    token: str

    # ── 路由 ────────────────────────────────────────────────────────────────

    def route(
        self, method: str, raw_path: str, query: str, payload: Any
    ) -> tuple[int, Any]:
        if method == "GET":
            return self._route_get(raw_path, query)
        return self._route_post(raw_path, payload)

    def _route_get(self, path: str, query: str) -> tuple[int, Any]:
        if path in DISCOVERY_PATHS:
            params = parse_qs(query or "")
            try:
                limit = int((params.get("limit") or ["12"])[0])
            except ValueError:
                limit = 12
            try:
                offset = int((params.get("offset") or ["0"])[0])
            except ValueError:
                offset = 0
            limit = max(1, min(limit, 50))
            offset = max(0, offset)
            items, total = _discovery_rows(
                self.data_root,
                query=(params.get("query") or [""])[0],
                limit=limit,
                offset=offset,
            )
            return 200, {"projects": items, "total": total, "source": "terminal-shim"}

        matched = _CONVERSATION_RE.match(path)
        if matched:
            session_id = matched.group("sid")
            what = matched.group("what")
            if what == "project-scope":
                return 200, self.project_scope(session_id)
            if what == "llm":
                # 没有对话级模型绑定：模型来自 TLB_LLM_* 环境变量。
                return 200, None
            return 200, APPROVAL_MODE

        matched = _SNAPSHOT_RE.match(path)
        if matched and matched.group("pid") == self.project.project_id:
            return 200, self.project.snapshot()

        return self._unsupported(f"GET {path}")

    def _route_post(self, path: str, payload: Any) -> tuple[int, Any]:
        body = payload if isinstance(payload, dict) else {}
        if path == "/workspace/write":
            return self.write_file(
                str(body.get("path") or ""),
                body.get("content"),
                project_id=str(body.get("project_id") or ""),
            )
        if path == "/workspace/write-scoped":
            # 终端实例只有一个可写根：工作区根。trusted_roots 里即便列了别的目录，
            # 也不足以放行——多根写入是 Host 的能力，这里不假装有。
            return self.write_file(
                str(body.get("path") or ""),
                body.get("content"),
                project_id="",
            )
        return self._unsupported(f"POST {path}")

    def _unsupported(self, label: str) -> tuple[int, _PlainText]:
        return 503, _PlainText(
            f"{HOST_UNAVAILABLE_MARKER}: 终端独立模式未提供该 Host 能力（{label}）。"
            "截屏/摄像头/浏览器/app 控制/数据库/项目空间/伙伴任务作用域等需要 GUI 的 Host，"
            "请回 GUI 使用。"
        )

    # ── 具体端点 ────────────────────────────────────────────────────────────

    def project_scope(self, session_id: str) -> dict[str, Any]:
        """本实例的对话作用域：binding 如实指向启动目录（或该目录所属登记项目）。"""
        return {
            "conversationId": session_id,
            "projectId": self.project.project_id,
            "vaultId": TERMINAL_VAULT_ID,
            "binding": {
                "projectId": self.project.project_id,
                "vaultId": TERMINAL_VAULT_ID,
                "boundAt": 0,
                "bindingVersion": 1,
            },
            "focus": {
                "chapterIds": [],
                "materialIds": [],
                "contextIds": [],
                "taskIds": [],
                "scopeRevision": 1,
            },
            "terminalWorkspace": self.project.terminal,
        }

    def write_file(
        self, raw_path: str, content: Any, *, project_id: str = ""
    ) -> tuple[int, Any]:
        if not isinstance(content, str):
            return 400, _PlainText(
                "invalid_content: /workspace/write 需要 text 类型 content（终端只写 UTF-8 文本）。"
            )
        if project_id and project_id != self.project.project_id:
            return 400, _PlainText(
                f"project_mismatch: 本终端实例只服务工作区项目 {self.project.project_id}，"
                f"拒绝按 {project_id} 落盘（不伪造别的项目作用域）。"
            )
        target = _resolve_within(self.project.root, raw_path)
        if target is None:
            return 400, _PlainText(_escape_message(raw_path, self.project.root))
        if target.is_dir():
            return 400, _PlainText(
                f"invalid_path: {raw_path!r} 是目录；请给出文件路径（终端不写目录）。"
            )
        data = content.encode("utf-8")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            existed = target.is_file()
            target.write_bytes(data)
        except OSError as exc:
            return 500, _PlainText(f"write_failed: 无法写入 {target}：{exc}")
        try:
            relative = target.relative_to(Path(self.project.root).resolve()).as_posix()
        except ValueError:  # 理论不可达：上面已按根判定
            relative = target.name
        return 200, {
            "path": str(target),
            "relative_path": relative,
            "created": not existed,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }


class _ShimServer(ThreadingHTTPServer):
    """只监听回环的小服务；线程随进程走，不需要额外进程或 pid 文件。"""

    daemon_threads = True
    allow_reuse_address = False

    state: _ShimState


class _Handler(BaseHTTPRequestHandler):
    server_version = "TrilobiteTerminalShim"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    #: 不写访问日志：路径里含会话 id，header 里含 token。
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    @property
    def _state(self) -> _ShimState:
        return self.server.state  # type: ignore[attr-defined]

    def do_GET(self) -> None:  # noqa: N802 - http.server 约定
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802 - http.server 约定
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        if not self._authorized():
            self._respond(
                401,
                _PlainText("unauthorized: 缺少或错误的 Bearer token（终端 Host shim）。"),
            )
            return
        parsed = urlparse(self.path)
        try:
            payload = self._read_body() if method == "POST" else None
        except ValueError as exc:
            self._respond(400, _PlainText(str(exc)))
            return
        try:
            status, data = self._state.route(method, parsed.path, parsed.query, payload)
        except Exception as exc:  # noqa: BLE001 - 单个请求失败不该打掉 shim
            self._respond(500, _PlainText(f"shim_internal_error: {exc}"))
            return
        self._respond(status, data)

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization") or ""
        expected = f"Bearer {self._state.token}"
        return secrets.compare_digest(header.strip(), expected)

    def _read_body(self) -> Any:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("invalid_content_length: Content-Length 不是数字")
        if length <= 0:
            return None
        if length > MAX_BODY_BYTES:
            raise ValueError("payload_too_large: 请求体超过终端 shim 上限")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("invalid_json: 请求体不是合法 JSON")

    def _respond(self, status: int, payload: Any) -> None:
        if isinstance(payload, _PlainText):
            body = payload.text.encode("utf-8")
            content_type = "text/plain; charset=utf-8"
        else:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            content_type = "application/json; charset=utf-8"
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return


class HostShim:
    """运行中的终端 Host shim（回环端口 + 随机 token + 固定工作区根）。"""

    def __init__(self, server: _ShimServer, thread: threading.Thread) -> None:
        self._server = server
        self._thread = thread

    # ── 属性 ────────────────────────────────────────────────────────────────

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    @property
    def token(self) -> str:
        return self._server.state.token

    @property
    def project(self) -> ShimProject:
        return self._server.state.project

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def describe(self) -> str:
        """一行摘要：**不含 token**，可以安全打印。"""
        workspace = self.project
        kind = "未登记目录合成终端工作区" if workspace.terminal else "已登记项目"
        return (
            f"{self.base_url}（{kind}：{workspace.project_id}；项目发现/工作区绑定/文件写入，"
            f"审批档位固定 {APPROVAL_MODE}）"
        )

    # ── 生命周期 ────────────────────────────────────────────────────────────

    @classmethod
    def start(
        cls, *, workspace: Path | str, data_root: Path | str
    ) -> "HostShim":
        """起一个只服务 ``workspace`` 的 shim；失败抛 :class:`ShimUnavailable`。"""
        root = Path(workspace)
        try:
            root = root.expanduser().resolve()
        except OSError as exc:
            raise ShimUnavailable(f"工作区路径不可解析：{root}（{exc}）")
        if not root.is_dir():
            raise ShimUnavailable(f"工作区不是可读目录：{root}")
        state = _ShimState(
            project=resolve_shim_project(root, data_root),
            data_root=Path(data_root),
            token=secrets.token_urlsafe(32),
        )
        try:
            server = _ShimServer(("127.0.0.1", 0), _Handler)
        except OSError as exc:
            raise ShimUnavailable(f"无法在 127.0.0.1 上监听（端口不可用）：{exc}")
        server.state = state
        thread = threading.Thread(
            target=server.serve_forever,
            name="tlb-tui-host-shim",
            daemon=True,
        )
        thread.start()
        return cls(server, thread)

    def stop(self, *, timeout: float = 5.0) -> None:
        try:
            self._server.shutdown()
        except Exception:  # noqa: BLE001 - 关不掉也不能把退出流程拖死
            pass
        try:
            self._server.server_close()
        except Exception:  # noqa: BLE001
            pass
        self._thread.join(timeout=timeout)
