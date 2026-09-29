"""Filesystem membership: absolute paths, resolved links, native path components."""

from __future__ import annotations

from pathlib import Path, PurePath


def components_within(path: PurePath, root: PurePath) -> bool:
    """Native path semantics include Windows case, drive and UNC share identity."""
    return path.is_absolute() and root.is_absolute() and path.is_relative_to(root)


def path_within(path: str | Path, root: str | Path) -> bool:
    """Do not resolve relative input against the process cwd or trust link spelling."""
    target, base = Path(path), Path(root)
    if not target.is_absolute() or not base.is_absolute():
        return False
    try:
        return components_within(target.resolve(), base.resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def resolve_in_root(path: str, root: Path, *, allow_absolute: bool = False) -> Path:
    if not root.is_absolute():
        raise ValueError("workspace root must be absolute")
    candidate = Path(path)
    # Windows drive-relative (C:foo) and root-relative (\\foo) paths depend on
    # hidden per-drive cwd state; only a complete absolute path is unambiguous.
    if candidate.anchor and not candidate.is_absolute():
        raise ValueError("invalid path: drive/root-relative path is not allowed")
    if candidate.is_absolute() and not allow_absolute:
        raise ValueError("invalid path: absolute path is not allowed")
    if ".." in candidate.parts or ".." in path.replace("\\", "/").split("/"):
        raise ValueError("invalid path: parent traversal is not allowed")
    target = (root / candidate).resolve()
    if not path_within(target, root):
        raise ValueError("path escapes workspace root")
    return target
