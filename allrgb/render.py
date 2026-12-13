"""Static rendering helpers for the all-colors pipeline."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

try:
    from scipy.spatial import QhullError
except ImportError:  # pragma: no cover - older scipy
    from scipy.spatial.qhull import QhullError
from scipy.spatial import Voronoi, cKDTree

BG = (19, 19, 18)
FG = (229, 231, 235)


def upscale(img: np.ndarray, panel: int = 256) -> Image.Image:
    return Image.fromarray(img).resize((panel, panel), Image.NEAREST)


def comparison_image(
    source: np.ndarray,
    target: np.ndarray,
    final: np.ndarray,
    panel: int = 256,
    gap: int = 16,
    label_h: int = 24,
) -> Image.Image:
    width = 3 * panel + 4 * gap
    height = gap + label_h + panel + gap
    canvas = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()
    for i, (name, img) in enumerate(
        [("Source", source), ("Target", target), ("Final", final)]
    ):
        x = gap + i * (panel + gap)
        draw.text((x, gap), name, fill=FG, font=font)
        canvas.paste(upscale(img, panel), (x, gap + label_h))
    return canvas


def _voronoi_kdtree(
    pos: np.ndarray,
    colors: np.ndarray,
    canvas: int,
    workers: int = -1,
) -> Image.Image:
    """Nearest-site rasterization: an exact Voronoi diagram on the pixel grid."""
    yy, xx = np.mgrid[0:canvas, 0:canvas]
    pts = np.column_stack(
        [(xx.ravel() + 0.5) / canvas, (yy.ravel() + 0.5) / canvas]
    )
    _, idx = cKDTree(pos).query(pts, k=1, workers=workers)
    return Image.fromarray(
        colors[idx].reshape(canvas, canvas, 3).astype(np.uint8)
    )


def _voronoi_scipy(
    pos: np.ndarray,
    colors: np.ndarray,
    canvas: int,
    stats: dict | None = None,
    workers: int = -1,
) -> Image.Image:
    """Polygon Voronoi cells, with a kdtree base so gaps never appear."""
    base = _voronoi_kdtree(pos, colors, canvas, workers=workers)
    pts = pos * canvas
    c = float(canvas)
    x, y = pts[:, 0], pts[:, 1]
    # Mirror across both edges of each axis (and the four corners) so every
    # original cell is bounded; 2c - x is the reflection across x = c.
    mirrored = np.vstack([
        pts,
        np.column_stack([-x, y]),
        np.column_stack([2 * c - x, y]),
        np.column_stack([x, -y]),
        np.column_stack([x, 2 * c - y]),
        np.column_stack([-x, -y]),
        np.column_stack([2 * c - x, -y]),
        np.column_stack([-x, 2 * c - y]),
        np.column_stack([2 * c - x, 2 * c - y]),
    ])
    try:
        vor = Voronoi(mirrored)
    except QhullError:
        if stats is not None:
            stats["fallback"] = stats.get("fallback", 0) + 1
        return base
    draw = ImageDraw.Draw(base)
    for i in range(len(pos)):
        region_idx = vor.point_region[i]
        if region_idx < 0:
            continue
        region = vor.regions[region_idx]
        if not region or -1 in region:
            continue
        poly = [tuple(vor.vertices[v]) for v in region]
        draw.polygon(poly, fill=tuple(int(c) for c in colors[i]))
    return base


def render_frames(
    trajectories: np.ndarray,
    colors: np.ndarray,
    frames_dir: Path,
    canvas: int = 512,
    source_img: np.ndarray | None = None,
    final_img: np.ndarray | None = None,
    render: str = "square",
    backend: str = "kdtree",
    final_blend: int = 8,
    supersample: int = 1,
    workers: int = -1,
    stats: dict | None = None,
) -> int:
    """Render trajectory frames; pin first/last and ease into the final image."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    n = colors.shape[0]
    size = int(round(np.sqrt(n)))
    square = min(canvas, max(2, int(np.ceil(canvas / size))))
    colors_u8 = colors.astype(np.uint8)
    last = len(trajectories) - 1
    final_panel = None
    if final_img is not None:
        final_panel = Image.fromarray(final_img).resize(
            (canvas, canvas), Image.NEAREST
        )
    final_blend = max(0, min(final_blend, last - 1))
    blend_start = last + 1 if final_blend == 0 else max(1, last - final_blend + 1)

    for idx, pos in enumerate(trajectories):
        if last == 0 and final_panel is not None:
            final_panel.save(frames_dir / f"frame_{idx:04d}.png")
            continue
        if idx == 0 and source_img is not None:
            img = Image.fromarray(source_img).resize((canvas, canvas), Image.NEAREST)
            img.save(frames_dir / f"frame_{idx:04d}.png")
            continue
        if idx == last and final_panel is not None:
            final_panel.save(frames_dir / f"frame_{idx:04d}.png")
            continue

        if render == "voronoi":
            if backend == "scipy":
                if supersample > 1 and stats is not None:
                    stats["supersample_ignored"] = True
                img = _voronoi_scipy(pos, colors_u8, canvas, stats, workers)
                if stats is not None:
                    stats["scipy"] = stats.get("scipy", 0) + 1
            else:
                scale = max(1, int(supersample))
                img = _voronoi_kdtree(pos, colors_u8, canvas * scale, workers)
                if scale > 1:
                    img = img.resize((canvas, canvas), Image.LANCZOS)
                if stats is not None:
                    stats["kdtree"] = stats.get("kdtree", 0) + 1
        else:
            img = Image.new("RGB", (canvas, canvas), BG)
            draw = ImageDraw.Draw(img)
            xy = (pos * (canvas - 1)).round().astype(int)
            half = square // 2
            for i in range(n):
                x, y = int(xy[i, 0]), int(xy[i, 1])
                draw.rectangle(
                    (x - half, y - half, x + half, y + half),
                    fill=tuple(int(v) for v in colors_u8[i]),
                )

        if final_panel is not None and idx >= blend_start:
            span = last - blend_start + 1
            alpha = (idx - blend_start + 1) / span
            img = Image.blend(img, final_panel, alpha)
        img.save(frames_dir / f"frame_{idx:04d}.png")
    return len(trajectories)


def save_static(
    source: np.ndarray,
    target: np.ndarray,
    final: np.ndarray,
    out_dir: Path,
    target_stem: str,
    poster_scale: int | None = None,
) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    size = final.shape[0]
    paths = {
        "final": out_dir / f"final_{target_stem}.png",
        "source": out_dir / f"source_all_colors_{size}.png",
        "target": out_dir / f"target_{target_stem}_{size}.png",
        "comparison": out_dir / "comparison.png",
    }
    Image.fromarray(final).save(paths["final"])
    Image.fromarray(source).save(paths["source"])
    Image.fromarray(target).save(paths["target"])
    comparison_image(source, target, final).save(paths["comparison"])
    if poster_scale is not None:
        paths["poster"] = out_dir / "poster.png"
        upscale(final, size * poster_scale).save(paths["poster"])
    return paths
