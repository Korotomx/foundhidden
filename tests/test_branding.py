"""Compatibility tests for the FoundHidden rebrand and data migration."""
from __future__ import annotations

import importlib.metadata
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from allrgb.cli import emit_progress
from allrgb.web.jobs import migrate_legacy_runs
from allrgb.web.server import create_app, default_data_dir


class DistributionTest(unittest.TestCase):
    def test_distribution_name_and_version(self) -> None:
        self.assertEqual(importlib.metadata.version("allrgb-foundhidden"), "3.0.0")

    def test_console_scripts_include_new_and_legacy_names(self) -> None:
        scripts = {
            entry.name: entry.value
            for entry in importlib.metadata.entry_points().select(
                group="console_scripts"
            )
        }
        expected = {
            "foundhidden": "allrgb.cli:entry",
            "foundhidden-web": "allrgb.web.server:entry",
            "jesen": "allrgb.cli:entry",
            "jesen-web": "allrgb.web.server:entry",
            "obama": "allrgb.cli:entry",
        }
        for name, value in expected.items():
            self.assertEqual(scripts.get(name), value, name)


class ProgressEnvTest(unittest.TestCase):
    def tearDown(self) -> None:
        for name in ("FOUNDHIDDEN_PROGRESS", "JESEN_PROGRESS"):
            os.environ.pop(name, None)

    def test_new_progress_env_wins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            new_path = Path(tmp) / "new.json"
            old_path = Path(tmp) / "old.json"
            with mock.patch.dict(
                os.environ,
                {
                    "FOUNDHIDDEN_PROGRESS": str(new_path),
                    "JESEN_PROGRESS": str(old_path),
                },
                clear=False,
            ):
                emit_progress("done")
            self.assertTrue(new_path.is_file())
            self.assertFalse(old_path.exists())

    def test_legacy_progress_env_still_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "progress.json"
            os.environ.pop("FOUNDHIDDEN_PROGRESS", None)
            with mock.patch.dict(
                os.environ, {"JESEN_PROGRESS": str(path)}, clear=False
            ):
                emit_progress("done")
            self.assertTrue(path.is_file())
            self.assertEqual(json.loads(path.read_text())["stage"], "done")


class DataDirTest(unittest.TestCase):
    def test_new_env_wins(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "FOUNDHIDDEN_WEB_DATA": "/tmp/foundhidden",
                "JESEN_WEB_DATA": "/tmp/jesen",
            },
            clear=False,
        ):
            self.assertEqual(default_data_dir(), Path("/tmp/foundhidden"))

    def test_legacy_env_falls_back(self) -> None:
        os.environ.pop("FOUNDHIDDEN_WEB_DATA", None)
        with mock.patch.dict(
            os.environ, {"JESEN_WEB_DATA": "/tmp/jesen"}, clear=False
        ):
            self.assertEqual(default_data_dir(), Path("/tmp/jesen"))

    def test_default_uses_foundhidden_directory(self) -> None:
        os.environ.pop("FOUNDHIDDEN_WEB_DATA", None)
        os.environ.pop("JESEN_WEB_DATA", None)
        with mock.patch("pathlib.Path.home", return_value=Path("/home/tester")):
            self.assertEqual(default_data_dir(), Path("/home/tester/.foundhidden"))


class MigrationTest(unittest.TestCase):
    def _create_sentinel(self, new: Path) -> Path:
        sentinel = new / "runs" / "abc.migrating" / "sentinel.txt"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_text("keep", encoding="utf-8")
        return sentinel

    def test_copies_runs_without_deleting_the_old_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old"
            new = root / "new"
            run = old / "runs" / "abc"
            run.mkdir(parents=True)
            (run / "meta.json").write_text(json.dumps({"id": "abc"}), encoding="utf-8")
            sentinel = self._create_sentinel(new)

            report = migrate_legacy_runs(new, old)

            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
            self.assertEqual(list((new / "runs").glob("*.migrating-*")), [])
            self.assertEqual(report["copied_runs"], 1)
            self.assertTrue((new / "runs" / "abc" / "meta.json").is_file())
            self.assertTrue((old / "runs" / "abc" / "meta.json").is_file())
            self.assertTrue((new / "migration.json").is_file())

    def test_second_migration_is_a_no_op(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old"
            new = root / "new"
            run = old / "runs" / "abc"
            run.mkdir(parents=True)
            (run / "meta.json").write_text("{}", encoding="utf-8")

            migrate_legacy_runs(new, old)
            second = migrate_legacy_runs(new, old)

            self.assertTrue(second.get("skipped"))
            self.assertEqual(second["copied_runs"], 0)

    def test_partial_copy_is_not_marked_complete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old"
            new = root / "new"
            run = old / "runs" / "abc"
            run.mkdir(parents=True)
            (run / "meta.json").write_text("{}", encoding="utf-8")

            sentinel = self._create_sentinel(new)

            def half_copy(source: Path, target: str, *, dirs_exist_ok: bool) -> None:
                self.assertTrue(dirs_exist_ok)
                self.assertEqual(Path(target).parent, new / "runs")
                self.assertTrue(Path(target).name.startswith("abc.migrating-"))
                (Path(target) / "partial").write_text("x", encoding="utf-8")
                raise OSError("disk full")

            with mock.patch(
                "allrgb.web.jobs.shutil.copytree", side_effect=half_copy
            ):
                report = migrate_legacy_runs(new, old)
            self.assertEqual(report["errors"], ["abc: disk full"])
            self.assertEqual(report["copied_runs"], 0)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
            self.assertEqual(list((new / "runs").glob("*.migrating-*")), [])
            self.assertFalse((new / "runs" / "abc").exists())
            self.assertFalse((new / "migration.json").exists())

            repaired = migrate_legacy_runs(new, old)
            self.assertEqual(repaired["errors"], [])
            self.assertEqual(repaired["copied_runs"], 1)
            self.assertTrue((new / "runs" / "abc" / "meta.json").is_file())
            self.assertTrue((new / "migration.json").is_file())

    def test_existing_run_is_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old"
            new = root / "new"
            old_run = old / "runs" / "abc"
            new_run = new / "runs" / "abc"
            old_run.mkdir(parents=True)
            new_run.mkdir(parents=True)
            (old_run / "meta.json").write_text('{"source": "old"}', encoding="utf-8")
            (new_run / "meta.json").write_text('{"source": "new"}', encoding="utf-8")

            report = migrate_legacy_runs(new, old)

            self.assertEqual(report["skipped_runs"], 1)
            self.assertEqual(
                json.loads((new_run / "meta.json").read_text())["source"], "new"
            )

    def test_missing_legacy_directory_is_not_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = migrate_legacy_runs(root / "new", root / "missing")
            self.assertFalse(report["legacy_found"])
            self.assertEqual(report["errors"], [])


class CreateAppMigrationTest(unittest.TestCase):
    def test_default_startup_migrates_old_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old"
            new = root / "new"
            run = old / "runs" / "abc"
            run.mkdir(parents=True)
            (run / "meta.json").write_text(
                json.dumps({"id": "abc", "status": "done"}), encoding="utf-8"
            )
            with mock.patch.dict(
                os.environ,
                {
                    "FOUNDHIDDEN_WEB_DATA": str(new),
                    "JESEN_WEB_DATA": str(old),
                },
                clear=False,
            ):
                app = create_app(token="test-token")
                manager = app.config["JESEN_MANAGER"]
                self.addCleanup(manager.shutdown)
                self.assertEqual(manager.migration["copied_runs"], 1)
                self.assertTrue((new / "runs" / "abc" / "meta.json").is_file())


if __name__ == "__main__":
    unittest.main()
