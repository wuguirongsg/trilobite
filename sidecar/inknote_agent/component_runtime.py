"""App-data Python component directories shared by the frozen sidecar workers."""

from __future__ import annotations

import importlib
import os
import site
import sys
from pathlib import Path


SOLVER_PACKAGES = (
    "z3-solver==5.0.0.0",
    "ortools==9.15.6755",
    "open-spiel==2.0.1",
)
SCIENCE_PACKAGES = (
    "numpy==2.4.6",
    "pandas==3.0.5",
    "matplotlib==3.11.1",
)


def components_root() -> Path:
    configured = os.environ.get("INKNOTE_COMPONENTS_ROOT", "").strip()
    py_ver = f"python{sys.version_info.major}{sys.version_info.minor}"
    if configured:
        p = Path(configured)
        if p.name.startswith("python") and p.name != py_ver:
            return p.parent / py_ver
        return p
    return Path(__file__).resolve().parents[1] / ".components"


def component_dir(kind: str) -> Path:
    if kind not in {"science", "solvers"}:
        raise ValueError(f"unknown component kind: {kind}")
    return components_root() / kind


def _is_binary_compatible(target: Path) -> bool:
    """Check whether compiled C-extensions in target match current Python version."""
    py_ver_tag = f"cpython-{sys.version_info.major}{sys.version_info.minor}"
    for ext in target.glob("**/*.so"):
        name = ext.name
        if ".cpython-" in name and py_ver_tag not in name:
            return False
    for ext in target.glob("**/*.pyd"):
        name = ext.name
        if ".cp" in name and f"cp{sys.version_info.major}{sys.version_info.minor}" not in name:
            return False
    return True


def activate_component(kind: str) -> Path:
    """Make a previously installed --target directory importable if binary compatible."""

    target = component_dir(kind)
    if target.is_dir():
        if not _is_binary_compatible(target):
            import warnings
            warnings.warn(
                f"[component_runtime] Skipping component '{kind}' at {target} "
                f"due to C-extension Python version mismatch (running Python {sys.version_info.major}.{sys.version_info.minor})"
            )
            return target
        value = str(target)
        site.addsitedir(value)
        real_value = os.path.realpath(value)
        for p in list(sys.path):
            if p == value or os.path.realpath(p) == real_value:
                sys.path.remove(p)
        sys.path.insert(0, value)
        importlib.invalidate_caches()
    return target


def pip_install_command(kind: str, packages: list[str], index_url: str | None) -> list[str]:
    target = component_dir(kind)
    target.mkdir(parents=True, exist_ok=True)
    pip_args = [
        "install",
        "--upgrade",
        "--prefer-binary",
        "--target",
        str(target),
        *packages,
    ]
    if index_url:
        pip_args.extend(["--index-url", index_url])
    return [sys.executable, "-m", "pip", *pip_args]
