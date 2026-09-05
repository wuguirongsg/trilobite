#!/usr/bin/env python3
"""Build a native, source-based InkNote sidecar bundle.

Run this script on each target platform. It creates a self-contained directory
with the host's CPython 3.11 runtime, locked base dependencies, InkNote source,
and pip. Optional solver/science components are intentionally installed later
under the user's app-data directory.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "sidecar"
BUILD_ROOT = ROOT / ".build" / "sidecar-source-bundle"


def target_name() -> str:
    operating_system = {
        "Darwin": "darwin",
        "Linux": "linux",
        "Windows": "windows",
    }.get(platform.system())
    machine = (
        platform.machine()
        or os.environ.get("PROCESSOR_ARCHITECTURE", "")
        or os.environ.get("PROCESSOR_ARCHITEW6432", "")
        or ("AMD64" if platform.system() == "Windows" and sys.maxsize > 2**32 else "")
    )
    architecture = {
        "arm64": "arm64",
        "ARM64": "arm64",
        "aarch64": "arm64",
        "x86_64": "x64",
        "AMD64": "x64",
    }.get(machine)
    if not operating_system or not architecture:
        raise SystemExit(f"unsupported build platform: {platform.system()}-{machine}")
    return f"{operating_system}-{architecture}"


def run(command: list[str], *, environment: dict[str, str] | None = None) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, env=environment, check=True)


def environment_python(environment_dir: Path) -> Path:
    if platform.system() == "Windows":
        return environment_dir / "Scripts" / "python.exe"
    return environment_dir / "bin" / "python3"


def runtime_python(bundle_dir: Path) -> Path:
    if platform.system() == "Windows":
        return bundle_dir / "python" / "python.exe"
    return bundle_dir / "python" / "bin" / "python3"


def runtime_site_packages(bundle_dir: Path, version: tuple[int, int]) -> Path:
    if platform.system() == "Windows":
        return bundle_dir / "python" / "Lib" / "site-packages"
    return (
        bundle_dir
        / "python"
        / "lib"
        / f"python{version[0]}.{version[1]}"
        / "site-packages"
    )


def clean_directory(path: Path, allowed_parent: Path) -> None:
    resolved = path.resolve()
    parent = allowed_parent.resolve()
    if resolved == parent or parent not in resolved.parents:
        raise RuntimeError(f"refusing to clean path outside {parent}: {resolved}")
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)


def copy_tree(source: Path, destination: Path) -> None:
    shutil.copytree(
        source,
        destination,
        dirs_exist_ok=True,
        symlinks=False,
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            "*.pyo",
            ".pytest_cache",
        ),
    )


def create_clean_environment(target: str) -> Path:
    environment_dir = BUILD_ROOT / target / "environment"
    environment_dir.parent.mkdir(parents=True, exist_ok=True)
    sync_environment = os.environ.copy()
    sync_environment["UV_PROJECT_ENVIRONMENT"] = str(environment_dir)
    run(
        [
            "uv",
            "sync",
            "--frozen",
            "--no-dev",
            "--no-install-project",
            "--project",
            str(SIDECAR),
            "--python",
            "3.11",
            "--managed-python",
        ],
        environment=sync_environment,
    )
    python = environment_python(environment_dir)
    if not python.is_file():
        raise RuntimeError(f"uv did not create {python}")
    run([str(python), "-m", "ensurepip", "--upgrade"])
    return python


def inspect_environment(python: Path) -> dict:
    code = (
        "import json, site, sys;"
        "print(json.dumps({"
        "'base_prefix':sys.base_prefix,"
        "'version':[sys.version_info.major,sys.version_info.minor],"
        "'site_packages':site.getsitepackages()[-1]"
        "}))"
    )
    result = subprocess.run(
        [str(python), "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def validate_bundle(bundle_dir: Path) -> None:
    bundle_dir = bundle_dir.resolve()
    python = runtime_python(bundle_dir)
    app_dir = (bundle_dir / "app").resolve()
    code = (
        "import importlib.util, json, sys;"
        f"sys.path.insert(0, {str(app_dir)!r});"
        "import fastapi, inknote_agent.server, pip;"
        "optional={name:importlib.util.find_spec(name) is not None "
        "for name in ('z3','ortools','pyspiel','open_spiel','matplotlib')};"
        "print(json.dumps({'python':sys.version,'optional':optional}))"
    )
    result = subprocess.run(
        [str(python), "-c", code],
        cwd=bundle_dir,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    payload = json.loads(result.stdout.splitlines()[-1])
    unexpected = [
        name
        for name in ("z3", "ortools", "pyspiel", "open_spiel")
        if payload["optional"].get(name)
    ]
    if unexpected:
        raise RuntimeError(f"optional solver packages leaked into base bundle: {unexpected}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "sidecar")
    parser.add_argument("--target", help="native release target metadata")
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    native_target = target_name()
    if args.target and args.target != native_target:
        raise RuntimeError(
            f"cross-platform sidecar builds are unsupported: "
            f"host={native_target} requested={args.target}"
        )
    target = native_target

    clean_python = create_clean_environment(target)
    details = inspect_environment(clean_python)
    base_prefix = Path(details["base_prefix"])
    source_site_packages = Path(details["site_packages"])
    version = tuple(details["version"])
    if version != (3, 11):
        raise RuntimeError(f"sidecar requires Python 3.11, got {version}")

    target_root = args.output_dir / target
    bundle_dir = target_root / "inknote-sidecar"
    target_root.mkdir(parents=True, exist_ok=True)
    clean_directory(bundle_dir, target_root)

    copy_tree(base_prefix, bundle_dir / "python")
    bundled_site_packages = runtime_site_packages(bundle_dir, version)
    if bundled_site_packages.exists():
        shutil.rmtree(bundled_site_packages)
    copy_tree(
        source_site_packages,
        bundled_site_packages,
    )
    app_dir = bundle_dir / "app"
    app_dir.mkdir(parents=True)
    shutil.copy2(SIDECAR / "main.py", app_dir / "main.py")
    copy_tree(SIDECAR / "inknote_agent", app_dir / "inknote_agent")
    copy_tree(SIDECAR / "skills", app_dir / "skills")
    (bundle_dir / "bundle-metadata.json").write_text(
        json.dumps(
            {
                "version": args.version,
                "target": target,
                "python": f"{version[0]}.{version[1]}",
                "entrypoint": (
                    "python/python.exe"
                    if platform.system() == "Windows"
                    else "python/bin/python3"
                ),
                "script": "app/main.py",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    validate_bundle(bundle_dir)
    executable = runtime_python(bundle_dir)
    if platform.system() != "Windows" and not os.access(executable, os.X_OK):
        raise RuntimeError(f"bundled Python is not executable: {executable}")
    file_count = sum(1 for path in bundle_dir.rglob("*") if path.is_file())
    size_bytes = sum(path.stat().st_size for path in bundle_dir.rglob("*") if path.is_file())
    print(
        f"bundle={bundle_dir} target={target} version={args.version} "
        f"files={file_count} size_bytes={size_bytes}"
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        raise SystemExit(f"sidecar bundle build failed: {error}") from error
