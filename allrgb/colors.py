"""Generate every color in a reduced RGB space and arrange it on a grid."""
from __future__ import annotations

import numpy as np
from hilbertcurve.hilbertcurve import HilbertCurve


def channel_bits(bits: int) -> tuple[int, int, int]:
    """Return (R, G, B) bits for the supported reduced color spaces."""
    if bits == 12:
        return 4, 4, 4
    if bits == 14:
        return 5, 5, 4
    raise ValueError(f"unsupported bit depth: {bits} (use 12 or 14)")


def hilbert_order_grid(shape: tuple[int, ...]) -> np.ndarray:
    """All coordinates in a rectangular grid, ordered by a Hilbert curve.

    HilbertCurve only supports a cube with equal side lengths, so generate
    the smallest enclosing cube and filter out coordinates outside `shape`.
    """
    dims = len(shape)
    p = max(int(np.ceil(np.log2(side))) for side in shape)
    side = 2 ** p
    grids = np.meshgrid(*[np.arange(side)] * dims, indexing="ij")
    pts = np.stack([g.reshape(-1) for g in grids], axis=1)
    mask = np.ones(pts.shape[0], dtype=bool)
    for i, limit in enumerate(shape):
        mask &= pts[:, i] < limit
    pts = pts[mask]
    curve = HilbertCurve(p=p, n=dims)
    distances = np.asarray(curve.distances_from_points(pts.tolist()), dtype=np.int64)
    return pts[np.argsort(distances)]


def make_all_colors(bits: int, size: int) -> tuple[np.ndarray, np.ndarray, dict]:
    """Build the all-colors source image and its color list.

    Returns (image HxWx3 uint8, colors Nx3 uint8, meta).
    If size*size is smaller than the full color count, the first N colors in
    Hilbert order are used (subset mode, intended for fast tests).
    """
    rb, gb, bb = channel_bits(bits)
    nr, ng, nb = 2 ** rb, 2 ** gb, 2 ** bb
    available = nr * ng * nb
    needed = size * size
    if needed > available:
        raise ValueError(
            f"size {size}x{size} needs {needed} colors, but {bits}-bit RGB "
            f"only has {available}"
        )

    def levels(n: int) -> np.ndarray:
        return np.linspace(0, 255, n).round().astype(np.uint8)

    rv, gv, bv = levels(nr), levels(ng), levels(nb)
    cube = np.stack(np.meshgrid(rv, gv, bv, indexing="ij"), axis=-1).reshape(-1, 3)

    color_pts = hilbert_order_grid((nr, ng, nb))
    cube_index = color_pts[:, 0] * ng * nb + color_pts[:, 1] * nb + color_pts[:, 2]
    ordered = cube[cube_index]
    colors = ordered[:needed]

    pos_pts = hilbert_order_grid((size, size))
    image = np.zeros((size, size, 3), dtype=np.uint8)
    image[pos_pts[:, 0], pos_pts[:, 1]] = colors
    # Return colors in row-major image order so colors[i] sits at src_pos[i].
    colors = image.reshape(-1, 3).copy()

    meta = {
        "bits": bits,
        "channel_bits": (rb, gb, bb),
        "available_colors": int(available),
        "used_colors": int(needed),
        "subset": bool(needed < available),
    }
    return image, colors, meta
