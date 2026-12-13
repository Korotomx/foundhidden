"""End-to-end tests for the allrgb CLI (the only agreed seam)."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "obama.py"


class BatchTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        self.args = [
            "--target", str(self.root), "--out", str(self.out),
            "--bits", "12", "--size", "8", "--frames", "0",
        ]

    def summary(self):
        return json.loads((self.out / "batch.json").read_text(encoding="utf-8"))

    def test_success(self):
        for stem in ("a", "b"):
            make_target(self.root / f"{stem}.png")
        result = run_cli(*self.args, "--poster-scale", "2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for stem in ("a", "b"):
            self.assertTrue((self.out / stem / f"final_{stem}.png").is_file())
            self.assertTrue((self.out / stem / "poster.png").is_file())
        self.assertTrue((self.out / "contact_sheet.png").is_file())
        summary = self.summary()
        self.assertEqual((summary["targets"], summary["ok"], summary["failed"]), (2, 2, 0))
        self.assertEqual(len(summary["results"]), 2)
        for record in summary["results"]:
            self.assertTrue(Path(record["metrics"]).is_file())

    def test_continue_after_failure(self):
        (self.root / "a.png").write_bytes(b"corrupt")
        make_target(self.root / "b.png")
        result = run_cli(*self.args)
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot open target image", result.stdout)
        self.assertTrue((self.out / "b" / "final_b.png").is_file())
        self.assertEqual(self.summary()["failed"], 1)
        with Image.open(self.out / "contact_sheet.png") as sheet:
            # Antialiased text may have no fully saturated red pixels.
            red, green, blue = np.asarray(sheet.crop((16, 16, 272, 272))).transpose(2, 0, 1)
            self.assertTrue(np.any((red > 200) & (green < 50) & (blue < 50)))

    def test_dry_run(self):
        make_target(self.root / "a.PNG")
        make_target(self.root / "b.jpg")
        make_target(self.root / ".hidden.png")
        (self.root / "nested").mkdir()
        make_target(self.root / "nested" / "c.png")
        (self.root / "ignore.txt").touch()
        result = run_cli(f"--target={self.root}", f"--out={self.out}", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            f"{self.root / 'a.PNG'} -> {self.out / 'a'}",
            f"{self.root / 'b.jpg'} -> {self.out / 'b'}",
        ])
        self.assertFalse(self.out.exists())

    def test_colliding_stems(self):
        make_target(self.root / "a.png")
        make_target(self.root / "a.jpg")
        result = run_cli(*self.args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in ("a", "a-2"):
            self.assertTrue((self.out / name / "final_a.png").is_file())

    def test_empty_and_shared_assignment(self):
        self.assertEqual(run_cli(*self.args).returncode, 2)
        make_target(self.root / "a.png")
        for flag in ("--load", "--load-assignment", "--save-assignment"):
            result = run_cli(*self.args, flag, "shared.npz")
            self.assertEqual(result.returncode, 2)
            self.assertIn("batch mode", result.stderr)
        self.assertFalse(self.out.exists())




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


class FrameCleanupTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / "target.png"
        make_target(target)
        self.out = target.parent / "out"
        self.frames = self.out / "frames"
        self.frames.mkdir(parents=True)
        self.args = [
            "--target", str(target), "--crop", "0,0,16,16", "--bits", "12",
            "--size", "16", "--lambda", "0", "--frames", "8", "--fps", "10",
            "--out", str(self.out), "--keep-frames",
        ]

    def test_unmanaged_file_refused(self) -> None:
        notes = self.frames / "notes.txt"
        old = self.frames / "frame_0000.png"
        notes.write_bytes(b"notes")
        old.write_bytes(b"old")
        result = run_cli(*self.args)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.frames), result.stderr)
        self.assertEqual(notes.read_bytes(), b"notes")
        self.assertEqual(old.read_bytes(), b"old")
        self.assertEqual(list(self.out.glob(".frames-tmp-*")), [])

    def test_old_frames_replaced(self) -> None:
        (self.frames / "frame_9999.png").write_bytes(b"old")
        result = run_cli(*self.args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            sorted(p.name for p in self.frames.iterdir()),
            [f"frame_{i:04d}.png" for i in range(8)],
        )
        self.assertEqual(list(self.out.glob(".frames-tmp-*")), [])
        self.assertEqual(list(self.out.glob("frames.bak-*")), [])

    def test_publication_failure_restores_old_frames(self) -> None:
        from allrgb.cli import main

        old = self.frames / "frame_0000.png"
        old.write_bytes(b"old")
        replace = os.replace

        def fail_publication(src, dst):
            if Path(src).name.startswith(".frames-tmp-") and Path(dst) == self.frames:
                raise OSError("simulated rename failure")
            return replace(src, dst)

        with patch("allrgb.cli.os.replace", side_effect=fail_publication), \
                patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertNotEqual(main(self.args), 0)
        self.assertIn("failed to publish frames", stderr.getvalue())
        self.assertIn("simulated rename failure", stderr.getvalue())
        self.assertEqual(old.read_bytes(), b"old")
        self.assertEqual(list(self.out.glob(".frames-tmp-*")), [])
        self.assertEqual(list(self.out.glob("frames.bak-*")), [])

    def test_render_failure_preserves_old_frames(self) -> None:
        from allrgb.cli import main

        notes = self.frames / "notes.txt"
        old = self.frames / "frame_0000.png"
        notes.write_bytes(b"notes")
        old.write_bytes(b"old")
        with patch("allrgb.cli.render_frames", side_effect=RuntimeError("render failed")):
            with self.assertRaisesRegex(RuntimeError, "render failed"):
                main(self.args)
        self.assertEqual(notes.read_bytes(), b"notes")
        self.assertEqual(old.read_bytes(), b"old")
        self.assertEqual(list(self.out.glob(".frames-tmp-*")), [])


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
            for name in ("foundhidden.mp4", "foundhidden.gif", "final_target.png"):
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

    def test_animation_loop(self) -> None:
        for count, mode, expected in (
            (4, "pingpong", 6),
            (4, "off", 4),
            (1, "pingpong", 1),
            (2, "pingpong", 2),
        ):
            with self.subTest(count=count, mode=mode), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "target.png"
                make_target(target)
                out = Path(tmp) / "out"
                loop_args = ("--loop", mode) if mode == "pingpong" else ()
                result = run_cli(
                    "--target", str(target), "--crop", "0,0,16,16",
                    "--bits", "12", "--size", "16", "--lambda", "0",
                    "--frames", str(count), "--fps", "10", *loop_args,
                    "--keep-frames", "--out", str(out),
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                frames = sorted((out / "frames").glob("frame_*.png"))
                self.assertEqual(
                    [frame.name for frame in frames],
                    [f"frame_{i:04d}.png" for i in range(expected)],
                )
                if expected == 6:
                    self.assertEqual(frames[4].read_bytes(), frames[2].read_bytes())
                    self.assertEqual(frames[5].read_bytes(), frames[1].read_bytes())
                for name in ("foundhidden.mp4", "foundhidden.gif"):
                    self.assertGreater((out / name).stat().st_size, 0, name)
                metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
                self.assertEqual(metrics["frames"], count)
                self.assertEqual(metrics["loop"], mode)
                self.assertEqual(metrics["output_frames"], expected)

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
            self.assertTrue((out / "foundhidden.mp4").exists())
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
            self.assertTrue((out / "foundhidden.mp4").exists())
            self.assertTrue((out / "foundhidden.gif").exists())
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
