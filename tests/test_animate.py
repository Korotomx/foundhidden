"""Package-level tests for the simulation seam."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from allrgb.animate import simulate  # noqa: E402
from allrgb.assign import normalized_grid  # noqa: E402


class SimulateSeamTest(unittest.TestCase):
    def test_trajectory_shape_and_initial_positions(self) -> None:
        size = 8
        n = size * size
        src = normalized_grid(size)
        goal = src[np.random.default_rng(0).permutation(n)]

        traj = simulate(src, goal, 150)

        self.assertEqual(traj.shape, (150, n, 2))
        self.assertTrue(np.isfinite(traj).all())
        np.testing.assert_allclose(traj[0], src, atol=1e-6)

    def test_converges_without_persistent_late_motion(self) -> None:
        size = 8
        n = size * size
        src = normalized_grid(size)
        goal = src[np.random.default_rng(0).permutation(n)]

        traj = simulate(src, goal, 150)

        dist = np.linalg.norm(traj - goal[None, :, :], axis=2).mean(axis=1)
        steps = np.linalg.norm(np.diff(traj, axis=0), axis=2).mean(axis=1)

        self.assertLess(float(dist[-1]), 0.01)
        self.assertLess(float(steps[-20:].mean()), 1e-3)

    def test_coincident_particles_separate_deterministically(self) -> None:
        size = 2
        n = size * size
        src = normalized_grid(size)
        goal = src.copy()
        # Two particles start at the same point and share the same goal.
        src[0] = src[1] = (0.5, 0.5)
        goal[0] = goal[1] = (0.5, 0.5)

        traj = simulate(src, goal, 40)
        traj_again = simulate(src, goal, 40)

        separation = float(np.linalg.norm(traj[-1, 0] - traj[-1, 1]))
        self.assertGreater(separation, 1e-3)
        np.testing.assert_allclose(traj, traj_again, atol=0.0)


if __name__ == "__main__":
    unittest.main()
