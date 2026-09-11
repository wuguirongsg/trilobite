#!/usr/bin/env python3
"""Build the signed-catalog entry for the managed Node runtime.

Node is pinned in `scripts/node-runtime-catalog.json` with official download
URLs, sizes and SHA-256 values. The runtime is downloaded on demand only when a
UI evolution build is requested; the baseline installer never carries it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NODE_CATALOG = ROOT / "scripts" / "node-runtime-catalog.json"
NODE_DIST_BASE = "https://nodejs.org/dist"
ARCHIVE_FORMATS = ("zip", "tar_gz")


def node_artifact(target: str, catalog_path: Path | None = None) -> dict:
    catalog_file = catalog_path or NODE_CATALOG
    catalog = json.loads(catalog_file.read_text(encoding="utf-8"))
    version = str(catalog["version"])
    license_url = str(catalog["license_url"])
    try:
        entry = catalog["targets"][target]
    except KeyError as error:
        raise RuntimeError(f"node runtime catalog has no {target} entry") from error
    size_bytes = int(entry["size_bytes"])
    digest = str(entry["sha256"])
    if size_bytes <= 0:
        raise RuntimeError(f"node runtime catalog has invalid size for {target}")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise RuntimeError(f"node runtime catalog has invalid SHA-256 for {target}")
    if entry["archive_format"] not in ARCHIVE_FORMATS:
        raise RuntimeError(f"node runtime catalog has invalid archive format for {target}")
    return {
        "id": f"node-{target}",
        "kind": "node",
        "target": target,
        "version": version,
        "size_bytes": size_bytes,
        "sha256": digest,
        "license_url": license_url,
        "sources": [
            {
                "provider": "mirror",
                "url": f"{NODE_DIST_BASE}/{version}/{entry['file']}",
            }
        ],
        "archive": {
            "format": entry["archive_format"],
            "entrypoint": entry["entrypoint"],
        },
    }
