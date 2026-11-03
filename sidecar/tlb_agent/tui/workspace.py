"""TUI 工作区：**启动目录即项目**。

历史问题：终端里发一句话，模型回「请先在这段对话中绑定项目」，而终端里没有绑定入口
——用户被留在死路上。根因是「工作区」在 GUI 里由 Host 的对话绑定决定，终端没有
任何等价的声明渠道。

这里补上终端的声明方式：**你在哪个目录下启动，那个目录就是这个终端实例的工作区**。

三件事：

1. :func:`workspace_binding` —— 把启动目录对上 ``<数据根>/trilobite.db`` 的 ``projects``
   表（Host 写入的项目登记表）。命中就带上 ``project_id``，命不中就明确说「未登记」。
   读库是**只读**（``mode=ro``），TUI 不改项目登记表：登记仍只能在 GUI 里做。
2. :func:`activate_payload` —— 命中登记项目时，启动器用它调 sidecar 的
   ``POST /workspace/activate``（字段 ``vault_path`` / ``project_id``）把进程级工作区
   指过去，这样技能加载、索引等按 ``TLB_VAULT_PATH`` 取根的能力也落在同一个目录。
3. :meth:`WorkspaceBinding.hint` —— 未登记时**一行可操作提示**，而不是一句
   「请先绑定项目」。提示里带目录、带怎么登记、带「现在也能干什么」。

未登记不等于不可用：文本文件工具（读/写/搜索）仍以这个目录为根，只是项目类能力
（需求池、任务看板、开发日志）需要 GUI 里登记过项目才有作用域。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

#: Host 的项目登记库（与 ``trilobite.db`` 同根）。TUI 只读它。
DB_NAME = "trilobite.db"
PROJECTS_TABLE = "projects"

#: 读库超时：库被 Host 持有写锁时**不能**把终端卡住，超时就当未登记。
DB_TIMEOUT_SECONDS = 1.0

__all__ = [
    "ProjectRef",
    "WorkspaceBinding",
    "activate_payload",
    "match_project",
    "registered_projects",
    "resolve_root",
    "workspace_binding",
]


@dataclass(frozen=True)
class ProjectRef:
    """``projects`` 表里的一行（只取判定工作区需要的三列）。"""

    project_id: str
    title: str
    path: str

    def describe(self) -> str:
        title = self.title or self.project_id
        return f"{title}（{self.project_id}）"


@dataclass(frozen=True)
class WorkspaceBinding:
    """启动目录 → 工作区根 + 是否命中已登记项目。"""

    root: Path
    project: ProjectRef | None = None
    #: 数据根（提示文案里要说清「我们查的是哪个库」）。
    data_root: Path | None = None

    @property
    def registered(self) -> bool:
        return self.project is not None

    @property
    def project_id(self) -> str:
        return self.project.project_id if self.project else ""

    def describe(self) -> str:
        """一行摘要（``/status`` 与启动横幅都用它）。"""
        if self.project is not None:
            return f"{self.root}（已登记项目：{self.project.describe()}）"
        return f"{self.root}（当前目录未在 Trilobite 登记）"

    def hint(self) -> str:
        """未登记时的一行可操作提示；已登记时返回空串。"""
        if self.registered:
            return ""
        db = (self.data_root or Path(".")) / DB_NAME
        return (
            f"当前目录 {self.root} 未在 Trilobite 登记（已查 {db} 的 {PROJECTS_TABLE} 表）。"
            "终端仍以它为工作区根，读写文件照常可用；"
            "要用需求池 / 任务看板 / 开发日志这类项目能力，"
            "请在 GUI 里把这个目录建成项目后再启动本终端，"
            "或直接说清要用的已登记项目名。"
        )


def resolve_root(raw: str | Path | None) -> Path:
    """把 ``--workspace`` / cwd 归一化成绝对路径（符号链接一并解析）。"""
    target = Path(raw) if raw is not None else Path.cwd()
    try:
        return target.expanduser().resolve()
    except OSError:  # 路径不存在等：仍给出绝对形态，别让终端起不来
        return Path(target).expanduser().absolute()


def registered_projects(data_root: Path) -> list[ProjectRef]:
    """只读列出项目登记表；库/表不存在、被锁、列缺失一律返回空列表。

    只读是刻意的：项目登记的唯一入口是 GUI（Host 写 ``trilobite.db``）。终端要是
    能顺手写这张表，就是绕过了 Host 的项目校验。
    """
    path = Path(data_root) / DB_NAME
    if not path.is_file():
        return []
    uri = f"file:{path}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=DB_TIMEOUT_SECONDS)
    except sqlite3.Error:
        return []
    try:
        rows = connection.execute(
            f"SELECT id, title, path FROM {PROJECTS_TABLE}"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        try:
            connection.close()
        except sqlite3.Error:
            pass
    projects: list[ProjectRef] = []
    for project_id, title, root in rows:
        text = str(root or "").strip()
        if not str(project_id or "").strip() or not text:
            continue  # 逻辑项目（没有本地目录）不能当工作区根
        projects.append(
            ProjectRef(
                project_id=str(project_id).strip(),
                title=str(title or "").strip(),
                path=text,
            )
        )
    return projects


def _normalised(path: str | Path) -> Path:
    return resolve_root(path)


def match_project(root: Path, projects: list[ProjectRef]) -> ProjectRef | None:
    """在已登记项目里找 ``root`` 所属的项目。

    先比「完全等于项目目录」，再比「root 在项目目录之下」（取**最长**前缀，即最近的
    那个项目，避免 monorepo 里的子项目被外层仓抢走）。路径一律解析符号链接后比较。
    """
    target = _normalised(root)
    exact: ProjectRef | None = None
    best: tuple[int, ProjectRef] | None = None
    for project in projects:
        base = _normalised(project.path)
        if base == target:
            exact = project  # 同名多个时保留登记顺序里的第一个
            break
        try:
            target.relative_to(base)
        except ValueError:
            continue
        depth = len(base.parts)
        if best is None or depth > best[0]:
            best = (depth, project)
    if exact is not None:
        return exact
    return best[1] if best else None


def workspace_binding(root: str | Path | None, data_root: Path) -> WorkspaceBinding:
    """启动目录 → :class:`WorkspaceBinding`（无副作用、绝不抛错）。"""
    resolved = resolve_root(root)
    try:
        projects = registered_projects(data_root)
    except OSError:  # 数据根不可读：当作未登记，仍给工作区
        projects = []
    return WorkspaceBinding(
        root=resolved,
        project=match_project(resolved, projects),
        data_root=Path(data_root),
    )


def activate_payload(binding: WorkspaceBinding) -> dict[str, str] | None:
    """``POST /workspace/activate`` 的请求体；未登记项目时返回 ``None``。

    端点的两个字段都是必填（``vault_path`` / ``project_id``），所以未登记项目时
    不伪造 project_id——那会让服务端把「随便一个目录」当成某个真实项目的作用域。
    """
    if binding.project is None:
        return None
    return {"vault_path": str(binding.root), "project_id": binding.project.project_id}
