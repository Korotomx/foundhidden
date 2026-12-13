"""CLI tests for parallel rendering, supersampling, and MP4 options."""
from __future__ import annotations

import json
import shutil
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
        "--frames", "4",
        "--fps", "10",
        "--out", str(out),
    ]


class PosterExportTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / "target.png"
        make_target(target)
        self.out = target.parent / "out"
        self.args = [
            "--target", str(target), "--crop", "0,0,16,16", "--size", "8",
            "--frames", "0", "--out", str(self.out),
        ]

    def test_poster_repeats_native_pixels(self) -> None:
        result = run_cli(*self.args, "--poster-scale", "4")
        self.assertEqual(result.returncode, 0, result.stderr)
        with Image.open(self.out / "final_target.png") as native:
            self.assertEqual(native.size, (8, 8))
            expected = np.asarray(native).repeat(4, axis=0).repeat(4, axis=1)
        with Image.open(self.out / "poster.png") as poster:
            self.assertEqual(poster.size, (32, 32))
            np.testing.assert_array_equal(np.asarray(poster), expected)

    def test_no_poster_by_default(self) -> None:
        result = run_cli(*self.args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.out / "poster.png").exists())

    def test_invalid_poster_scale(self) -> None:
        for scale in ("0", "-1", "65"):
            with self.subTest(scale=scale):
                result = run_cli(*self.args, "--poster-scale", scale)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--poster-scale must be between 1 and 64", result.stderr)


class OutputQualityTest(unittest.TestCase):
    def test_supersample_keeps_canvas_size(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                *base_args(target, out),
                "--render", "voronoi",
                "--voronoi-backend", "kdtree",
                "--supersample", "2",
                "--keep-frames",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["supersample"], 2)
            self.assertFalse(metrics["render_supersample_ignored"])
            self.assertEqual(metrics["render_workers"], -1)
            frames = sorted((out / "frames").glob("frame_*.png"))
            self.assertEqual(len(frames), 4)
            with Image.open(frames[1]) as img:
                self.assertEqual(img.size, (512, 512))

    def test_scipy_ignores_supersample_with_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                *base_args(target, out),
                "--render", "voronoi",
                "--voronoi-backend", "scipy",
                "--supersample", "2",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertTrue(metrics["render_supersample_ignored"])
            self.assertIn("supersample", result.stderr.lower())

    def test_yuv444p_and_60fps(self) -> None:
        if shutil.which("ffprobe") is None:
            self.skipTest("ffprobe unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                *base_args(target, out),
                "--fps", "60",
                "--pix-fmt", "yuv444p",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["fps"], 60)
            self.assertEqual(metrics["pix_fmt"], "yuv444p")

            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=pix_fmt,r_frame_rate",
                    "-of", "json", str(out / "foundhidden.mp4"),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            stream = json.loads(probe.stdout)["streams"][0]
            self.assertEqual(stream["pix_fmt"], "yuv444p")
            self.assertEqual(stream["r_frame_rate"], "60/1")

    def test_defaults_keep_420_and_30fps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            make_target(target)
            out = tmp / "out"
            result = run_cli(
                *base_args(target, out),
                "--fps", "30",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["pix_fmt"], "yuv420p")
            self.assertEqual(metrics["supersample"], 1)


if __name__ == "__main__":
    unittest.main()
