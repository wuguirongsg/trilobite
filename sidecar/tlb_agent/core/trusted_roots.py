"""可信工作根（Trusted Roots）集合：授权放宽与跨根文件访问的唯一信任来源。

设计约束（见 REQ-24 ~ REQ-27 与开发日志决策）：
- 配置持久化于数据根下 ``trusted-roots.json``；
- 每条含 path / scope(ro|rw) / source(user|suggested)；
- ``source=suggested`` 的条目在用户确认（转 user）前不生效（不参与判定）；
- 默认拒绝：不在任何生效可信根内的路径一律不因此放行；
- 硬性拒绝 ``~`` / ``/`` / ``/Users`` / 盘符根等宽目录；
- 禁止自动从 cwd 向上爬取父目录加入可信根。

注意：本模块只做「属于哪个根、是否可写」的判定，不做沙箱。白名单与根判定
均为启发式，产品文案不得声称已隔离。
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, asdict
from pathlib import Path

from tlb_agent.core.paths import data_root
from tlb_agent.core.path_boundary import path_within

CONFIG_FILENAME = "trusted-roots.json"

VALID_SCOPES = {"ro", "rw"}

# 宽目录黑名单：这些路径作为可信根等于关闭边界，永不接受。
_WIDE_ROOTS = {
    "/",
    "/Users",
    "/home",
    "/tmp",
    "/var",
    "/private",
    "/System",
    "/Library",
    os.path.expanduser("~"),
}


@dataclass
class TrustedRoot:
    path: str
    scope: str = "rw"
    source: str = "user"

    def active(self) -> bool:
        """suggested 条目在用户确认前不生效。"""
        return self.source != "suggested"


def config_path() -> Path:
    return data_root() / CONFIG_FILENAME


def _normalize(path: str) -> str:
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        raise ValueError("可信根必须使用绝对路径")
    return str(candidate.resolve())


def is_wide_root(path: str) -> bool:
    """判断是否为禁止作为可信根的宽目录。"""
    try:
        expanded = os.path.expanduser(path)
        normalized = str(Path(expanded).resolve())
    except Exception:
        return True
    candidates = {path.rstrip("/\\") or "/", expanded.rstrip("/\\") or "/", normalized}
    for candidate in candidates:
        if os.path.normcase(candidate) in {os.path.normcase(p) for p in _WIDE_ROOTS}:
            return True
    # 盘符根（Windows）与单层盘符目录
    if len(normalized) <= 3 and normalized.endswith(("/", "\\")):
        return True
    if Path(normalized) == Path(Path(normalized).anchor):
        return True  # includes UNC share roots
    return False


def validate_root(path: str, scope: str) -> str:
    """校验一条可信根，返回错误信息；通过则返回空串。"""
    if not path or not path.strip():
        return "路径不能为空"
    if scope not in VALID_SCOPES:
        return f"scope 必须是 {VALID_SCOPES} 之一"
    if is_wide_root(path):
        return "禁止将 ~、/、/Users、盘符根等宽目录设为可信根"
    if not Path(path).expanduser().is_absolute():
        return "可信根必须使用绝对路径，不依赖当前工作目录"
    return ""


def load_roots(*, include_inactive: bool = False) -> list[TrustedRoot]:
    """读取配置。文件不存在或损坏时返回空列表（默认拒绝）。"""
    file = config_path()
    if not file.exists():
        return []
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except Exception:
        return []
    items = raw.get("roots") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    roots: list[TrustedRoot] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path", "")).strip()
        scope = str(item.get("scope", "rw")).strip() or "rw"
        source = str(item.get("source", "user")).strip() or "user"
        if not path or scope not in VALID_SCOPES:
            continue
        if validate_root(path, scope):
            continue
        root = TrustedRoot(path=_normalize(path), scope=scope, source=source)
        if include_inactive or root.active():
            roots.append(root)
    return roots


def active_roots() -> list[TrustedRoot]:
    """生效的可信根（排除未确认的 suggested）。"""
    return load_roots(include_inactive=False)


def save_roots(roots: list[TrustedRoot]) -> dict:
    """整体写回配置（原子替换）。越界条目会被过滤。"""
    cleaned: list[TrustedRoot] = []
    for root in roots:
        if validate_root(root.path, root.scope):
            continue
        cleaned.append(
            TrustedRoot(path=_normalize(root.path), scope=root.scope, source=root.source)
        )
    file = config_path()
    file.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "roots": [asdict(r) for r in cleaned]}
    fd, tmp = tempfile.mkstemp(dir=str(file.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, file)
    except Exception:
        with suppress_oserror():
            os.unlink(tmp)
        raise
    return payload


def add_root(path: str, scope: str = "rw", source: str = "user") -> TrustedRoot:
    error = validate_root(path, scope)
    if error:
        raise ValueError(error)
    normalized = _normalize(path)
    roots = load_roots(include_inactive=True)
    for existing in roots:
        if Path(_normalize(existing.path)) == Path(normalized):
            existing.scope = scope
            existing.source = source
            save_roots(roots)
            return existing
    root = TrustedRoot(path=normalized, scope=scope, source=source)
    roots.append(root)
    save_roots(roots)
    return root


def remove_root(path: str) -> bool:
    normalized = _normalize(path)
    roots = load_roots(include_inactive=True)
    kept = [r for r in roots if Path(_normalize(r.path)) != Path(normalized)]
    if len(kept) == len(roots):
        return False
    save_roots(kept)
    return True


def find_root(path: str) -> TrustedRoot | None:
    """返回包含 path 的生效可信根（取最长匹配，避免宽根抢占窄根）。"""
    try:
        target = Path(path).expanduser()
        if not target.is_absolute():
            return None
        target = target.resolve()
    except Exception:
        return None
    best: TrustedRoot | None = None
    best_len = -1
    for root in active_roots():
        try:
            root_path = Path(root.path).resolve()
        except Exception:
            continue
        if path_within(target, root_path):
            if len(str(root_path)) > best_len:
                best = root
                best_len = len(str(root_path))
    return best


def path_in_roots(path: str) -> bool:
    return find_root(path) is not None


def path_writable(path: str) -> bool:
    root = find_root(path)
    return root is not None and root.scope == "rw"


class suppress_oserror:
    """轻量 os.unlink 容错上下文（避免引入 contextlib 噪音）。"""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return exc_type is not None
