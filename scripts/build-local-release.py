#!/usr/bin/env python3
"""Build the current host's beta installer and Python sidecar.

This command is intentionally native-only. Run it once on each supported host
(macOS ARM64, Windows x64 and Linux x64), all checked out at the same Git tag.
It never reads a manifest signing key or GitHub token.
"""

from __future__ import annotations

import argparse
import json
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from release_version import resolve_release_version
from node_runtime_catalog import node_artifact


ROOT = Path(__file__).resolve().parents[1]
MODEL_CATALOG = ROOT / "scripts" / "local-ai-model-catalog.json"


def host_target() -> str:
    operating_system = {"Darwin": "darwin", "Windows": "windows", "Linux": "linux"}.get(platform.system())
    machine = (
        platform.machine()
        or os.environ.get("PROCESSOR_ARCHITECTURE", "")
        or os.environ.get("PROCESSOR_ARCHITEW6432", "")
        or ("AMD64" if platform.system() == "Windows" and sys.maxsize > 2**32 else "")
    )
    architecture = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "AMD64": "x86_64"}.get(machine)
    if not operating_system or not architecture:
        raise SystemExit(f"unsupported host: {platform.system()}-{platform.machine()}")
    target_architecture = {"arm64": "arm64", "x86_64": "x64"}[architecture]
    return f"{operating_system}-{target_architecture}"


def bundle_kind(target: str) -> tuple[str, str]:
    bundles = {
        "darwin-arm64": ("dmg", "*.dmg"),
        "windows-x64": ("nsis", "*.exe"),
        "linux-x64": ("appimage", "*.AppImage"),
    }
    try:
        return bundles[target]
    except KeyError as error:
        raise SystemExit(
            f"{target} is not a beta release target; expected darwin-arm64, windows-x64, or linux-x64"
        ) from error


def single_file(directory: Path, pattern: str) -> Path:
    matches = sorted(directory.glob(pattern))
    if len(matches) != 1:
        names = ", ".join(path.name for path in matches) or "none"
        raise RuntimeError(f"expected exactly one {pattern} in {directory}, got: {names}")
    return matches[0]


def run(command: list[str], environment: dict[str, str]) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, env=environment, check=True)


def local_model_artifacts() -> list[dict]:
    try:
        models = json.loads(MODEL_CATALOG.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RuntimeError(f"invalid local AI model catalog JSON: {error}") from error
    if not isinstance(models, list) or not models:
        raise RuntimeError("local AI model catalog must be a non-empty list")
    required = {"id", "display_name", "parameter_count_billions", "min_memory_gib", "recommended_memory_gib", "max_context_tokens", "default_context_tokens", "capability", "license_url", "repo", "revision", "file", "size_bytes", "sha256"}
    artifacts = []
    model_ids: set[str] = set()
    for model in models:
        if not isinstance(model, dict) or not required <= model.keys():
            raise RuntimeError(f"local AI model catalog has incomplete entry: {model}")
        model_id = str(model["id"])
        if model_id in model_ids:
            raise RuntimeError(f"local AI model catalog has duplicate id: {model_id}")
        model_ids.add(model_id)
        if not model_id.startswith("qwen") or "/qwen" not in str(model["repo"]).lower():
            raise RuntimeError(f"packaged local model must be from the Qwen family: {model_id}")
        if not re.fullmatch(r"[0-9a-f]{64}", str(model["sha256"])):
            raise RuntimeError(f"local AI model has invalid SHA-256: {model_id}")
        if int(model["size_bytes"]) <= 0:
            raise RuntimeError(f"local AI model has invalid size: {model_id}")
        if int(model["default_context_tokens"]) > int(model["max_context_tokens"]):
            raise RuntimeError(f"local AI model default context exceeds maximum: {model_id}")
        if int(model["min_memory_gib"]) > int(model["recommended_memory_gib"]):
            raise RuntimeError(f"local AI model memory recommendation is invalid: {model_id}")
        artifacts.append({
            "id": model["id"], "kind": "model", "target": "any", "version": model["revision"],
            "size_bytes": model["size_bytes"], "sha256": model["sha256"], "license_url": model["license_url"],
            "license_acceptance_required": bool(model.get("license_acceptance_required", False)),
            "sources": [{"provider": "model_scope", "url": f"https://modelscope.cn/models/{model['repo']}/resolve/{model['revision']}/{model['file']}"}],
            "model": {"display_name": model["display_name"], "parameter_count_billions": model["parameter_count_billions"], "min_free_memory_bytes": model["min_memory_gib"] * 1024**3, "recommended_free_memory_bytes": model["recommended_memory_gib"] * 1024**3, "max_context_tokens": model["max_context_tokens"], "default_context_tokens": model["default_context_tokens"], "capability": model["capability"]},
        })
    return artifacts


def llama_cpp_artifact(target: str) -> dict:
    assets = {
        "darwin-arm64": ("llama-b9637-bin-macos-arm64.tar.gz", 10586927, "72a93f3e68c31de3e438d462669aad1fcdb423b995e9c41033cc7d27a9a3ac69", "tar_gz", "llama-b9637/llama-server"),
        "linux-x64": ("llama-b9637-bin-ubuntu-x64.tar.gz", 15512345, "a50ee14f021a9d8e92e30f622f7e3be1318ee1125bb9a9ba8d2025388df48743", "tar_gz", "llama-b9637/llama-server"),
        "windows-x64": ("llama-b9637-bin-win-cpu-x64.zip", 16906751, "f7783c2b8c007f95e710ac40f26a24861a80b603b0b739fc54d7c926a4716c1e", "zip", "llama-b9637/llama-server.exe"),
    }
    name, size, digest, archive_format, entrypoint = assets[target]
    return {"id": f"llama-cpp-{target}", "kind": "llama_cpp", "target": target, "version": "b9637", "size_bytes": size, "sha256": digest, "license_url": "https://github.com/ggml-org/llama.cpp/blob/master/LICENSE", "sources": [{"provider": "mirror", "url": f"https://github.com/ggml-org/llama.cpp/releases/download/b9637/{name}"}], "archive": {"format": archive_format, "entrypoint": entrypoint}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--version",
        help="compatibility override; normally resolved from the exact Git tag or tauri.conf.json",
    )
    parser.add_argument(
        "--public-key-b64",
        default=os.environ.get("TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64", ""),
        help="Ed25519 manifest public key; it is embedded in the release desktop build",
    )
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "release")
    parser.add_argument(
        "--repository",
        default="wuguirongsg/inknote-releases",
        help="public GitHub release-only repository hosting runtime-manifest.json",
    )
    args = parser.parse_args()
    try:
        version = resolve_release_version(args.version)
    except ValueError as error:
        raise SystemExit(str(error)) from error

    if not args.public_key_b64.strip():
        raise SystemExit("--public-key-b64 (or TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64) is required")
    if not os.environ.get("TLB_RUNTIME_MANIFEST_SIGNING_KEY_B64", "").strip():
        raise SystemExit("TLB_RUNTIME_MANIFEST_SIGNING_KEY_B64 is required for the self-contained beta bundle")
    target = host_target()
    bundle, installer_pattern = bundle_kind(target)
    output_dir = args.output_dir / f"v{version}" / target
    output_dir.mkdir(parents=True, exist_ok=True)

    environment = os.environ.copy()
    environment["TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64"] = args.public_key_b64.strip()
    environment["TLB_RUNTIME_MANIFEST_URL"] = (
        f"https://github.com/{args.repository}/releases/download/v{version}/runtime-manifest.json"
    )
    cargo_target_dir = ROOT / ".build" / "tauri" / target
    environment["CARGO_TARGET_DIR"] = str(cargo_target_dir)
    config_path = ROOT / ".build" / "tauri" / f"release-{target}.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps({"version": version}) + "\n", encoding="utf-8")

    run(
        [
            sys.executable,
            "scripts/build-sidecar.py",
            "--version",
            version,
            "--target",
            target,
            "--output-dir",
            str(output_dir / "sidecar-build"),
        ],
        environment,
    )
    sidecar_bundle = output_dir / "sidecar-build" / target / "tlb-sidecar"
    if not (sidecar_bundle / "app" / "main.py").is_file():
        raise RuntimeError(f"sidecar build did not produce {sidecar_bundle}")

    run(
        [
            sys.executable,
            "scripts/build-chromium-runtime.py",
            "--version",
            version,
            "--target",
            target,
            "--output-dir",
            str(output_dir),
        ],
        environment,
    )
    chromium_metadata = json.loads((output_dir / "chromium-metadata.json").read_text(encoding="utf-8"))
    chromium_archive = output_dir / chromium_metadata["file"]
    resources = ROOT / "src-tauri" / "resources" / "runtime"
    resources.mkdir(parents=True, exist_ok=True)
    # 只替换构建产物；保留 Git 跟踪的占位文件，避免每次本机打包污染工作区。
    for pattern in ("tlb-agent-sidecar*", "tlb-chromium-*", "runtime-manifest*"):
        for generated in resources.glob(pattern):
            if generated.is_file():
                generated.unlink()
    sidecar_resources = ROOT / "src-tauri" / "resources" / "sidecar"
    sidecar_resources.mkdir(parents=True, exist_ok=True)
    resolved = sidecar_resources.resolve()
    expected_parent = (ROOT / "src-tauri" / "resources").resolve()
    if expected_parent not in resolved.parents:
        raise RuntimeError(f"refusing to replace sidecar resources outside {expected_parent}")
    for generated in sidecar_resources.iterdir():
        if generated.name == ".gitkeep":
            continue
        if generated.is_dir():
            shutil.rmtree(generated)
        else:
            generated.unlink()
    shutil.copytree(sidecar_bundle, sidecar_resources, dirs_exist_ok=True, symlinks=False)
    shutil.copy2(chromium_archive, resources / chromium_archive.name)
    def digest(path: Path) -> str:
        value = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                value.update(chunk)
        return value.hexdigest()
    artifacts = [{"id": chromium_metadata["id"], "kind": "chromium", "target": target, "version": version, "size_bytes": chromium_archive.stat().st_size, "sha256": digest(chromium_archive), "license_url": "https://playwright.dev/docs/browsers", "sources": [{"provider": "tlb", "url": f"https://github.com/{args.repository}/releases/download/v{version}/{chromium_archive.name}"}], "archive": {"format": chromium_metadata["archive_format"], "entrypoint": chromium_metadata["entrypoint"]}}]
    # UI 构建工具链按需下载：打包锁定、裁剪的 ui/node_modules，绝不进入安装包。
    run(
        [
            sys.executable,
            "scripts/build_ui_toolchain.py",
            "--version",
            version,
            "--target",
            target,
            "--output-dir",
            str(output_dir),
        ],
        environment,
    )
    toolchain_file = output_dir / "ui-toolchain-metadata.json"
    if not toolchain_file.is_file():
        raise RuntimeError(f"UI toolchain build did not produce {toolchain_file}")
    toolchain = json.loads(toolchain_file.read_text(encoding="utf-8"))
    artifacts.append(
        {
            "id": toolchain["id"],
            "kind": "ui_toolchain",
            "target": target,
            "version": toolchain["version"],
            "size_bytes": toolchain["size_bytes"],
            "sha256": toolchain["sha256"],
            "license_url": "https://github.com/nodejs/node/blob/main/LICENSE",
            "sources": [
                {
                    "provider": "tlb",
                    "url": f"https://github.com/{args.repository}/releases/download/v{version}/{toolchain['file']}",
                }
            ],
            "archive": {
                "format": toolchain["archive_format"],
                "entrypoint": toolchain["entrypoint"],
            },
        }
    )
    artifacts.extend([node_artifact(target), llama_cpp_artifact(target), *local_model_artifacts()])
    unsigned = resources / "runtime-manifest.unsigned.json"
    unsigned.write_text(json.dumps({"schema_version": 1, "generated_at": "beta-bundled", "artifacts": artifacts}, indent=2) + "\n", encoding="utf-8")
    run(["cargo", "run", "-p", "tlb-tauri", "--bin", "sign_runtime_manifest", "--quiet", "--", str(unsigned), str(resources / "runtime-manifest.json")], environment)
    unsigned.unlink()

    # The release label intentionally includes a beta prerelease suffix while
    # the repository's development Cargo/package versions remain 0.1.0.
    run(
        ["pnpm", "tauri", "build", "--ignore-version-mismatches", "--config", str(config_path), "--bundles", bundle],
        environment,
    )
    installer = single_file(cargo_target_dir / "release" / "bundle" / bundle, installer_pattern)
    installer_output = output_dir / installer.name
    shutil.copy2(installer, installer_output)

    print(f"target={target}")
    print(f"version={version}")
    print(f"sidecar={sidecar_bundle}")
    print(f"installer={installer_output}")
    print("Copy this entire target directory to the Mac release collection directory.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, RuntimeError) as error:
        raise SystemExit(f"local release build failed: {error}") from error
