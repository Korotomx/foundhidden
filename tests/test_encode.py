"""Tests for ffmpeg discovery and CLI encoding error handling."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from allrgb.encode import FFmpegNotFoundError, ffmpeg_exe

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "obama.py"


def make_target(path: Path, size: int = 8) -> None:
    image = Image.new("RGB", (size, size))
    pixels = image.load()
    for y in range(size):
        for x in range(size):
            pixels[x, y] = (x * 32 % 256, y * 32 % 256, (x + y) * 16 % 256)
    image.save(path)


def run_cli(
    *args: str, env: dict[str, str] | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
    )


def write_executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


class FFmpegResolutionTest(unittest.TestCase):
    def test_environment_override_wins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "my-ffmpeg.exe"
            write_executable(custom, "#!/bin/sh\n")
            with patch.dict(
                os.environ, {"FOUNDHIDDEN_FFMPEG": str(custom)}, clear=True
            ), patch("allrgb.encode.shutil.which", return_value="/usr/bin/ffmpeg"):
                self.assertEqual(ffmpeg_exe(), str(custom.resolve()))

    def test_relative_override_resolves_to_absolute(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            custom = root / "my-ffmpeg.exe"
            write_executable(custom, "#!/bin/sh\n")
            old_cwd = Path.cwd()
            os.chdir(root)
            try:
                with patch.dict(
                    os.environ, {"FOUNDHIDDEN_FFMPEG": "./my-ffmpeg.exe"}, clear=True
                ), patch(
                    "allrgb.encode.shutil.which", return_value="/usr/bin/ffmpeg"
                ):
                    self.assertEqual(ffmpeg_exe(), str(custom.resolve()))
            finally:
                os.chdir(old_cwd)

    def test_invalid_override_does_not_fall_back(self) -> None:
        with patch.dict(
            os.environ, {"FOUNDHIDDEN_FFMPEG": "/definitely/missing/ffmpeg"}, clear=True
        ), patch("allrgb.encode.shutil.which", return_value="/usr/bin/ffmpeg"):
            with self.assertRaises(FFmpegNotFoundError) as ctx:
                ffmpeg_exe()
        self.assertIn("FOUNDHIDDEN_FFMPEG", str(ctx.exception))

    def test_non_executable_override_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "my-ffmpeg"
            custom.write_text("#!/bin/sh\n", encoding="utf-8")
            custom.chmod(0o644)
            with patch.dict(
                os.environ, {"FOUNDHIDDEN_FFMPEG": str(custom)}, clear=True
            ), patch("allrgb.encode.shutil.which", return_value="/usr/bin/ffmpeg"):
                with self.assertRaises(FFmpegNotFoundError) as ctx:
                    ffmpeg_exe()
        self.assertIn("not executable", str(ctx.exception))

    def test_system_ffmpeg_used_before_bundled(self) -> None:
        expected = str(Path("/usr/bin/ffmpeg").resolve())
        with patch.dict(os.environ, {}, clear=True), patch(
            "allrgb.encode.shutil.which", return_value="/usr/bin/ffmpeg"
        ):
            self.assertEqual(ffmpeg_exe(), expected)

    def test_bundled_ffmpeg_fallback(self) -> None:
        fake = types.ModuleType("imageio_ffmpeg")
        fake.get_ffmpeg_exe = lambda: str(Path(sys.executable))
        expected = str(Path(sys.executable).resolve())
        with patch.dict(os.environ, {}, clear=True), patch(
            "allrgb.encode.shutil.which", return_value=None
        ), patch.dict(sys.modules, {"imageio_ffmpeg": fake}):
            self.assertEqual(ffmpeg_exe(), expected)

    def test_bundled_missing_file_raises(self) -> None:
        fake = types.ModuleType("imageio_ffmpeg")
        fake.get_ffmpeg_exe = lambda: "/definitely/missing/ffmpeg"
        with patch.dict(os.environ, {}, clear=True), patch(
            "allrgb.encode.shutil.which", return_value=None
        ), patch.dict(sys.modules, {"imageio_ffmpeg": fake}):
            with self.assertRaises(FFmpegNotFoundError) as ctx:
                ffmpeg_exe()
        self.assertIn("allrgb-foundhidden[ffmpeg]", str(ctx.exception))

    def test_missing_everything_raises_actionable_error(self) -> None:
        with patch.dict(os.environ, {}, clear=True), patch(
            "allrgb.encode.shutil.which", return_value=None
        ), patch.dict(sys.modules, {"imageio_ffmpeg": None}):
            with self.assertRaises(FFmpegNotFoundError) as ctx:
                ffmpeg_exe()
        message = str(ctx.exception)
        self.assertIn("allrgb-foundhidden[ffmpeg]", message)
        self.assertIn("FOUNDHIDDEN_FFMPEG", message)

    def test_bundled_failure_wraps_error(self) -> None:
        fake = types.ModuleType("imageio_ffmpeg")

        def fail() -> str:
            raise RuntimeError("binary broken")

        fake.get_ffmpeg_exe = fail
        with patch.dict(os.environ, {}, clear=True), patch(
            "allrgb.encode.shutil.which", return_value=None
        ), patch.dict(sys.modules, {"imageio_ffmpeg": fake}):
            with self.assertRaises(FFmpegNotFoundError) as ctx:
                ffmpeg_exe()
        self.assertIn("binary broken", str(ctx.exception))


class CLIFFmpegErrorTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / "target.png"
        make_target(self.target)
        self.out = self.root / "out"
        self.env = os.environ.copy()
        self.env["FOUNDHIDDEN_FFMPEG"] = "/definitely/missing/ffmpeg"

    def args(self, target: Path, out: Path) -> list[str]:
        return [
            "--target", str(target),
            "--crop", "0,0,8,8",
            "--bits", "12",
            "--size", "8",
            "--frames", "1",
            "--fps", "5",
            "--out", str(out),
        ]

    def test_cli_reports_missing_ffmpeg_without_traceback(self) -> None:
        result = run_cli(*self.args(self.target, self.out), env=self.env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("error:", result.stderr)
        self.assertIn("FOUNDHIDDEN_FFMPEG", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse((self.out / "metrics.json").exists())

    def test_relative_override_is_actually_executed(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX shell wrapper")
        real = shutil.which("ffmpeg")
        if real is None:
            self.skipTest("system ffmpeg unavailable")
        wrapper = self.root / "my-ffmpeg"
        marker = self.root / "called.txt"
        write_executable(
            wrapper,
            "#!/bin/sh\n"
            f"echo called >> {shlex.quote(str(marker))}\n"
            f"exec {shlex.quote(real)} \"$@\"\n",
        )
        env = os.environ.copy()
        env["FOUNDHIDDEN_FFMPEG"] = "./my-ffmpeg"
        result = run_cli(*self.args(self.target, self.out), env=env, cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(marker.is_file())
        self.assertTrue((self.out / "foundhidden.mp4").is_file())

    def test_batch_reports_failed_ffmpeg_item(self) -> None:
        batch_dir = self.root / "batch"
        batch_dir.mkdir()
        make_target(batch_dir / "one.png")
        batch_out = self.root / "batch-out"
        result = run_cli(*self.args(batch_dir, batch_out), env=self.env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAILED", result.stdout)
        self.assertIn("error:", result.stderr)
        summary = json.loads((batch_out / "batch.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["ok"], 0)
        self.assertTrue((batch_out / "contact_sheet.png").is_file())


if __name__ == "__main__":
    unittest.main()
