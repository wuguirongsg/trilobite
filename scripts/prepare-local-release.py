#!/usr/bin/env python3
"""Create signed runtime-manifest.json and SHA256SUMS on the trusted Mac.

Build hosts copy their per-target directories under --assets-dir. The signing
key stays only on this Mac. This command neither uploads nor publishes; run
publish-github-release.py only after reviewing its output.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
from pathlib import Path

from release_version import resolve_release_version


ROOT = Path(__file__).resolve().parents[1]
TARGETS = ("darwin-arm64", "windows-x64", "linux-x64")
MODEL_CATALOG = ROOT / "scripts" / "local-ai-model-catalog.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def chromium_metadata(assets_dir: Path, target: str) -> tuple[dict, Path]:
    metadata_path = assets_dir / target / "chromium-metadata.json"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        archive = assets_dir / target / metadata["file"]
    except (OSError, KeyError, json.JSONDecodeError) as error:
        raise RuntimeError(f"invalid Chromium metadata for {target}: {error}") from error
    if metadata.get("id") != f"chromium-{target}" or not archive.is_file():
        raise RuntimeError(f"Chromium artifact missing or mismatched for {target}")
    return metadata, archive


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
        "--assets-dir",
        type=Path,
        help="directory containing platform folders; defaults to dist/release/v<resolved-version>",
    )
    parser.add_argument("--repository", default="wuguirongsg/inknote-releases", help="public GitHub release-only repository")
    parser.add_argument("--license-url", default="https://github.com/wuguirongsg/inknote-releases", help="public runtime license/source URL")
    args = parser.parse_args()
    try:
        version = resolve_release_version(args.version)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    assets_dir = args.assets_dir or ROOT / "dist" / "release" / f"v{version}"
    signing_key = os.environ.get("INKNOTE_RUNTIME_MANIFEST_SIGNING_KEY_B64", "").strip()
    public_key = os.environ.get("INKNOTE_RUNTIME_MANIFEST_PUBLIC_KEY_B64", "").strip()
    if not signing_key or not public_key:
        raise SystemExit("INKNOTE_RUNTIME_MANIFEST_SIGNING_KEY_B64 and INKNOTE_RUNTIME_MANIFEST_PUBLIC_KEY_B64 are required")

    tag = f"v{version}"
    artifacts = []
    release_assets: list[Path] = []
    for target in TARGETS:
        artifacts.append(llama_cpp_artifact(target))
        chromium, chromium_path = chromium_metadata(assets_dir, target)
        release_assets.append(chromium_path)
        artifacts.append(
            {
                "id": chromium["id"],
                "kind": "chromium",
                "target": target,
                "version": version,
                "size_bytes": chromium_path.stat().st_size,
                "sha256": sha256(chromium_path),
                "license_url": "https://playwright.dev/docs/browsers",
                "sources": [
                    {
                        "provider": "ink_note",
                        "url": f"https://github.com/{args.repository}/releases/download/{tag}/{chromium_path.name}",
                    }
                ],
                "archive": {
                    "format": chromium["archive_format"],
                    "entrypoint": chromium["entrypoint"],
                },
            }
        )
    artifacts.extend(local_model_artifacts())
    unsigned = {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "artifacts": artifacts,
    }
    unsigned_path = assets_dir / "runtime-manifest.unsigned.json"
    manifest_path = assets_dir / "runtime-manifest.json"
    unsigned_path.write_text(json.dumps(unsigned, indent=2) + "\n", encoding="utf-8")
    environment = os.environ.copy()
    try:
        subprocess.run(
            ["cargo", "run", "-p", "inknote-tauri", "--bin", "sign_runtime_manifest", "--quiet", "--", str(unsigned_path), str(manifest_path)],
            cwd=ROOT,
            env=environment,
            check=True,
        )
    finally:
        unsigned_path.unlink(missing_ok=True)

    checksums_path = assets_dir / "SHA256SUMS.txt"
    release_assets.extend([manifest_path])
    checksums_path.write_text(
        "".join(f"{sha256(path)}  {path.relative_to(assets_dir)}\n" for path in sorted(release_assets)),
        encoding="utf-8",
    )
    print(f"manifest={manifest_path}")
    print(f"checksums={checksums_path}")
    print("Review both files, then upload installers, runtime-manifest.json, and SHA256SUMS.txt as one draft release.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"prepare local release failed: {error}") from error
