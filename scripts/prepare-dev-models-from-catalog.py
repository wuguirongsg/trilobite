#!/usr/bin/env python3
"""用 local-ai-model-catalog.json 重建本机开发签名清单里的推荐模型。

保留现有 dev 清单中非 model 的 artifact（llama.cpp 运行器、sidecar 等），
把模型换成 catalog 里的条目，再用开发密钥重新签名。仅用于本机开发验证，
产物被 git 忽略，绝不能用于正式发布。
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
TAURI = ROOT / "src-tauri"
DEV_ENV = TAURI / ".runtime-manifest-dev.env"
UNSIGNED = TAURI / ".runtime-manifest-dev.unsigned.json"
SIGNED = TAURI / ".runtime-manifest-dev.json"
CATALOG = ROOT / "scripts" / "local-ai-model-catalog.json"
REQUIRED_KEYS = {
    "id",
    "display_name",
    "parameter_count_billions",
    "min_memory_gib",
    "recommended_memory_gib",
    "max_context_tokens",
    "default_context_tokens",
    "capability",
    "license_url",
    "repo",
    "revision",
    "file",
    "size_bytes",
    "sha256",
}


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
    if {"TLB_RUNTIME_MANIFEST_SIGNING_KEY_B64", "TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64"} <= env.keys():
        return env
    result = subprocess.run(
        ["cargo", "run", "-p", "tlb-tauri", "--bin", "generate_runtime_manifest_key", "--quiet"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    generated: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            generated[key] = value
    required = {"TLB_RUNTIME_MANIFEST_SIGNING_KEY_B64", "TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64"}
    if not required <= generated.keys():
        raise SystemExit("开发密钥生成器未返回完整密钥")
    DEV_ENV.write_text(
        "# 仅供本机开发 catalog 签名；绝不能提交或用于正式发布。\n"
        + "\n".join(f"{key}={generated[key]}" for key in sorted(required))
        + "\n"
    )
    DEV_ENV.chmod(0o600)
    return generated


def model_artifacts() -> list[dict]:
    models = json.loads(CATALOG.read_text(encoding="utf-8"))
    if not isinstance(models, list) or not models:
        raise SystemExit("模型清单必须是非空数组")
    artifacts = []
    for model in models:
        if not REQUIRED_KEYS <= model.keys():
            raise SystemExit(f"模型清单条目字段不全：{model.get('id')}")
        if len(str(model["sha256"])) != 64:
            raise SystemExit(f"模型清单条目 SHA-256 非法：{model['id']}")
        artifacts.append(
            {
                "id": model["id"],
                "kind": "model",
                "target": "any",
                "version": model["revision"],
                "size_bytes": model["size_bytes"],
                "sha256": model["sha256"],
                "license_url": model["license_url"],
                "license_acceptance_required": False,
                "sources": [
                    {
                        "provider": "model_scope",
                        "url": (
                            f"https://modelscope.cn/models/{model['repo']}/resolve/"
                            f"{model['revision']}/{quote(model['file'])}"
                        ),
                    }
                ],
                "model": {
                    "display_name": model["display_name"],
                    "parameter_count_billions": model["parameter_count_billions"],
                    "min_free_memory_bytes": model["min_memory_gib"] * 1024**3,
                    "recommended_free_memory_bytes": model["recommended_memory_gib"] * 1024**3,
                    "max_context_tokens": model["max_context_tokens"],
                    "default_context_tokens": model["default_context_tokens"],
                    "capability": model["capability"],
                },
            }
        )
    return artifacts


def main() -> None:
    if not SIGNED.is_file():
        raise SystemExit(f"找不到现有开发清单：{SIGNED}；请先运行 prepare-dev-local-ai-catalog.py")
    current = json.loads(SIGNED.read_text(encoding="utf-8"))
    kept = [artifact for artifact in current.get("artifacts", []) if artifact.get("kind") != "model"]
    if not kept:
        raise SystemExit("现有开发清单没有任何运行器 artifact，请先准备 llama.cpp 运行器")
    manifest = {
        "schema_version": current.get("schema_version", 1),
        "generated_at": dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "artifacts": kept + model_artifacts(),
    }
    UNSIGNED.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    import os

    env = os.environ.copy()
    env.update(ensure_development_key())
    try:
        subprocess.run(
            [
                "cargo",
                "run",
                "-p",
                "tlb-tauri",
                "--bin",
                "sign_runtime_manifest",
                "--quiet",
                "--",
                str(UNSIGNED),
                str(SIGNED),
            ],
            cwd=ROOT,
            env=env,
            check=True,
        )
    finally:
        UNSIGNED.unlink(missing_ok=True)
    print(f"已重建本机开发清单：{SIGNED}（{len(kept)} 个运行器 + {len(manifest['artifacts']) - len(kept)} 个模型）")


if __name__ == "__main__":
    main()
