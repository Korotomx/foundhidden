"""Tests for the Sinkhorn approximate solver."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from allrgb.approx import solve_approx  # noqa: E402
from allrgb.assign import solve_assignment  # noqa: E402
from allrgb.cache import load_assignment  # noqa: E402
from allrgb.cli import relative_gap  # noqa: E402
from allrgb.colors import make_all_colors  # noqa: E402

CLI = ROOT / "obama.py"


def make_target(size: int) -> np.ndarray:
    yy, xx = np.mgrid[0:size, 0:size]
    return np.stack(
        [xx * (256 // size), yy * (256 // size), ((xx + yy) * 4) % 256],
        axis=-1,
    ).astype(np.uint8)


def target_file(tmp: Path, size: int) -> Path:
    path = tmp / "target.png"
    Image.fromarray(make_target(size)).save(path)
    return path


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
    )


class ApproxSeamTest(unittest.TestCase):
    def test_perfect_matching_and_gap_at_12bit(self) -> None:
        size = 16
        _, colors, _ = make_all_colors(12, size)
        target = make_target(size)
        exact = solve_assignment(colors, target, 0.5)
        approx, info = solve_approx(colors, target, 0.5, use_gpu=True)

        self.assertEqual(sorted(approx.target_to_color.tolist()), list(range(size * size)))
        gap = approx.objective / exact.objective - 1.0
        self.assertLessEqual(gap, 0.02, info)
        self.assertIn(info["backend"], ("gpu", "cpu"))
        self.assertEqual(info["unmatched"], 0)
        self.assertGreaterEqual(info["repaired"], 0)

    def test_greedy_repair_fallback_keeps_perfect_matching(self) -> None:
        size = 8
        colors = np.zeros((size * size, 3), dtype=np.uint8)
        target = make_target(size)
        with mock.patch("allrgb.approx.MAX_EXACT_REPAIR", 0):
            approx, info = solve_approx(
                colors, target, lam=0.0, k=1, use_gpu=False
            )
        self.assertEqual(info["repair_method"], "greedy")
        self.assertEqual(info["unmatched"], 0)
        self.assertEqual(
            sorted(approx.target_to_color.tolist()),
            list(range(size * size)),
        )

    def test_small_grid_clamps_k(self) -> None:
        for size in (2, 4, 5):
            _, colors, _ = make_all_colors(12, size)
            target = make_target(size)
            approx, info = solve_approx(colors, target, 0.5, use_gpu=False)
            self.assertEqual(
                sorted(approx.target_to_color.tolist()),
                list(range(size * size)),
                info,
            )

    def test_cpu_fallback_path(self) -> None:
        size = 16
        _, colors, _ = make_all_colors(12, size)
        target = make_target(size)
        exact = solve_assignment(colors, target, 0.5)
        approx, info = solve_approx(colors, target, 0.5, use_gpu=False)

        self.assertEqual(info["backend"], "cpu")
        self.assertEqual(sorted(approx.target_to_color.tolist()), list(range(size * size)))
        self.assertLessEqual(approx.objective / exact.objective - 1.0, 0.02)


class ApproxCliTest(unittest.TestCase):
    def test_cli_approx_and_report_gap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = target_file(tmp, 16)
            out = tmp / "out"
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--lambda", "0.5",
                "--frames", "0",
                "--solver", "approx",
                "--report-gap",
                "--out", str(out),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["solver"], "approx")
            self.assertIsNone(metrics["greedy_mse"])
            self.assertLessEqual(metrics["objective_gap_percent"], 2.0)
            self.assertTrue((out / "assignment_approx.npz").exists())

            assignment, _ = load_assignment(out / "assignment_approx.npz")
            self.assertEqual(
                sorted(assignment.target_to_color.tolist()),
                list(range(16 * 16)),
            )

    def test_approx_cache_hit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = target_file(tmp, 16)
            out = tmp / "out"
            args = [
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--frames", "0",
                "--solver", "approx",
                "--out", str(out),
            ]
            self.assertEqual(run_cli(*args).returncode, 0)
            second = run_cli(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertTrue(metrics["cache_hit"])
            self.assertEqual(metrics["lap_s"], 0.0)

    def test_relative_gap(self) -> None:
        self.assertEqual(relative_gap(0, 0), 0.0)
        self.assertIsNone(relative_gap(1, 0))
        self.assertEqual(relative_gap(5, 4), 25.0)

    def test_report_gap_cold_estimates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dry = run_cli(
                "--target", str(target_file(Path(tmp), 64)), "--crop", "0,0,64,64",
                "--bits", "12", "--size", "64", "--solver", "approx",
                "--report-gap", "--dry-run", "--out", str(Path(tmp) / "out"),
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            estimate = json.loads(dry.stdout)
            self.assertEqual(estimate["estimated_lap_min"], 0.85)
            self.assertEqual(estimate["estimated_peak_mb"], 568)

    def test_report_gap_solid_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "solid.png"
            Image.new("RGB", (16, 16), "black").save(target)
            out = Path(tmp) / "out"
            args = [
                "--source", str(target), "--target", str(target),
                "--crop", "0,0,16,16", "--bits", "12", "--size", "16",
                "--frames", "0", "--solver", "approx", "--report-gap",
                "--lambda", "0", "--out", str(out),
            ]
            for warm in (False, True):
                dry = run_cli(*args, "--dry-run")
                self.assertEqual(dry.returncode, 0, dry.stderr)
                estimate = json.loads(dry.stdout)
                exact_min = 20.9 * (256 / 4096) ** 3 / 60
                self.assertAlmostEqual(estimate["estimated_lap_min"], exact_min if warm else 0.5)
                self.assertEqual(estimate["estimated_peak_mb"], 301)
                run = run_cli(*args)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertNotIn("Traceback", run.stderr)
                metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
                self.assertEqual(metrics["cache_hit"], warm)
                self.assertEqual(metrics["exact_objective"], 0)
                self.assertEqual(metrics["objective_gap_percent"], 0)

    def test_report_gap_on_cache_hit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = target_file(tmp, 16)
            out = tmp / "out"
            args = [
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--frames", "0",
                "--solver", "approx",
                "--report-gap",
                "--out", str(out),
            ]
            self.assertEqual(run_cli(*args).returncode, 0)
            second = run_cli(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertTrue(metrics["cache_hit"])
            self.assertIsNotNone(metrics["objective_gap_percent"])
            self.assertLessEqual(metrics["objective_gap_percent"], 2.0)


if __name__ == "__main__":
    unittest.main()
