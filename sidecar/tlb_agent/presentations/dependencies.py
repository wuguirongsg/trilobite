"""Fetch immutable public-registry assets; never install into a user project."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
from urllib.parse import quote, urlsplit

import httpx

from .schema import Dependency, relative_path

MAX_DOWNLOAD = 64 * 1024 * 1024
MAX_UNPACKED = 256 * 1024 * 1024


def registry_url(url: str):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname != "registry.npmjs.org"
            or parsed.port not in {None, 443} or parsed.username or parsed.password or parsed.fragment):
        raise ValueError("public npm registry URL required")
    return url


async def download(url: str, *, limit=MAX_DOWNLOAD) -> bytes:
    registry_url(url)
    async with httpx.AsyncClient(timeout=45, follow_redirects=False, trust_env=False) as client:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > limit:
                    raise ValueError("dependency download size limit")
            return bytes(data)


def unpack(raw: bytes, destination: Path, *, selected: set[str] | None = None):
    """Validate every member, including unselected ones; never extract links."""
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        members = archive.getmembers()
        if len(members) > 20000 or sum(m.size for m in members) > MAX_UNPACKED:
            raise ValueError("dependency archive size limit")
        found = set()
        for member in members:
            name = member.name.removeprefix("package/").rstrip("/")
            if not name and member.isdir():
                continue
            relative_path(name)
            if not (member.isfile() or member.isdir()):
                raise ValueError("dependency archive links/devices forbidden")
            if not member.isfile() or (selected is not None and name not in selected):
                continue
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
            found.add(name)
        if selected is not None and selected - found:
            raise ValueError("declared dependency assets missing")


class DependencyCache:
    def __init__(self, root: Path):
        self.root = root

    async def acquire(self, dependency: Dependency) -> tuple[Path, dict]:
        key = hashlib.sha256(f"{dependency.package}@{dependency.version}".encode()).hexdigest()
        directory = self.root / key
        receipt_file = directory / "receipt.json"
        if receipt_file.exists():
            receipt = json.loads(receipt_file.read_text(encoding="utf-8"))
            if all((directory / "files" / path).is_file()
                   and hashlib.sha256((directory / "files" / path).read_bytes()).hexdigest() == digest
                   for path, digest in receipt["files"].items()):
                if set(dependency.assets) <= receipt["files"].keys():
                    return directory / "files", receipt
            else:
                raise ValueError("dependency cache integrity failed")
        metadata = json.loads(await download(
            f"https://registry.npmjs.org/{quote(dependency.package, safe='@')}/{dependency.version}", limit=4 * 1024 * 1024))
        if metadata.get("name") != dependency.package or metadata.get("version") != dependency.version:
            raise ValueError("dependency identity mismatch")
        dist = metadata["dist"]
        raw = await download(registry_url(dist["tarball"]))
        algorithm, expected = dist["integrity"].split("-", 1)
        if algorithm != "sha512" or base64.b64encode(hashlib.sha512(raw).digest()).decode() != expected:
            raise ValueError("dependency integrity mismatch")
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.root) as scratch:
            stage = Path(scratch)
            # Browser distributions must explicitly list their resource closure.
            # Full archives are used only in the separate bundle working directory.
            wanted = set(dependency.assets) | {"package.json"}
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
                wanted |= {m.name.removeprefix("package/") for m in archive.getmembers()
                           if m.isfile() and "/" not in m.name.removeprefix("package/")
                           and m.name.rsplit("/", 1)[-1].lower().startswith(("license", "copying", "copyright"))}
            unpack(raw, stage / "files", selected=wanted)
            hashes = {str(p.relative_to(stage / "files")): hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in (stage / "files").rglob("*") if p.is_file()}
            receipt = {"package": dependency.package, "version": dependency.version,
                       "integrity": dist["integrity"], "tarball": dist["tarball"], "files": hashes}
            (stage / "receipt.json").write_text(json.dumps(receipt))
            if directory.exists():
                shutil.rmtree(directory)
            os.replace(stage, directory)
        return directory / "files", receipt
