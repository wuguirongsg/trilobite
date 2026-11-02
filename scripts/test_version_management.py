#!/usr/bin/env python3
"""Behaviour tests for scripts/version.mjs (the Trilobite version source of truth).

These run the real Node script against a throwaway repository skeleton, so the
sync/check/bump contract is verified without touching the working tree.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "version.mjs"


def _node() -> str:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is required to test scripts/version.mjs")
    return node


class VersionScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        (self.root / "version.json").write_text(
            json.dumps({"architecture": 0, "product": 4, "iteration": 2}), encoding="utf-8"
        )
        (self.root / "package.json").write_text(
            json.dumps({"name": "sas", "version": "0.1.0"}, indent=2) + "\n", encoding="utf-8"
        )
        ui = self.root / "ui"
        ui.mkdir()
        (ui / "package.json").write_text(
            json.dumps({"name": "ui", "version": "0.1.0"}, indent=2) + "\n", encoding="utf-8"
        )
        tauri = self.root / "src-tauri"
        tauri.mkdir()
        (tauri / "tauri.conf.json").write_text(
            json.dumps({"productName": "Trilobite", "version": "0.1.0"}, indent=2) + "\n", encoding="utf-8"
        )
        (tauri / "Cargo.toml").write_text(
            '[package]\nname = "tlb-tauri"\nversion = "0.1.0"\nedition = "2021"\n\n'
            '[dependencies]\nserde = { version = "1" }\n',
            encoding="utf-8",
        )
        sidecar = self.root / "sidecar"
        sidecar.mkdir()
        (sidecar / "pyproject.toml").write_text(
            '[project]\nname = "tlb-agent"\nversion = "0.1.0"\nrequires-python = ">=3.11"\n',
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._temp.cleanup()

    def run_script(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [_node(), str(SCRIPT), *args, "--root", str(self.root)],
            text=True,
            capture_output=True,
            check=False,
        )

    def declared(self, relative: str) -> str:
        return json.loads((self.root / relative).read_text(encoding="utf-8"))["version"]

    def test_check_reports_drift_before_sync(self) -> None:
        result = self.run_script("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ui/package.json", result.stdout)
        self.assertIn("0.1.0 ≠ 0.4.2", result.stdout)

    def test_sync_writes_every_derived_location(self) -> None:
        result = self.run_script("sync")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.declared("package.json"), "0.4.2")
        self.assertEqual(self.declared("ui/package.json"), "0.4.2")
        self.assertEqual(self.declared("src-tauri/tauri.conf.json"), "0.4.2")
        cargo = (self.root / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn('version = "0.4.2"', cargo)
        self.assertIn('serde = { version = "1" }', cargo)
        pyproject = (self.root / "sidecar" / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = "0.4.2"', pyproject)
        generated = (self.root / "ui" / "src" / "generated" / "version.ts").read_text(encoding="utf-8")
        self.assertIn('export const APP_VERSION = "0.4.2";', generated)
        self.assertIn("export const APP_ARCHITECTURE_VERSION = 0;", generated)
        self.assertIn("export const APP_PRODUCT_VERSION = 4;", generated)
        self.assertIn("export const APP_ITERATION_VERSION = 2;", generated)

    def test_sync_is_idempotent_and_check_then_passes(self) -> None:
        self.assertEqual(self.run_script("sync").returncode, 0)
        before = (self.root / "ui" / "src" / "generated" / "version.ts").read_text(encoding="utf-8")
        second = self.run_script("sync")
        self.assertEqual(second.returncode, 0)
        self.assertIn("无需写入", second.stdout)
        self.assertEqual(
            (self.root / "ui" / "src" / "generated" / "version.ts").read_text(encoding="utf-8"), before
        )
        self.assertEqual(self.run_script("check").returncode, 0)

    def test_check_detects_single_location_drift(self) -> None:
        self.assertEqual(self.run_script("sync").returncode, 0)
        path = self.root / "ui" / "package.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["version"] = "0.4.1"
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        result = self.run_script("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ui/package.json", result.stdout)

    def test_bump_iteration_advances_patch_and_syncs(self) -> None:
        self.assertEqual(self.run_script("sync").returncode, 0)
        result = self.run_script("bump")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0.4.2 → 0.4.3", result.stdout)
        self.assertEqual(self.declared("ui/package.json"), "0.4.3")
        self.assertEqual(self.run_script("check").returncode, 0)

    def test_bump_product_resets_iteration(self) -> None:
        self.assertEqual(self.run_script("sync").returncode, 0)
        self.assertEqual(self.run_script("bump", "--product").returncode, 0)
        self.assertEqual(self.declared("package.json"), "0.5.0")

    def test_bump_architecture_resets_lower_parts(self) -> None:
        self.assertEqual(self.run_script("sync").returncode, 0)
        self.assertEqual(self.run_script("bump", "--architecture").returncode, 0)
        self.assertEqual(self.declared("package.json"), "1.0.0")

    def test_bump_to_explicit_version(self) -> None:
        self.assertEqual(self.run_script("sync").returncode, 0)
        self.assertEqual(self.run_script("bump", "--to", "v0.6.3").returncode, 0)
        self.assertEqual(self.declared("src-tauri/tauri.conf.json"), "0.6.3")

    def test_rejects_non_numeric_source(self) -> None:
        (self.root / "version.json").write_text(
            json.dumps({"architecture": "0", "product": 4, "iteration": 2}), encoding="utf-8"
        )
        result = self.run_script("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("非负整数", result.stderr)

    def test_repository_tree_is_consistent(self) -> None:
        result = subprocess.run(
            [_node(), str(SCRIPT), "check"], text=True, capture_output=True, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
