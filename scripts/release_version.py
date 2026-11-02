#!/usr/bin/env python3
"""Resolve one Trilobite release version for every native build host.

Resolution order:
1. An explicit compatibility override.
2. The exact checked-out Git tag (recommended for releases).
3. The version source file `version.json` (architecture.product.iteration).
4. src-tauri/tauri.conf.json (legacy fallback for trees without the source file).
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$")


def normalize_version(value: str, source: str) -> str:
    normalized = value.strip()
    if normalized.startswith("v"):
        normalized = normalized[1:]
    if not VERSION_RE.fullmatch(normalized):
        raise ValueError(
            f"invalid Trilobite version from {source}: {value!r}; expected X.Y.Z or X.Y.Z-prerelease"
        )
    return normalized


def exact_git_tag(root: Path = ROOT) -> str | None:
    result = subprocess.run(
        ["git", "describe", "--tags", "--exact-match", "--match", "v[0-9]*"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return normalize_version(result.stdout, "exact Git tag")


def configured_version(root: Path = ROOT) -> str:
    source_path = root / "version.json"
    if source_path.exists():
        return source_file_version(root)
    config_path = root / "src-tauri" / "tauri.conf.json"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        value = config["version"]
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read Trilobite version from {config_path}: {error}") from error
    if not isinstance(value, str):
        raise ValueError(f"Trilobite version in {config_path} must be a string")
    return normalize_version(value, str(config_path))


def source_file_version(root: Path = ROOT) -> str:
    """Read the three-part source of truth (scripts/version.mjs writes it)."""
    path = root / "version.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read Trilobite version source {path}: {error}") from error
    parts: list[int] = []
    for key in ("architecture", "product", "iteration"):
        value = raw.get(key) if isinstance(raw, dict) else None
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f"Trilobite version source {path} field {key!r} must be a non-negative integer")
        parts.append(value)
    return normalize_version(".".join(str(part) for part in parts), str(path))


def resolve_release_version(explicit: str | None = None, root: Path = ROOT) -> str:
    if explicit:
        return normalize_version(explicit, "--version")
    return exact_git_tag(root) or configured_version(root)


if __name__ == "__main__":
    try:
        print(resolve_release_version())
    except ValueError as error:
        raise SystemExit(str(error)) from error
