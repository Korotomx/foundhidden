"""CLI tests for Oklab and automatic lambda calibration."""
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


def make_target(path: Path, size: int = 16) -> None:
    yy, xx = np.mgrid[0:size, 0:size]
    arr = np.stack([xx * 16, yy * 16, ((xx + yy) * 8) % 256], axis=-1)
    Image.fromarray(arr.astype(np.uint8)).save(path)


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
    )


def base_args(target: Path, out: Path) -> list[str]:
    return [
        "--target", str(target),
        "--crop", "0,0,16,16",
        "--bits", "12",
        "--size", "16",
        "--frames", "0",
        "--out", str(out),
    ]


class ColorSpaceTest(unittest.TestCase):
    def test_srgb_is_the_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(*base_args(target, out))
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["color_space"], "srgb")
            self.assertEqual(metrics["lambda_mode"], "manual")
            self.assertTrue(np.isfinite(metrics["oklab_error"]))

    def test_oklab_runs_and_reports_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(*base_args(target, out), "--color-space", "oklab")
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["color_space"], "oklab")
            self.assertTrue(np.isfinite(metrics["oklab_error"]))
            self.assertTrue(np.isfinite(metrics["rmse"]))
            self.assertIn("movement_median", metrics)
            self.assertIn("movement_p95", metrics)

    def test_lambda_auto_matches_move_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                *base_args(target, out),
                "--color-space", "oklab",
                "--lambda", "auto",
                "--move-target", "0.05",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["lambda_mode"], "auto")
            self.assertLess(abs(metrics["movement"] - 0.05) / 0.05, 0.02)

    def test_lambda_auto_matches_srgb_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                *base_args(target, out),
                "--color-space", "oklab",
                "--lambda", "auto",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            reference = metrics["reference_movement"]
            self.assertIsNotNone(reference)
            self.assertLess(abs(metrics["movement"] - reference) / reference, 0.02)

    def test_color_space_invalidates_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            first = run_cli(*base_args(target, out))
            self.assertEqual(first.returncode, 0, first.stderr)

            second = run_cli(*base_args(target, out), "--color-space", "oklab")
            self.assertEqual(second.returncode, 0, second.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertFalse(metrics["cache_hit"])
            self.assertIn("color_space", metrics["cache_invalid_reason"])


if __name__ == "__main__":
    unittest.main()
