"""Exact color assignment with an optional movement penalty."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist

from .color import color_features


@dataclass
class Assignment:
    # target pixel -> color index
    target_to_color: np.ndarray
    # source pixel -> target position (for the animation)
    goal_pos: np.ndarray
    final_img: np.ndarray
    mse: float
    greedy_mse: float | None
    objective: float = float("nan")


def normalized_grid(size: int) -> np.ndarray:
    yy, xx = np.mgrid[0:size, 0:size]
    pos = np.stack([xx.ravel(), yy.ravel()], axis=1).astype(np.float32)
    return pos / max(size - 1, 1)


def greedy_assign(cost: np.ndarray, chunk: int = 1024) -> np.ndarray:
    """Row-major greedy: each target pixel takes its nearest unused color.

    Rows are argsorted in chunks so the diagnostic baseline does not allocate
    a second full N x N index array at 14-bit scale.
    """
    n = cost.shape[0]
    used = np.zeros(cost.shape[1], dtype=bool)
    assign = np.empty(n, dtype=np.int32)
    for start in range(0, n, chunk):
        end = min(n, start + chunk)
        order = np.argsort(cost[start:end], axis=1)
        for k in range(end - start):
            for j in order[k]:
                if not used[j]:
                    assign[start + k] = j
                    used[j] = True
                    break
    return assign


def _mse(colors: np.ndarray, target: np.ndarray) -> float:
    out = colors.astype(np.float32)
    t = target.reshape(-1, 3).astype(np.float32)
    return float(np.mean((out - t) ** 2))


def build_cost(
    colors: np.ndarray,
    target_img: np.ndarray,
    lam: float,
    chunk: int = 1024,
    color_space: str = "srgb",
) -> np.ndarray:
    """Build the target x color cost matrix in float64.

    For large N, build row blocks instead of a full cdist temporary; the
    16k x 16k matrix is ~2.15 GB and a second full temporary would push the
    peak too high.
    """
    size = target_img.shape[0]
    n = size * size
    src_pos = normalized_grid(size)
    tgt_pos = src_pos.copy()
    c = color_features(colors, color_space)
    t = color_features(target_img.reshape(-1, 3), color_space)

    if n <= 8192:
        cost = cdist(t, c, metric="sqeuclidean")
        if lam:
            cost += lam * cdist(tgt_pos, src_pos, metric="sqeuclidean")
        return cost

    cost = np.empty((n, n), dtype=np.float64)
    for start in range(0, n, chunk):
        end = min(n, start + chunk)
        block = cdist(t[start:end], c, metric="sqeuclidean")
        if lam:
            block += lam * cdist(tgt_pos[start:end], src_pos, metric="sqeuclidean")
        cost[start:end] = block
    return cost


def solve_assignment(
    colors: np.ndarray,
    target_img: np.ndarray,
    lam: float = 0.5,
    solver: str = "dense",
    color_space: str = "srgb",
    compute_greedy: bool = True,
) -> Assignment:
    """Solve min sum(color_distance + lam * movement_distance).

    `colors` is Nx3 uint8 (the source color set), `target_img` is SxSx3 uint8.
    N must equal S*S.
    """
    size = target_img.shape[0]
    n = size * size
    if colors.shape[0] != n:
        raise ValueError(f"need {n} colors for a {size}x{size} target, got {colors.shape[0]}")
    if solver == "sparse":
        raise ValueError(
            "sparse matching cannot guarantee a perfect matching on photo costs; use dense"
        )

    src_pos = normalized_grid(size)
    tgt_pos = src_pos.copy()
    cost = build_cost(colors, target_img, lam, color_space=color_space)

    rows, cols = linear_sum_assignment(cost)
    target_to_color = np.empty(n, dtype=np.int32)
    target_to_color[rows] = cols

    # Invert for the animation: source pixel -> target pixel.
    source_to_target = np.empty(n, dtype=np.int32)
    source_to_target[cols] = rows
    goal_pos = tgt_pos[source_to_target]

    final_colors = colors[target_to_color]
    final_img = final_colors.reshape(size, size, 3)
    mse = _mse(final_colors, target_img)

    if compute_greedy:
        greedy = greedy_assign(cost)
        greedy_mse = _mse(colors[greedy], target_img)
    else:
        greedy_mse = None

    return Assignment(
        target_to_color=target_to_color,
        goal_pos=goal_pos,
        final_img=final_img,
        mse=mse,
        greedy_mse=greedy_mse,
        objective=float(cost[rows, cols].sum()),
    )
