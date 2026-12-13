"""CLI tests for assignment cache save/load."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from allrgb.cache import load_assignment, validate_assignment
from allrgb.cli import cache_status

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


def base_args(target: Path, out: Path, lam: str = "0.5") -> list[str]:
    return [
        "--target", str(target),
        "--crop", "0,0,16,16",
        "--bits", "12",
        "--size", "16",
        "--lambda", lam,
        "--frames", "0",
        "--out", str(out),
    ]


class AssignmentCacheTest(unittest.TestCase):
    def test_stripped_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "target.png"
            make_target(target)
            out = Path(tmp) / "out"
            args = base_args(target, out)
            first = run_cli(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            path = out / "assignment.npz"
            original, meta = load_assignment(path)
            self.assertIsNone(validate_assignment(path, meta))

            np.savez(path, meta=json.dumps(meta))
            self.assertIn("target_to_color", validate_assignment(path, meta))
            with self.assertRaisesRegex(ValueError, "target_to_color"):
                load_assignment(path)
            cfg = SimpleNamespace(load_assignment=None, no_cache=False)
            hit, candidate, reason = cache_status(cfg, {"size": 16}, path)
            self.assertFalse(hit)
            self.assertEqual(candidate, str(path))
            self.assertRegex(reason, "^invalid cache: .*target_to_color")

            explicit = run_cli(*args, "--load-assignment", str(path))
            self.assertNotEqual(explicit.returncode, 0)
            self.assertIn("target_to_color", explicit.stderr)
            self.assertNotIn("Traceback", explicit.stderr)

            retry = run_cli(*args)
            self.assertEqual(retry.returncode, 0, retry.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertFalse(metrics["cache_hit"])
            self.assertEqual(metrics["cache_invalid_reason"], reason)
            rebuilt, _ = load_assignment(path)
            np.testing.assert_array_equal(rebuilt.final_img, original.final_img)

    def test_invalid_members(self) -> None:
        meta = {"size": 2, "mse": 0, "objective": 0}
        valid = dict(meta=json.dumps(meta), target_to_color=np.arange(4),
                     goal_pos=np.zeros((4, 2)), final_img=np.zeros((2, 2, 3), np.uint8))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "assignment.npz"
            for name, values in {
                "meta": ["[]", "{}", "bad json"],
                "target_to_color": [np.arange(3), np.arange(4.0), [-1, 1, 2, 3],
                                    [0, 1, 2, 4], [0, 1, 1, 3]],
                "goal_pos": [np.zeros((2, 4)), np.full((4, 2), np.nan),
                             np.full((4, 2), 1e100)],
                "final_img": [np.zeros((2, 2), np.uint8), np.zeros((2, 2, 3))],
            }.items():
                for value in values:
                    with self.subTest(name=name, value=value):
                        np.savez(path, **{**valid, name: value})
                        self.assertTrue(validate_assignment(path, meta))
                        with self.assertRaisesRegex(ValueError, name):
                            load_assignment(path)

    def test_raw_zip_members(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "target.png"
            make_target(target)
            out = Path(tmp) / "out"
            args = base_args(target, out)
            first = run_cli(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            path = out / "assignment.npz"
            original, meta = load_assignment(path)
            with zipfile.ZipFile(path) as archive:
                members = {key: archive.read(key) for key in archive.namelist()}
            for name in ("target_to_color", "goal_pos", "final_img", "meta"):
                with self.subTest(name=name):
                    with zipfile.ZipFile(path, "w") as archive:
                        for key, raw in members.items():
                            archive.writestr(key, b"not an npy file" if key == f"{name}.npy" else raw)
                    reason = f"{name} is not an array"
                    self.assertIn(reason, validate_assignment(path, meta))
                    with self.assertRaisesRegex(ValueError, reason):
                        load_assignment(path)
                    explicit = run_cli(*args, "--load-assignment", str(path))
                    self.assertNotEqual(explicit.returncode, 0)
                    self.assertIn(reason, explicit.stderr)
                    self.assertNotIn("Traceback", explicit.stderr)
                    retry = run_cli(*args)
                    self.assertEqual(retry.returncode, 0, retry.stderr)
                    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
                    self.assertFalse(metrics["cache_hit"])
                    self.assertIn(reason, metrics["cache_invalid_reason"])
                    rebuilt, _ = load_assignment(path)
                    np.testing.assert_array_equal(rebuilt.final_img, original.final_img)

    def test_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "assignment.npz"
            arrays = dict(target_to_color=np.arange(1), goal_pos=np.zeros((1, 2)),
                          final_img=np.zeros((1, 1, 3), np.uint8))
            valid = dict(size=1, mse=0.5, objective=1.5, greedy_mse=2.0)
            for name, value in (("mse", np.nan), ("objective", np.nan), ("greedy_mse", np.inf),
                                ("mse", None), ("objective", None)):
                with self.subTest(name=name, value=value):
                    meta = valid.copy()
                    if value is None:
                        del meta[name]
                    else:
                        meta[name] = value
                    np.savez(path, meta=json.dumps(meta), **arrays)
                    self.assertIn(name, validate_assignment(path, meta))
                    with self.assertRaisesRegex(ValueError, name):
                        load_assignment(path)
            for greedy in (None, 2.0):
                np.savez(path, meta=json.dumps(dict(valid, greedy_mse=greedy)), **arrays)
                result, _ = load_assignment(path)
                self.assertEqual((result.mse, result.objective, result.greedy_mse), (0.5, 1.5, greedy))

    def test_reuses_assignment_on_second_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"

            first = run_cli(*base_args(target, out))
            self.assertEqual(first.returncode, 0, first.stderr)
            first_metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertFalse(first_metrics["cache_hit"])
            self.assertTrue((out / "assignment.npz").exists())

            second = run_cli(*base_args(target, out))
            self.assertEqual(second.returncode, 0, second.stderr)
            second_metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertTrue(second_metrics["cache_hit"])
            self.assertEqual(second_metrics["lap_s"], 0.0)
            self.assertAlmostEqual(second_metrics["mse"], first_metrics["mse"], places=6)
            self.assertEqual(second_metrics["final_hash"], first_metrics["final_hash"])

    def test_lambda_change_invalidates_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"

            self.assertEqual(run_cli(*base_args(target, out, "0.5")).returncode, 0)
            second = run_cli(*base_args(target, out, "0.6"))
            self.assertEqual(second.returncode, 0, second.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertFalse(metrics["cache_hit"])
            self.assertIn("lambda", metrics["cache_invalid_reason"])

    def test_no_cache_disables_reading_and_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"

            first = run_cli(*base_args(target, out), "--no-cache")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertFalse((out / "assignment.npz").exists())

            second = run_cli(*base_args(target, out), "--no-cache")
            self.assertEqual(second.returncode, 0, second.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertFalse(metrics["cache_hit"])

    def test_explicit_load_mismatch_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            first_out = tmp / "first"
            self.assertEqual(run_cli(*base_args(target, first_out)).returncode, 0)

            second = run_cli(
                *base_args(target, tmp / "second", "0.6"),
                "--load", str(first_out / "assignment.npz"),
            )
            self.assertNotEqual(second.returncode, 0)
            self.assertIn("assignment cache", (second.stderr + second.stdout).lower())

    def test_dry_run_reports_cache_hit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            self.assertEqual(run_cli(*base_args(target, out)).returncode, 0)

            plan = run_cli(*base_args(target, out), "--dry-run")
            self.assertEqual(plan.returncode, 0, plan.stderr)
            data = json.loads(plan.stdout.strip())
            self.assertTrue(data["cache_hit"])
            self.assertFalse(data["cache_invalid_reason"])

    def test_source_change_invalidates_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            source_a = tmp / "source_a.png"
            source_b = tmp / "source_b.png"
            make_target(source_a)
            Image.fromarray(np.full((16, 16, 3), 128, dtype=np.uint8)).save(source_b)
            out = tmp / "out"
            self.assertEqual(run_cli(*base_args(target, out)).returncode, 0)

            second = run_cli(
                *base_args(target, out), "--source", str(source_b)
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertFalse(metrics["cache_hit"])
            self.assertIn("source", metrics["cache_invalid_reason"])

    def test_save_assignment_on_cache_hit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            custom = tmp / "custom.npz"
            self.assertEqual(run_cli(*base_args(target, out)).returncode, 0)

            second = run_cli(
                *base_args(target, out), "--save-assignment", str(custom)
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertTrue(custom.exists())

    def test_exact_and_approx_caches_do_not_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            self.assertEqual(run_cli(*base_args(target, out)).returncode, 0)
            approx = run_cli(*base_args(target, out), "--solver", "approx")
            self.assertEqual(approx.returncode, 0, approx.stderr)

            final = run_cli(*base_args(target, out))
            self.assertEqual(final.returncode, 0, final.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertTrue(metrics["cache_hit"])

    def test_non_finite_lambda_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            for value in ("nan", "inf"):
                result = run_cli(*base_args(target, tmp / value, value))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("lambda", (result.stderr + result.stdout).lower())


if __name__ == "__main__":
    unittest.main()
