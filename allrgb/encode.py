"""Encode rendered frames into MP4 and GIF."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


class FFmpegNotFoundError(RuntimeError):
    """Raised when no usable ffmpeg executable can be found."""


def _missing_message() -> str:
    return (
        "ffmpeg was not found. Install ffmpeg, install the optional bundled "
        "encoder with `pip install 'allrgb-foundhidden[ffmpeg]'`, or set "
        "FOUNDHIDDEN_FFMPEG to an ffmpeg executable."
    )


_WINDOWS_EXECUTABLE_SUFFIXES = {".exe", ".com", ".bat", ".cmd"}


def _is_executable_file(path: Path) -> bool:
    if not path.is_file():
        return False
    if os.name == "nt":
        return path.suffix.lower() in _WINDOWS_EXECUTABLE_SUFFIXES
    return os.access(path, os.X_OK)


def _resolve_override(value: str) -> str:
    candidate = Path(value).expanduser()
    if candidate.is_file():
        if not _is_executable_file(candidate):
            raise FFmpegNotFoundError(
                f"FOUNDHIDDEN_FFMPEG is set to {value!r}, but that file is not "
                "executable. Fix the path or unset FOUNDHIDDEN_FFMPEG."
            )
        return str(candidate.resolve())
    if os.sep in value or (os.altsep and os.altsep in value):
        raise FFmpegNotFoundError(
            f"FOUNDHIDDEN_FFMPEG is set to {value!r}, but no ffmpeg executable "
            "was found there. Fix the path or unset FOUNDHIDDEN_FFMPEG."
        )
    found = shutil.which(value)
    if found:
        return str(Path(found).resolve())
    raise FFmpegNotFoundError(
        f"FOUNDHIDDEN_FFMPEG is set to {value!r}, but no ffmpeg executable "
        "was found there. Fix the path or unset FOUNDHIDDEN_FFMPEG."
    )


def ffmpeg_exe() -> str:
    """Return the ffmpeg executable to use.

    Order: ``FOUNDHIDDEN_FFMPEG`` (authoritative), ``ffmpeg`` on PATH, then
    the optional ``imageio-ffmpeg`` bundled binary.
    """
    override = os.environ.get("FOUNDHIDDEN_FFMPEG")
    if override:
        return _resolve_override(override)
    found = shutil.which("ffmpeg")
    if found:
        return str(Path(found).resolve())
    try:
        import imageio_ffmpeg
    except ImportError:
        raise FFmpegNotFoundError(_missing_message()) from None
    try:
        bundled = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise FFmpegNotFoundError(f"{_missing_message()} ({exc})") from exc
    if not bundled:
        raise FFmpegNotFoundError(_missing_message())
    bundled_path = Path(bundled)
    if not _is_executable_file(bundled_path):
        raise FFmpegNotFoundError(_missing_message())
    return str(bundled_path.resolve())


def encode_mp4(
    frames_dir: Path,
    out_path: Path,
    fps: int,
    pix_fmt: str = "yuv420p",
) -> None:
    subprocess.run(
        [
            ffmpeg_exe(), "-y", "-loglevel", "error",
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
            ffmpeg_exe(), "-y", "-loglevel", "error",
            "-framerate", str(fps),
            "-i", str(frames_dir / "frame_%04d.png"),
            "-vf", vf, "-loop", "0",
            str(out_path),
        ],
        check=True,
    )
