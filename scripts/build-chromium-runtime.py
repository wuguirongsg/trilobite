#!/usr/bin/env python3
"""Download and archive Playwright Chromium for the current native platform.

The archive preserves Playwright's browser-cache layout. It is an input to the
signed runtime manifest, never bundled into the desktop installer.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "sidecar"


def current_target() -> str:
    os_name = {"Darwin": "darwin", "Linux": "linux", "Windows": "windows"}.get(platform.system())
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "AMD64": "x64"}.get(platform.machine())
    if not os_name or not arch:
        raise SystemExit(f"unsupported build platform: {platform.system()}-{platform.machine()}")
    return f"{os_name}-{arch}"


def sidecar_python() -> Path:
    candidates = [
        SIDECAR / ".venv" / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python"),
        Path(sys.executable),
    ]
    for candidate in candidates:
        if candidate.is_file() and subprocess.run(
            [str(candidate), "-c", "import playwright"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ).returncode == 0:
            return candidate
    raise SystemExit("Playwright is unavailable; install the sidecar project dependencies first")


def archive_directory(source: Path, destination: Path, use_zip: bool) -> None:
    if use_zip:
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in source.rglob("*"):
                archive.write(path, path.relative_to(source).as_posix())
    else:
        with tarfile.open(destination, "w:gz") as archive:
            for path in source.iterdir():
                archive.add(path, arcname=path.name, recursive=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="InkNote runtime version")
    parser.add_argument("--target", default=current_target())
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "chromium")
    args = parser.parse_args()
    actual_target = current_target()
    if args.target != actual_target:
        raise SystemExit(f"--target {args.target} does not match native host {actual_target}")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    use_zip = platform.system() == "Windows"
    suffix = ".zip" if use_zip else ".tar.gz"
    archive_path = args.output_dir / f"inknote-chromium-{args.target}{suffix}"
    metadata_path = args.output_dir / "chromium-metadata.json"
    if archive_path.is_file() and archive_path.stat().st_size > 1024 and metadata_path.is_file():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if (
                metadata.get("target") == args.target
                and metadata.get("version") == args.version
                and metadata.get("file") == archive_path.name
                and metadata.get("entrypoint")
            ):
                print(f"chromium={archive_path} (reused)")
                print(f"metadata={metadata_path} (reused)")
                return
        except (OSError, json.JSONDecodeError):
            pass

    staging = ROOT / ".build" / "playwright" / args.target / "browsers"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["PLAYWRIGHT_BROWSERS_PATH"] = str(staging)
    python = sidecar_python()
    subprocess.run([str(python), "-m", "playwright", "install", "chromium"], cwd=ROOT, env=environment, check=True)

    executable = subprocess.check_output(
        [str(python), "-c", "from playwright.sync_api import sync_playwright; p=sync_playwright().start(); print(p.chromium.executable_path); p.stop()"],
        cwd=ROOT,
        env=environment,
        text=True,
    ).strip()
    executable_path = Path(executable)
    try:
        entrypoint = executable_path.relative_to(staging).as_posix()
    except ValueError as error:
        raise RuntimeError("Playwright returned a browser executable outside its staging directory") from error
    if not executable_path.is_file():
        raise RuntimeError(f"Playwright did not install Chromium executable: {executable_path}")

    archive_directory(staging, archive_path, use_zip)
    metadata_path = args.output_dir / "chromium-metadata.json"
    metadata_path.write_text(
        json.dumps(
            {
                "id": f"chromium-{args.target}",
                "target": args.target,
                "version": args.version,
                "file": archive_path.name,
                "archive_format": "zip" if use_zip else "tar_gz",
                "entrypoint": entrypoint,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"chromium={archive_path}")
    print(f"metadata={metadata_path}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Chromium runtime build failed: {error}") from error
