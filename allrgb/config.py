"""Configuration defaults for the all-colors pipeline."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DEFAULT_CROP = (570, 0, 1210, 640)
DEFAULT_OUT = Path("foundhidden_out")
VIDEO_NAME = "foundhidden.mp4"
GIF_NAME = "foundhidden.gif"


@dataclass(frozen=True)
class PhysicsParams:
    dt: float = 0.12
    k_attract: float = 20.0
    zeta: float = 1.9
    k_repel: float = 2.0
    radius_frac: float = 0.6
    warmup_frac: float = 0.2


@dataclass(frozen=True)
class Config:
    target: Path
    source: str = "auto"
    bits: int = 12
    size: int = 64
    crop: tuple[int, int, int, int] | None = None
    lam: float = 0.5
    lambda_auto: bool = False
    move_target: float | None = None
    frames: int = 150
    fps: int = 30
    out: Path = DEFAULT_OUT
    solver: str = "auto"
    render: str = "square"
    voronoi_backend: str = "kdtree"
    supersample: int = 1
    pix_fmt: str = "yuv420p"
    color_space: str = "srgb"
    save_assignment: Path | None = None
    load_assignment: Path | None = None
    no_cache: bool = False
    keep_frames: bool = False
    dry_run: bool = False
    force: bool = False
    physics: PhysicsParams = PhysicsParams()
    poster_scale: int | None = None
    loop_mode: str = "off"
