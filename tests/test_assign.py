"""Package-level tests for the assignment seam."""
from __future__ import annotations

import itertools
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from scipy.spatial.distance import cdist

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from allrgb.assign import build_cost, normalized_grid, solve_assignment  # noqa: E402
from allrgb.color import color_features  # noqa: E402


def brute_force_cost(cost: np.ndarray) -> float:
    n = cost.shape[0]
    perms = np.array(list(itertools.permutations(range(n))), dtype=np.int64)
    return float(cost[np.arange(n), perms].sum(axis=1).min())


class AssignmentSeamTest(unittest.TestCase):
    def test_build_cost_skips_position_distances_at_zero_weight(self) -> None:
        rng = np.random.default_rng(42)
        colors = rng.integers(0, 256, size=(4, 3), dtype=np.uint8)
        target = rng.integers(0, 256, size=(2, 2, 3), dtype=np.uint8)
        t = color_features(target.reshape(-1, 3), "srgb")
        c = color_features(colors, "srgb")
        pos = normalized_grid(2)

        for lam, calls in [(0, 1), (0.5, 2)]:
            with self.subTest(lam=lam):
                expected = cdist(t, c, metric="sqeuclidean")
                expected += lam * cdist(pos, pos, metric="sqeuclidean")
                with patch("allrgb.assign.cdist", wraps=cdist) as mocked:
                    actual = build_cost(colors, target, lam)
                self.assertEqual(mocked.call_count, calls)
                self.assertEqual(actual.dtype, np.float64)
                np.testing.assert_array_equal(actual, expected)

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
