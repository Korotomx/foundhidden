"""Compatibility tests for the Jesen_Meme target rename."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "obama.py"


def write_wide_target(path: Path) -> None:
    yy, xx = np.mgrid[0:640, 0:1210]
    arr = np.stack([xx % 256, yy % 256, (xx + yy) % 256], axis=-1)
    Image.fromarray(arr.astype(np.uint8)).save(path)


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
    )


class TargetNamingTest(unittest.TestCase):
    def test_jesen_meme_name_uses_default_crop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "jesen_meme_target.jpg"
            write_wide_target(target)
            result = run_cli(
                "--target", str(target),
                "--bits", "12",
                "--size", "16",
                "--frames", "0",
                "--dry-run",
                "--out", str(tmp / "out"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout.strip())
            self.assertEqual(plan["bits"], 12)
            self.assertEqual(plan["crop"], [570, 0, 1210, 640])

    def test_foundhidden_name_uses_default_crop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "foundhidden_target.jpg"
            write_wide_target(target)
            result = run_cli(
                "--target", str(target),
                "--bits", "12",
                "--size", "16",
                "--frames", "0",
                "--dry-run",
                "--out", str(tmp / "out"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout.strip())
            self.assertEqual(plan["crop"], [570, 0, 1210, 640])

    def test_old_jensen_name_still_uses_default_crop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "jensen_huang_target.jpg"
            write_wide_target(target)
            result = run_cli(
                "--target", str(target),
                "--bits", "12",
                "--size", "16",
                "--frames", "0",
                "--dry-run",
                "--out", str(tmp / "out"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout.strip())
            self.assertEqual(plan["crop"], [570, 0, 1210, 640])

    def test_other_name_uses_center_square_crop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "other.jpg"
            write_wide_target(target)
            result = run_cli(
                "--target", str(target),
                "--bits", "12",
                "--size", "16",
                "--frames", "0",
                "--dry-run",
                "--out", str(tmp / "out"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout.strip())
            self.assertEqual(plan["crop"], [285, 0, 925, 640])


if __name__ == "__main__":
    unittest.main()
