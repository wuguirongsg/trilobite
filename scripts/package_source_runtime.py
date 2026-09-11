#!/usr/bin/env python3
"""Package a runnable, self-hosted Trilobite source runtime for one native host.

This is a *technical-user* snapshot, not a signed installer: it ships a
precompiled Rust source-runtime host, a prebuilt UI `dist`, and the source tree
so UI/Python can be iterated without recompiling Cargo. The bundled CPython and
platform signing keys required for a real installer are intentionally out of
scope; the sidecar still uses the source virtual environment (or system Python).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

UI_EXCLUDE = {
    "node_modules",
    "dist",
    ".git",
    "__pycache__",
    ".DS_Store",
    ".pytest_cache",
}
SIDECAR_EXCLUDE = {
    ".git",
    "__pycache__",
    ".DS_Store",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}

README = """# Trilobite 源码运行时快照

这是一个**技术用户快照包**，不是签名发行版。它包含预编译的 Rust Host、预构建的
UI `dist` 和源码树，用于在**本机**解压即运行，并可在不重编 Rust 的情况下迭代
UI / Python。

## 运行

```sh
./start.sh
```

可选环境变量：

- `TRILOBITE_DATA_DIR`：数据根，默认 `$HOME/.trilobite-source`（隔离，避免与
  `pnpm tauri dev` 或已安装版本争用同一数据根，也避免复用旧的 generation 指针）。
  想接入正式数据时显式传 `TRILOBITE_DATA_DIR="$HOME/.trilobite"`。
- `TRILOBITE_INSTANCE_ID`：实例 id，默认 `source-main`。

## 前置

- Python 3.12（sidecar 依赖来自 `source/sidecar/.venv`；本包按需携带）。
- 若要**重新构建 UI**：需要 Node + pnpm（在 `source/ui` 执行 `pnpm install && pnpm build`），
  或使用设置页/受管运行时下载的受管 Node 与 UI 工具链。

## 自行迭代（不重编 Rust）

- Python：直接改 `source/sidecar/tlb_agent/**`，重启 `./start.sh` 生效。
- UI：改 `source/ui/src/**` 后重新构建 dist，再把 `TRILOBITE_UI_DIST` 指向新
  `dist`；或在应用内触发 UI-only build 晋升为新 generation。
- 回退：generation 指针保留 `active → previous-good → baseline`，可回退。

## 限制

- 仅限本机（<target>）；未携带 Node/CPython，未签名、未公证，勿对外分发。
- 自动进化闭环（反思→提案→隔离评测→晋升）尚未实现；当前是手动代际迭代。
"""


def current_target() -> str:
    operating_system = {"Darwin": "darwin", "Linux": "linux", "Windows": "windows"}.get(
        platform.system()
    )
    machine = platform.machine()
    architecture = {
        "arm64": "arm64",
        "aarch64": "arm64",
        "x86_64": "x64",
        "AMD64": "x64",
    }.get(machine)
    if not operating_system or not architecture:
        raise SystemExit(f"unsupported build platform: {platform.system()}-{machine}")
    return f"{operating_system}-{architecture}"


def ignore_factory(exclude: set[str], keep_sidecar_venv: bool):
    def ignore(directory: str, names: list[str]) -> set[str]:
        skipped = {name for name in names if name in exclude}
        if not keep_sidecar_venv and ".venv" in names and Path(directory).name == "sidecar":
            skipped.add(".venv")
        return skipped

    return ignore


def copy_tree(source: Path, destination: Path, exclude: set[str], keep_sidecar_venv: bool) -> None:
    shutil.copytree(
        source,
        destination,
        symlinks=True,
        ignore=ignore_factory(exclude, keep_sidecar_venv),
    )


def build_relative_ui_dist(ui_root: Path, out_dir: Path) -> bool:
    """用相对 base 构建 UI dist；自定义协议带 nonce 前缀，绝对 /assets 会丢前缀。"""
    vite = ui_root / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite.is_file():
        return False
    subprocess.run(
        [
            "node",
            str(vite),
            "build",
            "--base",
            "./",
            "--outDir",
            str(out_dir),
            "--emptyOutDir",
        ],
        cwd=ui_root,
        check=True,
    )
    return True


def stage_ui_dist(ui_root: Path, out_dir: Path) -> None:
    if build_relative_ui_dist(ui_root, out_dir):
        return
    source_dist = ui_root / "dist"
    if not (source_dist / "index.html").is_file():
        raise SystemExit(
            f"无法构建 UI dist，且没有现成产物：{source_dist}（先 `pnpm install` 或 `pnpm --filter ui build`）"
        )
    shutil.copytree(source_dist, out_dir)
    index = (out_dir / "index.html").read_text(encoding="utf-8")
    if 'src="/assets' in index or 'href="/assets' in index:
        raise SystemExit(
            "现成 ui/dist 使用绝对 /assets 路径，源码运行时自定义协议会白屏；"
            "请安装 ui 依赖后重跑（脚本会用 --base ./ 重建）"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=f"0.1.0-snapshot-{dt.date.today().isoformat()}")
    parser.add_argument("--target", default=current_target())
    parser.add_argument("--host", type=Path, default=ROOT / "target" / "release" / "tlb-tauri")
    parser.add_argument("--ui-root", type=Path, default=ROOT / "ui")
    parser.add_argument("--sidecar-root", type=Path, default=ROOT / "sidecar")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "source-runtime")
    parser.add_argument(
        "--with-venv",
        action="store_true",
        help="include sidecar/.venv so the snapshot runs without bootstrapping Python",
    )
    args = parser.parse_args()

    actual_target = current_target()
    if args.target != actual_target:
        raise SystemExit(f"--target {args.target} does not match native host {actual_target}")
    host = args.host
    if not host.is_file():
        raise SystemExit(f"source-runtime host not found: {host} (run `pnpm build:source-host`)")
    if not (args.sidecar_root / "main.py").is_file():
        raise SystemExit(f"sidecar main.py not found: {args.sidecar_root / 'main.py'}")

    package_name = f"trilobite-source-{args.version}-{args.target}"
    args.output_dir.mkdir(parents=True, exist_ok=True)
    staging = args.output_dir / package_name
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)

    shutil.copy2(host, staging / "tlb-tauri")
    (staging / "tlb-tauri").chmod(
        (staging / "tlb-tauri").stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
    )
    source_root = staging / "source"
    copy_tree(args.ui_root, source_root / "ui", UI_EXCLUDE, False)
    stage_ui_dist(args.ui_root, source_root / "ui" / "dist")
    copy_tree(
        args.sidecar_root,
        source_root / "sidecar",
        SIDECAR_EXCLUDE,
        args.with_venv,
    )

    start_script = staging / "start.sh"
    start_script.write_text(
        """#!/bin/sh
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
export TRILOBITE_MANAGED_SOURCE="${TRILOBITE_MANAGED_SOURCE:-1}"
export TRILOBITE_SOURCE_ROOT="$DIR/source"
export TRILOBITE_UI_DIST="$DIR/source/ui/dist"
export TRILOBITE_INSTANCE_ID="${TRILOBITE_INSTANCE_ID:-source-main}"
export TRILOBITE_DATA_DIR="${TRILOBITE_DATA_DIR:-$HOME/.trilobite-source}"
exec "$DIR/tlb-tauri" "$@"
""",
        encoding="utf-8",
    )
    start_script.chmod(0o755)
    (staging / "README.md").write_text(README.replace("<target>", args.target), encoding="utf-8")
    (staging / "VERSION").write_text(args.version + "\n", encoding="utf-8")
    (staging / "manifest.json").write_text(
        json.dumps(
            {
                "name": package_name,
                "version": args.version,
                "target": args.target,
                "built_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
                "source_runtime": True,
                "with_sidecar_venv": args.with_venv,
                "signed": False,
                "distributable": False,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    archive = args.output_dir / f"{package_name}.tar.gz"
    with tarfile.open(archive, "w:gz") as handle:
        handle.add(staging, arcname=package_name)
    shutil.rmtree(staging, ignore_errors=True)

    print(f"package={staging}")
    print(f"archive={archive}")
    print(f"size_bytes={archive.stat().st_size}")
    print("extract and run ./start.sh on the same host; not for distribution")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as error:
        raise SystemExit(f"source-runtime packaging failed: {error}") from error
