from __future__ import annotations

import hashlib
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from scripts.build_ui_toolchain import ENTRYPOINT, package_ui_toolchain
from scripts.node_runtime_catalog import node_artifact


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class NodeRuntimeCatalogTests(unittest.TestCase):
    def test_builds_artifact_entry_for_native_target(self) -> None:
        artifact = node_artifact("darwin-arm64")
        self.assertEqual(artifact["kind"], "node")
        self.assertEqual(artifact["target"], "darwin-arm64")
        self.assertEqual(len(artifact["sha256"]), 64)
        self.assertGreater(artifact["size_bytes"], 0)
        self.assertTrue(artifact["sources"][0]["url"].startswith("https://nodejs.org/dist/"))
        self.assertEqual(artifact["archive"]["format"], "tar_gz")
        self.assertTrue(artifact["archive"]["entrypoint"].endswith("/bin/node"))

    def test_rejects_tampered_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            catalog = Path(temp) / "node.json"
            catalog.write_text(
                json.dumps(
                    {
                        "version": "v0.0.0",
                        "license_url": "https://example.test/license",
                        "targets": {
                            "darwin-arm64": {
                                "file": "node.tar.gz",
                                "archive_format": "tar_gz",
                                "entrypoint": "node/bin/node",
                                "size_bytes": 1,
                                "sha256": "not-a-hash",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError):
                node_artifact("darwin-arm64", catalog_path=catalog)

    def test_missing_target_is_rejected(self) -> None:
        with self.assertRaises(RuntimeError):
            node_artifact("plan9-x64")


class UiToolchainPackagingTests(unittest.TestCase):
    def _fake_ui_root(self, root: Path) -> Path:
        ui_root = root / "ui"
        vite = ui_root / "node_modules" / "vite" / "bin" / "vite.js"
        vite.parent.mkdir(parents=True)
        vite.write_text("// vite", encoding="utf-8")
        package = ui_root / "node_modules" / "tailwindcss" / "package.json"
        package.parent.mkdir(parents=True)
        package.write_text('{"name": "tailwindcss"}', encoding="utf-8")
        cache_dir = ui_root / "node_modules" / ".cache"
        cache_dir.mkdir(parents=True)
        (cache_dir / "junk.txt").write_text("junk", encoding="utf-8")
        return ui_root

    def test_packages_trimmed_toolchain_with_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ui_root = self._fake_ui_root(root)
            output = root / "out"
            metadata = package_ui_toolchain(ui_root, "darwin-arm64", "0.2.0", output)

            archive = output / metadata["file"]
            self.assertTrue(archive.is_file())
            self.assertEqual(metadata["entrypoint"], ENTRYPOINT)
            self.assertEqual(metadata["sha256"], sha256(archive))
            self.assertEqual(metadata["size_bytes"], archive.stat().st_size)

            with tarfile.open(archive, "r:gz") as handle:
                names = handle.getnames()
            self.assertIn(ENTRYPOINT, names)
            self.assertIn("node_modules/vite/bin/vite.js", names)
            self.assertIn("node_modules/tailwindcss/package.json", names)
            self.assertFalse(any(".cache" in name for name in names))

    def test_missing_node_modules_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ui").mkdir(parents=True)
            with self.assertRaises(SystemExit):
                package_ui_toolchain(root / "ui", "darwin-arm64", "0.2.0", root / "out")


if __name__ == "__main__":
    unittest.main()
