"""Golden regression for exact mode (pre-v2 baseline)."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import scipy
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "obama.py"

# Captured from the pre-refactor baseline (commit 3db68cd) for this exact
# target/parameters. These are golden literals, not recomputed values.
EXPECTED_MSE = 8770.875
EXPECTED_GREEDY_MSE = 10388.3544921875
EXPECTED_SHA256 = "e7e45fcbf5294d201bb6fd3b7b949aa0fec43c145e0b5396c3ee51a3062a1a43"


def write_target(path: Path) -> None:
    yy, xx = np.mgrid[0:16, 0:16]
    arr = np.stack([xx * 16, yy * 16, ((xx + yy) * 8) % 256], axis=-1)
    Image.fromarray(arr.astype(np.uint8)).save(path)


BASELINE_SCIPY = "1.17.1"


@unittest.skipUnless(
    scipy.__version__ == BASELINE_SCIPY,
    f"golden image captured with scipy {BASELINE_SCIPY}",
)
class ExactModeRegressionTest(unittest.TestCase):
    def test_reproduces_baseline_metrics_and_final_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "target.png"
            write_target(target)
            out = tmp / "out"
            result = subprocess.run(
                [
                    sys.executable, str(CLI),
                    "--target", str(target),
                    "--crop", "0,0,16,16",
                    "--bits", "12",
                    "--size", "16",
                    "--lambda", "0.5",
                    "--frames", "0",
                    "--out", str(out),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
            self.assertAlmostEqual(metrics["mse"], EXPECTED_MSE, places=3)
            self.assertAlmostEqual(metrics["greedy_mse"], EXPECTED_GREEDY_MSE, places=3)

            final = out / "final_target.png"
            digest = hashlib.sha256(final.read_bytes()).hexdigest()
            self.assertEqual(digest, EXPECTED_SHA256)


if __name__ == "__main__":
    unittest.main()
