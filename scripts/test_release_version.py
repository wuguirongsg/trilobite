from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.release_version import configured_version, normalize_version, resolve_release_version


class ReleaseVersionTests(unittest.TestCase):
    def test_normalizes_optional_v_prefix_and_prerelease(self) -> None:
        self.assertEqual(normalize_version("v0.3.0-beta.2", "test"), "0.3.0-beta.2")

    def test_rejects_non_semver_values(self) -> None:
        with self.assertRaises(ValueError):
            normalize_version("beta-latest", "test")

    def test_explicit_override_has_highest_priority(self) -> None:
        self.assertEqual(resolve_release_version("0.4.0-rc.1"), "0.4.0-rc.1")

    def test_exact_tag_is_used_when_available(self) -> None:
        with patch("scripts.release_version.exact_git_tag", return_value="0.5.0-beta.1"):
            self.assertEqual(resolve_release_version(), "0.5.0-beta.1")

    def test_untagged_build_falls_back_to_tauri_config(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / "src-tauri" / "tauri.conf.json"
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"version": "0.6.0"}), encoding="utf-8")
            with patch("scripts.release_version.exact_git_tag", return_value=None):
                self.assertEqual(resolve_release_version(root=root), "0.6.0")

    def test_untagged_build_prefers_version_source_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "version.json").write_text(
                json.dumps({"architecture": 1, "product": 2, "iteration": 9}), encoding="utf-8"
            )
            config = root / "src-tauri" / "tauri.conf.json"
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"version": "0.6.0"}), encoding="utf-8")
            with patch("scripts.release_version.exact_git_tag", return_value=None):
                self.assertEqual(resolve_release_version(root=root), "1.2.9")

    def test_invalid_version_source_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "version.json").write_text(
                json.dumps({"architecture": 0, "product": "4", "iteration": 2}), encoding="utf-8"
            )
            with patch("scripts.release_version.exact_git_tag", return_value=None):
                with self.assertRaises(ValueError):
                    resolve_release_version(root=root)

    def test_repository_version_source_matches_tauri_config(self) -> None:
        self.assertEqual(configured_version(), resolve_release_version())


if __name__ == "__main__":
    unittest.main()
