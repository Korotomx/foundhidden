"""Tests for the env-gated progress file used by the web UI."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from allrgb.cli import emit_progress


class ProgressFileTest(unittest.TestCase):
    def tearDown(self) -> None:
        os.environ.pop("JESEN_PROGRESS", None)

    def test_noop_without_env(self) -> None:
        os.environ.pop("JESEN_PROGRESS", None)
        emit_progress("done")
        # Nothing to assert beyond not raising: the CLI must stay unchanged.

    def test_writes_atomic_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "progress.json"
            os.environ["JESEN_PROGRESS"] = str(path)
            emit_progress("assigned", objective=12.5, lap_s=1.25)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["stage"], "assigned")
            self.assertEqual(payload["objective"], 12.5)
            self.assertIn("time", payload)
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_overwrites_previous_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "progress.json"
            os.environ["JESEN_PROGRESS"] = str(path)
            emit_progress("loading")
            emit_progress("rendering", frames=10)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["stage"], "rendering")
            self.assertEqual(payload["frames"], 10)


if __name__ == "__main__":
    unittest.main()
