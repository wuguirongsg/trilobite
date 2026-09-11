#!/usr/bin/env python3
"""Assemble a drag-to-Applications macOS `.app` for the source runtime.

The bundle is intentionally a *source-runtime* app, not a signed distributable:
`Contents/MacOS/Trilobite` is a small launcher that sets `TRILOBITE_SOURCE_ROOT`,
`TRILOBITE_UI_DIST` and an isolated data dir, then execs the precompiled Rust
host. The app is ad-hoc signed only. Source root stays outside the bundle so
UI/Python generations can evolve and the bundle stays immutable.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import plistlib
import platform
import shutil
import stat
import subprocess
from pathlib import Path

from package_source_runtime import build_relative_ui_dist


ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "Trilobite"
WRAPPER = """#!/bin/sh
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
RES="$DIR/../Resources"
export TRILOBITE_MANAGED_SOURCE="${TRILOBITE_MANAGED_SOURCE:-1}"
SEED="$(cat "$RES/seed-source-root" 2>/dev/null)"
SOURCE_ROOT="${TRILOBITE_SOURCE_ROOT:-$SEED}"
if [ ! -d "$SOURCE_ROOT" ]; then
  osascript -e 'display alert "Trilobite 找不到引导源码目录" message "首次运行需要可用的源码根（含 ui/ 与 sidecar/）。请设置 TRILOBITE_SOURCE_ROOT。当前：'"$SOURCE_ROOT"'"' >/dev/null 2>&1 || true
  exit 1
fi
export TRILOBITE_SOURCE_ROOT="$SOURCE_ROOT"
export TRILOBITE_UI_DIST="${TRILOBITE_UI_DIST:-$RES/ui-dist}"
export TRILOBITE_INSTANCE_ID="${TRILOBITE_INSTANCE_ID:-app-main}"
export TRILOBITE_DATA_DIR="${TRILOBITE_DATA_DIR:-$HOME/.trilobite-app}"
exec "$DIR/tlb-tauri" "$@"
"""


def current_target() -> str:
    if platform.system() != "Darwin":
        raise SystemExit("macOS app packaging must run on macOS")
    machine = platform.machine()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64"}.get(machine)
    if not arch:
        raise SystemExit(f"unsupported macOS architecture: {machine}")
    return f"darwin-{arch}"


def info_plist(version: str) -> bytes:
    return plistlib.dumps(
        {
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleIdentifier": "com.trilobite.agent",
            "CFBundleVersion": version,
            "CFBundleShortVersionString": version,
            "CFBundlePackageType": "APPL",
            "CFBundleExecutable": APP_NAME,
            "CFBundleIconFile": "app-icon",
            "CFBundleInfoDictionaryVersion": "6.0",
            "LSMinimumSystemVersion": "10.15",
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHighResolutionCapable": True,
            "NSPrincipalClass": "NSApplication",
        }
    )


def assemble_app(
    host: Path,
    ui_root: Path,
    source_root: Path,
    version: str,
    target: str,
    output_dir: Path,
) -> Path:
    app = output_dir / f"{APP_NAME}.app"
    shutil.rmtree(app, ignore_errors=True)
    macos = app / "Contents" / "MacOS"
    resources = app / "Contents" / "Resources"
    macos.mkdir(parents=True)
    resources.mkdir(parents=True)

    shutil.copy2(host, macos / "tlb-tauri")
    (macos / "tlb-tauri").chmod(0o755)

    launcher = macos / APP_NAME
    launcher.write_text(WRAPPER, encoding="utf-8")
    launcher.chmod(0o755)

    (app / "Contents" / "Info.plist").write_bytes(info_plist(version))
    (app / "Contents" / "PkgInfo").write_text("APPL????", encoding="ascii")

    if not build_relative_ui_dist(ui_root, resources / "ui-dist"):
        raise SystemExit(f"无法构建 UI dist（需要 ui/node_modules）：{ui_root}")

    icon = ROOT / "src-tauri" / "icons" / "icon.icns"
    if icon.is_file():
        shutil.copy2(icon, resources / "app-icon.icns")

    # 首次运行从该源码根引导（含 ui/、sidecar/ 与本机 .venv）到 `<数据根>/self`。
    (resources / "seed-source-root").write_text(str(source_root) + "\n", encoding="utf-8")

    (resources / "manifest.json").write_text(
        json.dumps(
            {
                "name": f"{APP_NAME}.app",
                "version": version,
                "target": target,
                "built_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
                "seed_source_root": str(source_root),
                "source_runtime": True,
                "managed_source": True,
                "signed": "ad-hoc",
                "distributable": False,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return app


def ad_hoc_sign(app: Path) -> None:
    for command in (
        ["codesign", "--force", "--deep", "--sign", "-", str(app)],
        ["xattr", "-cr", str(app)],
    ):
        try:
            subprocess.run(command, check=False)
        except OSError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=f"0.1.0-snapshot-{dt.date.today().isoformat()}")
    parser.add_argument("--host", type=Path, default=ROOT / "target" / "release" / "tlb-tauri")
    parser.add_argument("--ui-root", type=Path, default=ROOT / "ui")
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "macos-app")
    parser.add_argument("--zip", action="store_true", help="also produce a zip for drag-install")
    parser.add_argument("--dmg", action="store_true", help="also produce a drag-install .dmg")
    args = parser.parse_args()

    target = current_target()
    if not args.host.is_file():
        raise SystemExit(f"source-runtime host not found: {args.host} (run `pnpm build:source-host`)")
    source_root = args.source_root.resolve()
    if not (source_root / "sidecar" / "main.py").is_file():
        raise SystemExit(f"source root must contain sidecar/main.py: {source_root}")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    app = assemble_app(
        args.host, args.ui_root, source_root, args.version, target, args.output_dir
    )
    ad_hoc_sign(app)

    print(f"app={app}")
    print(f"source_root={source_root}")
    if args.zip:
        archive = args.output_dir / f"{APP_NAME}-{args.version}-{target}.zip"
        subprocess.run(
            ["ditto", "-c", "-k", "--keepParent", str(app), str(archive)], check=True
        )
        print(f"zip={archive}")
    if args.dmg:
        stage = args.output_dir / "dmg-stage"
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True)
        shutil.copytree(app, stage / f"{APP_NAME}.app", symlinks=True)
        applications = stage / "Applications"
        if not applications.exists():
            applications.symlink_to("/Applications")
        dmg = args.output_dir / f"{APP_NAME}-{args.version}-{target}.dmg"
        if dmg.exists():
            dmg.unlink()
        subprocess.run(
            [
                "hdiutil",
                "create",
                "-volname",
                APP_NAME,
                "-srcfolder",
                str(stage),
                "-ov",
                "-format",
                "UDZO",
                str(dmg),
            ],
            check=True,
        )
        shutil.rmtree(stage, ignore_errors=True)
        print(f"dmg={dmg}")
    print("drag the .app to /Applications; not code-signed for distribution")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as error:
        raise SystemExit(f"macOS app packaging failed: {error}") from error
