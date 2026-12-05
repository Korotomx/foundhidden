"""End-to-end tests for the allrgb CLI (the only agreed seam)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "obama.py"


def make_target(path: Path, size: int = 16) -> None:
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        for x in range(size):
            px[x, y] = (
                int(255 * x / max(size - 1, 1)),
                int(255 * y / max(size - 1, 1)),
                int(255 * (x + y) / max(2 * (size - 1), 1)),
            )
    draw = ImageDraw.Draw(img)
    draw.ellipse((size // 4, size // 4, 3 * size // 4, 3 * size // 4),
                 fill=(240, 200, 160))
    img.save(path)


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
    )


class StaticPipelineTest(unittest.TestCase):
    def test_generates_static_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--lambda", "0",
                "--frames", "0",
                "--out", str(out),
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            final = out / "final_target.png"
            source = out / "source_all_colors_16.png"
            comparison = out / "comparison.png"
            metrics_path = out / "metrics.json"
            for path in (final, source, comparison, metrics_path):
                self.assertTrue(path.exists(), f"missing {path}")

            with Image.open(final) as img:
                self.assertEqual(img.size, (16, 16))

            metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            self.assertEqual(metrics["n"], 256)
            self.assertEqual(metrics["bits"], 12)
            self.assertEqual(metrics["size"], 16)
            self.assertEqual(metrics["unique_colors"], 256)
            self.assertLess(metrics["mse"], metrics["greedy_mse"])

    def test_non_power_of_two_size(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "20",
                "--frames", "0",
                "--out", str(out),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["n"], 400)

    def test_generates_animation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--lambda", "0",
                "--frames", "8",
                "--fps", "10",
                "--out", str(out),
                "--keep-frames",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            frames = sorted((out / "frames").glob("frame_*.png"))
            self.assertEqual(len(frames), 8)
            for name in ("obama_phase1.mp4", "obama_phase1.gif", "final_target.png"):
                path = out / name
                self.assertTrue(path.exists(), f"missing {name}")
                self.assertGreater(path.stat().st_size, 0, f"empty {name}")
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["frames"], 8)

            frame0 = Image.open(out / "frames" / "frame_0000.png").convert("RGB")
            source = Image.open(out / "source_all_colors_16.png").convert("RGB")
            source = source.resize(frame0.size, Image.NEAREST)
            diff = (
                np.asarray(frame0, dtype=np.float32)
                - np.asarray(source, dtype=np.float32)
            )
            self.assertLess(float(np.mean(diff ** 2)), 500.0)

    def test_single_frame_animation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--frames", "1",
                "--fps", "10",
                "--out", str(out),
                "--keep-frames",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            frames = sorted((out / "frames").glob("frame_*.png"))
            self.assertEqual(len(frames), 1)
            self.assertTrue((out / "obama_phase1.mp4").exists())
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["frames"], 1)

    def test_source_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            source = tmp / "source.png"
            make_target(target)
            make_target(source)
            out = tmp / "out"
            result = run_cli(
                "--target", str(target),
                "--source", str(source),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--frames", "2",
                "--fps", "10",
                "--out", str(out),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((out / "final_target.png").exists())
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["source"], str(source))

    def test_lambda_changes_movement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            movements = []
            for lam, name in (("0", "l0"), ("5", "l5")):
                out = tmp / name
                result = run_cli(
                    "--target", str(target),
                    "--crop", "0,0,16,16",
                    "--bits", "12",
                    "--size", "16",
                    "--lambda", lam,
                    "--frames", "2",
                    "--fps", "10",
                    "--out", str(out),
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
                movements.append(metrics["movement"])
            self.assertLess(movements[1], movements[0])

    def test_14bit_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "14",
                "--size", "128",
                "--dry-run",
                "--out", str(tmp / "out"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout.strip())
            self.assertEqual(plan["available_colors"], 16384)
            self.assertEqual(plan["colors_used"], 16384)
            self.assertFalse(plan["subset"])
            self.assertGreater(plan["cost_matrix_mb"], 2000)

    def test_14bit_subset_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "14",
                "--size", "16",
                "--frames", "0",
                "--out", str(out),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["bits"], 14)
            self.assertEqual(metrics["available_colors"], 16384)
            self.assertTrue(metrics["subset"])

    def test_sparse_solver_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--frames", "0",
                "--solver", "sparse",
                "--out", str(tmp / "out"),
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("sparse", (result.stderr + result.stdout).lower())

    def test_voronoi_kdtree_render(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--frames", "8",
                "--fps", "10",
                "--render", "voronoi",
                "--voronoi-backend", "kdtree",
                "--out", str(out),
                "--keep-frames",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(list((out / "frames").glob("frame_*.png"))), 8)
            self.assertTrue((out / "obama_phase1.mp4").exists())
            self.assertTrue((out / "obama_phase1.gif").exists())
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["render"], "voronoi")
            self.assertEqual(metrics["render_backend"], "kdtree")
            self.assertGreater(metrics["render_ms_per_frame"], 0)

    def test_voronoi_scipy_render(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--frames", "3",
                "--fps", "10",
                "--render", "voronoi",
                "--voronoi-backend", "scipy",
                "--out", str(out),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["render_backend"], "scipy")
            self.assertEqual(metrics["render_backend_used"], "scipy")
            self.assertEqual(metrics["render_fallback"], 0)

    def test_rejects_missing_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            result = run_cli(
                "--target", str(tmp / "nope.png"),
                "--crop", "0,0,16,16",
                "--bits", "12",
                "--size", "16",
                "--out", str(tmp / "out"),
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("target", (result.stderr + result.stdout).lower())

    def test_rejects_bad_crop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            result = run_cli(
                "--target", str(target),
                "--crop", "0,0,99,99",
                "--bits", "12",
                "--size", "16",
                "--out", str(tmp / "out"),
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("crop", (result.stderr + result.stdout).lower())


if __name__ == "__main__":
    unittest.main()
