#!/usr/bin/env python3
"""Package the native UI build toolchain for the signed runtime manifest.

The toolchain is a trimmed copy of the locked `ui/node_modules` plus a
`toolchain.json` sentinel. It is downloaded on demand only when a UI evolution
build is requested, so the baseline installer never carries Node or dev
dependencies. This script handles no signing keys; it only produces the archive
and its metadata, which the release pipeline adds to the signed catalog.
"""

from __future__ import annotations

import argparse
import hashlib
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
UI_ROOT = ROOT / "ui"
ENTRYPOINT = "toolchain.json"
TOOLCHAIN_IGNORE = shutil.ignore_patterns(
    "__pycache__",
    "*.pyc",
    "*.pyo",
    ".DS_Store",
    ".cache",
    ".vite",
)


def current_target() -> str:
    operating_system = {"Darwin": "darwin", "Linux": "linux", "Windows": "windows"}.get(
        platform.system()
    )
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


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def vite_entrypoint(ui_root: Path) -> Path:
    return ui_root / "node_modules" / "vite" / "bin" / "vite.js"


def ensure_node_modules(ui_root: Path) -> None:
    if not vite_entrypoint(ui_root).is_file():
        raise SystemExit(
            f"ui/node_modules is not installed or missing Vite: {vite_entrypoint(ui_root)}"
        )


def stage_toolchain(ui_root: Path, staging: Path) -> None:
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    # Preserve internal symlinks (pnpm layout) but materialize the top-level
    # node_modules so the archive is self-contained.
    shutil.copytree(
        ui_root / "node_modules",
        staging / "node_modules",
        symlinks=True,
        ignore=TOOLCHAIN_IGNORE,
    )
    (staging / ENTRYPOINT).write_text(
        json.dumps(
            {
                "schema_version": 1,
                "vite_entrypoint": "node_modules/vite/bin/vite.js",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def archive_toolchain(staging: Path, destination: Path, use_zip: bool) -> None:
    if use_zip:
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in staging.rglob("*"):
                archive.write(path, path.relative_to(staging).as_posix())
    else:
        with tarfile.open(destination, "w:gz") as archive:
            for path in staging.iterdir():
                archive.add(path, arcname=path.name, recursive=True)


def package_ui_toolchain(
    ui_root: Path,
    target: str,
    version: str,
    output_dir: Path,
) -> dict[str, object]:
    ensure_node_modules(ui_root)
    output_dir.mkdir(parents=True, exist_ok=True)
    use_zip = platform.system() == "Windows"
    suffix = ".zip" if use_zip else ".tar.gz"
    archive_path = output_dir / f"tlb-ui-toolchain-{target}{suffix}"
    metadata_path = output_dir / "ui-toolchain-metadata.json"
    if archive_path.is_file() and archive_path.stat().st_size > 1024 and metadata_path.is_file():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if (
                metadata.get("target") == target
                and metadata.get("version") == version
                and metadata.get("file") == archive_path.name
                and metadata.get("entrypoint") == ENTRYPOINT
            ):
                print(f"ui_toolchain={archive_path} (reused)")
                return metadata
        except (OSError, json.JSONDecodeError):
            pass

    staging = output_dir / "ui-toolchain-build" / target / "ui-toolchain"
    stage_toolchain(ui_root, staging)
    archive_toolchain(staging, archive_path, use_zip)
    shutil.rmtree(staging, ignore_errors=True)

    metadata = {
        "id": f"ui-toolchain-{target}",
        "target": target,
        "version": version,
        "file": archive_path.name,
        "archive_format": "zip" if use_zip else "tar_gz",
        "entrypoint": ENTRYPOINT,
        "size_bytes": archive_path.stat().st_size,
        "sha256": sha256(archive_path),
    }
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"ui_toolchain={archive_path}")
    print(f"metadata={metadata_path}")
    return metadata


def run_local_ui_build(ui_root: Path, output_dir: Path) -> None:
    """Best-effort: verify the packaged deps can build the current UI."""
    node = shutil.which("node")
    if not node:
        return
    subprocess.run(
        [
            node,
            str(vite_entrypoint(ui_root)),
            "build",
            "--base",
            "./",
            "--outDir",
            str(output_dir),
            "--emptyOutDir",
        ],
        cwd=ui_root,
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Trilobite runtime version")
    parser.add_argument("--target", default=current_target())
    parser.add_argument("--ui-root", type=Path, default=UI_ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "ui-toolchain")
    parser.add_argument(
        "--verify-build",
        action="store_true",
        help="also run a local Vite build against the current UI to sanity-check the toolchain",
    )
    args = parser.parse_args()
    actual_target = current_target()
    if args.target != actual_target:
        raise SystemExit(f"--target {args.target} does not match native host {actual_target}")

    metadata = package_ui_toolchain(args.ui_root, args.target, args.version, args.output_dir)
    if args.verify_build:
        run_local_ui_build(args.ui_root, args.output_dir / "verify-dist")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"UI toolchain build failed: {error}") from error
