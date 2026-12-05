"""Particle physics for the all-colors animation."""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

from .config import PhysicsParams


def simulate(
    src_pos: np.ndarray,
    goal_pos: np.ndarray,
    frames: int,
    params: PhysicsParams | None = None,
) -> np.ndarray:
    """Return a (frames, N, 2) trajectory from src_pos to goal_pos.

    Each particle is pulled to its goal by a spring and pushed away from
    particles that overlap it. The spring is critically damped (zeta >= 1)
    so particles glide into place instead of overshooting, and repulsion
    falls to zero at `radius_frac` of the grid spacing, so the final grid
    is stable rather than continuously jittering.
    """
    params = params or PhysicsParams()
    n = src_pos.shape[0]
    size = int(round(np.sqrt(n)))
    spacing = 1.0 / max(size - 1, 1)
    radius = params.radius_frac * spacing

    pos = src_pos.astype(np.float64).copy()
    goal = goal_pos.astype(np.float64)
    vel = np.zeros_like(pos)
    traj = np.empty((frames, n, 2), dtype=np.float32)
    traj[0] = pos
    warmup = max(1, int(round(frames * params.warmup_frac)))
    decay = np.exp(-2.0 * params.zeta * np.sqrt(params.k_attract) * params.dt)

    for frame in range(1, frames):
        gain = min(1.0, frame / warmup)
        force = params.k_attract * gain * (goal - pos)
        if radius > 0.0:
            pairs = cKDTree(pos).query_pairs(radius, output_type="ndarray")
            if len(pairs):
                i, j = pairs[:, 0], pairs[:, 1]
                d = pos[i] - pos[j]
                dist = np.linalg.norm(d, axis=1)
                unit = d / np.maximum(dist, 1e-9)[:, None]
                coincident = dist < 1e-9
                if coincident.any():
                    # The direction is undefined at zero distance; give each
                    # pair a deterministic direction so it cannot stay stuck.
                    angle = (i[coincident] + j[coincident]) * 2.399963229728653
                    unit[coincident, 0] = np.cos(angle)
                    unit[coincident, 1] = np.sin(angle)
                mag = params.k_repel * (1.0 - dist / radius) * gain
                fv = unit * mag[:, None]
                for axis in range(2):
                    force[:, axis] += np.bincount(
                        i, weights=fv[:, axis], minlength=n
                    )
                    force[:, axis] -= np.bincount(
                        j, weights=fv[:, axis], minlength=n
                    )
        vel = (vel + force * params.dt) * decay
        pos = np.clip(pos + vel * params.dt, 0.0, 1.0)
        traj[frame] = pos

    if not np.isfinite(traj).all():
        raise RuntimeError("physics produced non-finite positions")
    return traj
