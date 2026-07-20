#!/usr/bin/env python3
"""Tests for scripts/run_compare.py (local snapshot mode, no ECS)."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
FIX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(SCRIPTS))

from run_compare import ensure_aliases, run_compare  # noqa: E402


class RunCompareLocalTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self._tmpdir.name)
        (self.root / "config").mkdir(parents=True)
        (self.root / "Assets" / "Battle").mkdir(parents=True)

        # Minimal registry: explicit path for fixture file
        registry = {
            "modules": {
                "战斗": {
                    "api_docs_obj": "dummy",
                    "type_constraints_obj": None,
                }
            },
            "module_map": {
                "战斗": {
                    "client_glob": ["Assets/Battle/Proto.cs"],
                    "server_glob": [],
                }
            },
        }
        (self.root / "config" / "wiki-registry.yaml").write_text(
            # keep YAML simple via json dump (valid YAML subset)
            json.dumps(registry, ensure_ascii=False),
            encoding="utf-8",
        )
        shutil.copy(
            FIX / "battle_client.cs",
            self.root / "Assets" / "Battle" / "Proto.cs",
        )
        # Alias file must be auto-included
        central_aliases = ROOT / "config" / "message_aliases.yaml"
        if central_aliases.is_file():
            shutil.copy(central_aliases, self.root / "config" / "message_aliases.yaml")
        else:
            (self.root / "config" / "message_aliases.yaml").write_text(
                "战斗: {}\n", encoding="utf-8"
            )

        self.snapshot = FIX / "battle_snapshot.json"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_local_compare_includes_aliases_and_report(self) -> None:
        result = run_compare(
            module="战斗",
            repo="client",
            repo_root=self.root,
            registry_path=self.root / "config" / "wiki-registry.yaml",
            snapshot_path=self.snapshot,
            no_refresh=True,
            check_glob=True,
            use_ecs_compare=False,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["file_source"], "glob")
        self.assertTrue(result["aliases_included"])
        self.assertIn("config/message_aliases.yaml", result["files"])
        self.assertIn("Assets/Battle/Proto.cs", result["protocol_paths"])
        self.assertTrue(result["defects"] or result["report_md"])
        self.assertIn("extraField", " ".join(result["defects"]) + result["report_md"])

    def test_paths_override_glob(self) -> None:
        result = run_compare(
            module="战斗",
            repo="client",
            repo_root=self.root,
            registry_path=self.root / "config" / "wiki-registry.yaml",
            paths=["Assets/Battle/Proto.cs"],
            snapshot_path=self.snapshot,
            no_refresh=True,
            check_glob=True,
        )
        self.assertEqual(result["file_source"], "paths")
        self.assertTrue(result["aliases_included"])
        self.assertTrue(result["ok"])

    def test_ensure_aliases_fallback_central(self) -> None:
        # Remove game-repo aliases; should fall back to central config
        (self.root / "config" / "message_aliases.yaml").unlink()
        files = ensure_aliases(self.root, {"Assets/Battle/Proto.cs": "class X {}"})
        self.assertIn("config/message_aliases.yaml", files)


if __name__ == "__main__":
    unittest.main()
