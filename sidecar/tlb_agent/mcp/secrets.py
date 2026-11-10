"""MCP 凭据的数据根加密文件存储。

威胁模型（必须如实理解）：
- 目的是让明文密钥不出现在配置、日志、审计与普通文本搜索中，并降低误拷贝、误提交的泄露面。
- 主密钥（密钥环）与密文同在数据根下，因此**不能防御拿到整个数据根的本机攻击者**。
  这是有意的取舍：用户选择「数据根加密文件、管理简单」，不走系统 Keychain。
- 文件权限：密钥环与密文文件在 POSIX 上以 0600 创建；Windows 依赖用户目录的 ACL。

文件布局（均位于 ``data_root()/mcp/``）：
- ``keyring.json``：``{"current": "<kid>", "keys": {"<kid>": "<base64 32 字节密钥>"}}``
- ``secrets.enc.json``：``{"v": 1, "kid": "<kid>", "nonce": "<b64>", "ct": "<b64>"}``
  明文为 ``{"<server_id>": {"<ENV_NAME>": "<value>"}}`` 的 JSON。

轮换（:func:`rotate_master_key`）：生成新 kid 并加入密钥环 → 用新密钥重加密 →
最后才从密钥环删除旧 kid。任一步崩溃，旧密钥仍在密钥环中，数据不丢失。
"""

from __future__ import annotations

import base64
import json
import os
import secrets as _stdlib_secrets
import threading
import uuid
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from tlb_agent.core.paths import data_root

SECRETS_FORMAT_VERSION = 1
_AAD = b"trilobite-mcp-secrets-v1"
_LOCK = threading.RLock()


class SecretStoreError(Exception):
    """凭据存储失败（口令/密钥错误、文件损坏、权限问题等）。错误信息不含明文。"""


def mcp_dir() -> Path:
    return data_root() / "mcp"


def _keyring_path() -> Path:
    return mcp_dir() / "keyring.json"


def _secrets_path() -> Path:
    return mcp_dir() / "secrets.enc.json"


def _write_private(path: Path, text: str) -> None:
    """原子写入并尽量收紧权限到 0600。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp-{uuid.uuid4().hex[:8]}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _load_keyring(create: bool) -> dict[str, Any]:
    path = _keyring_path()
    if not path.exists():
        if not create:
            raise SecretStoreError("密钥环不存在")
        kid = uuid.uuid4().hex[:12]
        ring = {
            "current": kid,
            "keys": {kid: base64.b64encode(_stdlib_secrets.token_bytes(32)).decode("ascii")},
        }
        _write_private(path, json.dumps(ring, ensure_ascii=False, indent=2))
        return ring
    try:
        ring = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(ring, dict) or ring.get("current") not in ring.get("keys", {}):
            raise ValueError("结构不合法")
        return ring
    except (OSError, ValueError) as exc:
        raise SecretStoreError("密钥环文件损坏或不可读") from exc


def _key_bytes(ring: dict[str, Any], kid: str) -> bytes:
    raw = ring["keys"].get(kid)
    if raw is None:
        raise SecretStoreError("密钥环中找不到对应密钥")
    key = base64.b64decode(raw)
    if len(key) != 32:
        raise SecretStoreError("密钥长度不正确")
    return key


def _read_all(ring: dict[str, Any]) -> dict[str, dict[str, str]]:
    path = _secrets_path()
    if not path.exists():
        return {}
    try:
        env = json.loads(path.read_text(encoding="utf-8"))
        if env.get("v") != SECRETS_FORMAT_VERSION:
            raise ValueError("版本不支持")
        aesgcm = AESGCM(_key_bytes(ring, env["kid"]))
        plain = aesgcm.decrypt(
            base64.b64decode(env["nonce"]), base64.b64decode(env["ct"]), _AAD
        )
        data = json.loads(plain.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("明文结构不合法")
        return data
    except InvalidTag as exc:
        raise SecretStoreError("凭据解密失败：密钥环与密文不匹配或文件被篡改") from exc
    except (OSError, ValueError, KeyError) as exc:
        raise SecretStoreError("凭据文件损坏或不可读") from exc


def _write_all(ring: dict[str, Any], data: dict[str, dict[str, str]]) -> None:
    kid = ring["current"]
    nonce = _stdlib_secrets.token_bytes(12)
    ct = AESGCM(_key_bytes(ring, kid)).encrypt(
        nonce, json.dumps(data, ensure_ascii=False).encode("utf-8"), _AAD
    )
    env = {
        "v": SECRETS_FORMAT_VERSION,
        "kid": kid,
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ct": base64.b64encode(ct).decode("ascii"),
    }
    _write_private(_secrets_path(), json.dumps(env))


def set_secret(server_id: str, name: str, value: str) -> None:
    """写入（或覆盖）某服务的一个环境变量密钥。"""
    if not server_id or not name:
        raise SecretStoreError("server_id 与变量名不能为空")
    with _LOCK:
        ring = _load_keyring(create=True)
        data = _read_all(ring)
        data.setdefault(server_id, {})[name] = value
        _write_all(ring, data)


def get_secrets(server_id: str) -> dict[str, str]:
    """读取某服务的全部密钥（仅供子进程启动时注入，调用方不得记录日志）。"""
    with _LOCK:
        if not _secrets_path().exists():
            return {}
        ring = _load_keyring(create=False)
        return dict(_read_all(ring).get(server_id, {}))


def list_secret_names(server_id: str) -> list[str]:
    """只返回变量名，不返回值。"""
    return sorted(get_secrets(server_id).keys())


def delete_secrets(server_id: str) -> int:
    """删除某服务的全部密钥条目，返回删除条数。"""
    with _LOCK:
        if not _secrets_path().exists():
            return 0
        ring = _load_keyring(create=False)
        data = _read_all(ring)
        removed = len(data.pop(server_id, {}))
        if removed:
            _write_all(ring, data)
        return removed


def rotate_master_key() -> str:
    """轮换主密钥：新增 kid → 重加密 → 删除旧 kid。返回新的 kid。"""
    with _LOCK:
        if not _secrets_path().exists():
            ring = _load_keyring(create=True)
            return ring["current"]
        ring = _load_keyring(create=False)
        old_kid = ring["current"]
        data = _read_all(ring)
        new_kid = uuid.uuid4().hex[:12]
        ring["keys"][new_kid] = base64.b64encode(_stdlib_secrets.token_bytes(32)).decode("ascii")
        ring["current"] = new_kid
        # 第一步：写入含新旧两把密钥的密钥环，旧密文仍可解。
        _write_private(_keyring_path(), json.dumps(ring, ensure_ascii=False, indent=2))
        # 第二步：用新密钥重加密。
        _write_all(ring, data)
        # 第三步：确认新密文可解后才移除旧密钥。
        if _read_all(ring) != data:
            raise SecretStoreError("轮换校验失败，旧密钥已保留")
        del ring["keys"][old_kid]
        _write_private(_keyring_path(), json.dumps(ring, ensure_ascii=False, indent=2))
        return new_kid
