#!/usr/bin/env python3
"""Prepare a locally signed, ignored catalog for testing managed llama.cpp.

Use local-file mode after an independent file review, or official-metadata mode
to pin a GitHub release asset and a ModelScope revision without pre-downloading
large files. Both modes sign the result with a development-only Ed25519 key.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import stat
import subprocess
import re
from pathlib import Path
from urllib.parse import quote, urlparse
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
TAURI = ROOT / "src-tauri"
DEV_ENV = TAURI / ".runtime-manifest-dev.env"
UNSIGNED = TAURI / ".runtime-manifest-dev.unsigned.json"
SIGNED = TAURI / ".runtime-manifest-dev.json"
PROVIDERS = {"ink_note", "hugging_face", "model_scope", "mirror"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def https_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise argparse.ArgumentTypeError("下载和许可证 URL 必须是 HTTPS URL")
    return value


def parse_source(value: str) -> dict[str, str]:
    try:
        provider, url = value.split("=", 1)
    except ValueError as error:
        raise argparse.ArgumentTypeError("source 必须是 PROVIDER=https://... 格式") from error
    if provider not in PROVIDERS:
        raise argparse.ArgumentTypeError(f"不支持的 provider：{provider}")
    return {"provider": provider, "url": https_url(url)}


def read_dev_env() -> dict[str, str]:
    if not DEV_ENV.is_file():
        return {}
    result: dict[str, str] = {}
    for line in DEV_ENV.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            result[key.strip()] = value.strip()
    return result


def ensure_development_key() -> dict[str, str]:
    env = read_dev_env()
    if {"INKNOTE_RUNTIME_MANIFEST_SIGNING_KEY_B64", "INKNOTE_RUNTIME_MANIFEST_PUBLIC_KEY_B64"} <= env.keys():
        return env
    result = subprocess.run(
        ["cargo", "run", "-p", "inknote-tauri", "--bin", "generate_runtime_manifest_key", "--quiet"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    generated = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            generated[key] = value
    required = {"INKNOTE_RUNTIME_MANIFEST_SIGNING_KEY_B64", "INKNOTE_RUNTIME_MANIFEST_PUBLIC_KEY_B64"}
    if not required <= generated.keys():
        raise RuntimeError("开发密钥生成器未返回完整密钥")
    DEV_ENV.write_text(
        "# 仅供本机开发 catalog 签名；绝不能提交或用于正式发布。\n"
        + "\n".join(f"{key}={generated[key]}" for key in sorted(required))
        + "\n"
    )
    DEV_ENV.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return generated


def artifact(
    artifact_id: str,
    kind: str,
    version: str,
    target: str,
    local_file: Path,
    license_url: str,
    sources: list[dict[str, str]],
) -> dict[str, object]:
    if not local_file.is_file():
        raise RuntimeError(f"找不到已审核的本地文件：{local_file}")
    return {
        "id": artifact_id,
        "kind": kind,
        "target": target,
        "version": version,
        "size_bytes": local_file.stat().st_size,
        "sha256": sha256(local_file),
        "license_url": license_url,
        "sources": sources,
    }


def official_artifact(
    artifact_id: str,
    kind: str,
    version: str,
    target: str,
    size_bytes: int,
    digest: str,
    license_url: str,
    sources: list[dict[str, str]],
) -> dict[str, object]:
    if size_bytes <= 0 or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise RuntimeError(f"官方 metadata 缺少 {artifact_id} 的大小或 SHA-256")
    return {
        "id": artifact_id,
        "kind": kind,
        "target": target,
        "version": version,
        "size_bytes": size_bytes,
        "sha256": digest,
        "license_url": license_url,
        "sources": sources,
    }


def get_json(url: str) -> dict[str, object]:
    try:
        with urlopen(url, timeout=30) as response:  # nosec B310: caller constructs HTTPS URLs only
            return json.load(response)
    except OSError as error:
        raise RuntimeError(f"读取官方 metadata 失败：{error}") from error


def official_metadata_artifacts(args: argparse.Namespace) -> tuple[dict[str, object], dict[str, object]]:
    release = get_json(f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{quote(args.runtime_github_release)}")
    asset_name = f"llama-{args.runtime_github_release}-bin-macos-arm64.tar.gz"
    asset = next((item for item in release.get("assets", []) if item.get("name") == asset_name), None)
    if not asset:
        raise RuntimeError(f"GitHub release 中未找到 {asset_name}")
    digest = str(asset.get("digest", "")).removeprefix("sha256:")
    runtime = official_artifact(
        "llama-cpp-darwin-arm64",
        "llama_cpp",
        args.runtime_github_release,
        "darwin-arm64",
        int(asset.get("size", 0)),
        digest,
        args.runtime_license,
        [{"provider": "mirror", "url": https_url(str(asset["browser_download_url"]))}],
    )
    runtime["archive"] = {
        "format": "tar_gz",
        "entrypoint": f"llama-{args.runtime_github_release}/llama-server",
    }

    repo = quote(args.model_modelscope_repo, safe="/")
    revision = quote(args.model_modelscope_revision)
    listing = get_json(f"https://modelscope.cn/api/v1/models/{repo}/repo/files?Revision={revision}&Root=")
    files = listing.get("Data", {}).get("Files", [])
    model_file = next((item for item in files if item.get("Path") == args.model_modelscope_file), None)
    if not model_file:
        raise RuntimeError(f"魔搭 revision 中未找到 {args.model_modelscope_file}")
    model = official_artifact(
        args.model_id,
        "model",
        args.model_modelscope_revision,
        "any",
        int(model_file.get("Size", 0)),
        str(model_file.get("Sha256", "")),
        args.model_license,
        [{
            "provider": "model_scope",
            "url": f"https://modelscope.cn/models/{repo}/resolve/{revision}/{quote(args.model_modelscope_file)}",
        }],
    )
    return runtime, model


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-file", type=Path)
    parser.add_argument("--runtime-source", type=parse_source)
    parser.add_argument("--runtime-version")
    parser.add_argument("--runtime-format", choices=["zip", "tar_gz"])
    parser.add_argument("--runtime-entrypoint", help="归档内 llama-server 相对路径")
    parser.add_argument("--runtime-license", type=https_url, required=True)
    parser.add_argument("--model-file", type=Path)
    parser.add_argument("--model-source", type=parse_source, action="append")
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--model-version", required=True)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--model-license", type=https_url, required=True)
    parser.add_argument("--parameter-billions", type=int, required=True)
    parser.add_argument("--min-memory-gib", type=int, required=True)
    parser.add_argument("--recommended-memory-gib", type=int, required=True)
    parser.add_argument("--context-tokens", type=int, default=4096)
    parser.add_argument("--capability", choices=["light", "agent_basic", "agent_full"], default="light")
    parser.add_argument("--runtime-github-release", help="官方 llama.cpp GitHub release tag，例如 b9637")
    parser.add_argument("--model-modelscope-repo", help="魔搭 repo，例如 unsloth/Qwen3-4B-GGUF")
    parser.add_argument("--model-modelscope-revision", help="固定魔搭 commit revision")
    parser.add_argument("--model-modelscope-file", help="单个 GGUF 文件名")
    args = parser.parse_args()

    if not re.fullmatch(r"[a-z0-9_-]+", args.model_id):
        raise SystemExit("model-id 必须是小写字母/数字/连字符/下划线")
    if args.recommended_memory_gib < args.min_memory_gib:
        raise SystemExit("recommended-memory-gib 不能小于 min-memory-gib")

    metadata_mode = any((args.runtime_github_release, args.model_modelscope_repo, args.model_modelscope_revision, args.model_modelscope_file))
    if metadata_mode:
        if not all((args.runtime_github_release, args.model_modelscope_repo, args.model_modelscope_revision, args.model_modelscope_file)):
            raise SystemExit("官方 metadata 模式需要 runtime-github-release 与全部 model-modelscope 参数")
        runtime, model = official_metadata_artifacts(args)
    else:
        if not all((args.runtime_file, args.runtime_source, args.runtime_version, args.runtime_format, args.runtime_entrypoint, args.model_file, args.model_source, args.model_version)):
            raise SystemExit("本地文件模式缺少 runtime 或 model 参数")
        runtime = artifact(
            "llama-cpp-darwin-arm64", "llama_cpp", args.runtime_version, "darwin-arm64",
            args.runtime_file, args.runtime_license, [args.runtime_source],
        )
        runtime["archive"] = {"format": args.runtime_format, "entrypoint": args.runtime_entrypoint}
        model = artifact(
            args.model_id, "model", args.model_version, "any", args.model_file,
            args.model_license, args.model_source,
        )
    gib = 1024**3
    model["model"] = {
        "display_name": args.model_name,
        "parameter_count_billions": args.parameter_billions,
        "min_free_memory_bytes": args.min_memory_gib * gib,
        "recommended_free_memory_bytes": args.recommended_memory_gib * gib,
        "max_context_tokens": args.context_tokens,
        "default_context_tokens": args.context_tokens,
        "capability": args.capability,
    }
    manifest = {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "artifacts": [runtime, model],
    }
    UNSIGNED.write_text(json.dumps(manifest, indent=2) + "\n")

    env = os.environ.copy()
    env.update(ensure_development_key())
    try:
        subprocess.run(
            ["cargo", "run", "-p", "inknote-tauri", "--bin", "sign_runtime_manifest", "--quiet", "--", str(UNSIGNED), str(SIGNED)],
            cwd=ROOT,
            env=env,
            check=True,
        )
    finally:
        UNSIGNED.unlink(missing_ok=True)
    print(f"已生成本机开发签名 catalog：{SIGNED}")
    print("请重新启动 `pnpm dev`，设置 → 本地运行时将加载该 catalog。")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"准备开发 catalog 失败：{error}") from error
