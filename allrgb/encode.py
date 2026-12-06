"""Encode rendered frames into MP4 and GIF."""
from __future__ import annotations

import subprocess
from pathlib import Path


def encode_mp4(
    frames_dir: Path,
    out_path: Path,
    fps: int,
    pix_fmt: str = "yuv420p",
) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-framerate", str(fps),
            "-i", str(frames_dir / "frame_%04d.png"),
            "-c:v", "libx264", "-pix_fmt", pix_fmt, "-crf", "20",
            "-movflags", "+faststart",
            str(out_path),
        ],
        check=True,
    )


def encode_gif(frames_dir: Path, out_path: Path, fps: int) -> None:
    # The MP4 keeps the requested fps; the GIF is a lighter preview.
    gif_fps = min(fps, 15)
    vf = (
        f"fps={gif_fps},scale=384:-1:flags=lanczos,"
        "split[s0][s1];[s0]palettegen=stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=3"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-framerate", str(fps),
            "-i", str(frames_dir / "frame_%04d.png"),
            "-vf", vf, "-loop", "0",
            str(out_path),
        ],
        check=True,
    )
