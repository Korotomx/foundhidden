"""Package-level tests for the assignment seam."""
from __future__ import annotations

import itertools
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from allrgb.assign import normalized_grid, solve_assignment  # noqa: E402


def brute_force_cost(cost: np.ndarray) -> float:
    n = cost.shape[0]
    perms = np.array(list(itertools.permutations(range(n))), dtype=np.int64)
    return float(cost[np.arange(n), perms].sum(axis=1).min())


class AssignmentSeamTest(unittest.TestCase):
    def test_matches_brute_force_on_small_instance(self) -> None:
        rng = np.random.default_rng(1234)
        size = 3
        n = size * size
        lam = 0.5
        colors = rng.integers(0, 256, size=(n, 3), dtype=np.uint8)
        target = rng.integers(0, 256, size=(size, size, 3), dtype=np.uint8)

        result = solve_assignment(colors, target, lam)

        pos = normalized_grid(size)
        c = colors.astype(np.float64) / 255.0
        t = target.reshape(-1, 3).astype(np.float64) / 255.0
        cost = (
            ((t[:, None, :] - c[None, :, :]) ** 2).sum(axis=2)
            + lam * ((pos[:, None, :] - pos[None, :, :]) ** 2).sum(axis=2)
        )
        expected = brute_force_cost(cost)
        got = float(cost[np.arange(n), result.target_to_color].sum())
        self.assertAlmostEqual(got, expected, places=6)

    def test_final_image_is_a_palette_permutation(self) -> None:
        size = 4
        n = size * size
        colors = np.stack(
            [
                (np.arange(n) * 16).astype(np.uint8),
                np.zeros(n, dtype=np.uint8),
                np.zeros(n, dtype=np.uint8),
            ],
            axis=1,
        )
        target = np.zeros((size, size, 3), dtype=np.uint8)
        target[..., 0] = np.arange(n, dtype=np.uint8).reshape(size, size) * 16

        result = solve_assignment(colors, target, 0.5)
        final = result.final_img.reshape(-1, 3)

        self.assertEqual(len(final), n)
        self.assertEqual(
            sorted(map(tuple, final.tolist())),
            sorted(map(tuple, colors.tolist())),
        )


if __name__ == "__main__":
    unittest.main()
