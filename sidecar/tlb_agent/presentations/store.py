from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from .schema import Draft


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, allow_nan=False)
        temp = file.name
    os.replace(temp, path)


def digest_tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and p != root / "integrity.json"}


class PackageStore:
    def __init__(self, root: Path):
        if not root.is_absolute():
            raise ValueError("absolute data root required")
        self.root = root / "presentations"

    def draft(self, value: Draft, owner: str):
        data = value.model_dump()
        identifier = hashlib.sha256(json.dumps([owner, data], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        path = self.draft_path(identifier)
        path.mkdir(parents=True, exist_ok=True)
        target = path / "source.json"
        if not target.exists():
            atomic_json(target, {"owner": owner, "draft": data})
        return identifier

    def draft_path(self, identifier):
        self.check_id(identifier)
        return self.root / "drafts" / identifier

    @staticmethod
    def check_id(identifier):
        if len(identifier) != 64 or any(c not in "0123456789abcdef" for c in identifier):
            raise ValueError("invalid package identifier")

    def source(self, identifier, owner=None):
        data = json.loads((self.draft_path(identifier) / "source.json").read_text(encoding="utf-8"))
        if owner is not None and data["owner"] != owner:
            raise ValueError("draft owner mismatch")
        expected = hashlib.sha256(json.dumps([data["owner"], data["draft"]], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if expected != identifier:
            raise ValueError("draft integrity failed")
        return Draft.model_validate(data["draft"])

    def package(self, identifier):
        self.check_id(identifier)
        path = self.root / "packages" / identifier
        expected = json.loads((path / "integrity.json").read_text(encoding="utf-8"))
        if expected != digest_tree(path) or hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest() != identifier:
            raise ValueError("presentation package integrity failed")
        return path

    def publish(self, stage):
        hashes = digest_tree(stage)
        identifier = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
        atomic_json(stage / "integrity.json", hashes)
        directory = self.root / "packages" / identifier
        directory.parent.mkdir(parents=True, exist_ok=True)
        if not directory.exists():
            os.replace(stage, directory)
        else:
            self.package(identifier)
            shutil.rmtree(stage)
        return identifier
