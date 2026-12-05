"""Color-space conversions used by the assignment cost."""
from __future__ import annotations

import numpy as np

M1 = np.array(
    [
        [0.4122214708, 0.5363325363, 0.0514459929],
        [0.2119034982, 0.6806995451, 0.1073969566],
        [0.0883024619, 0.2817188376, 0.6299787005],
    ]
)
M2 = np.array(
    [
        [0.2104542553, 0.7936177850, -0.0040720468],
        [1.9779984951, -2.4285922050, 0.4505937099],
        [0.0259040371, 0.7827717662, -0.8086757660],
    ]
)


def srgb_to_oklab(rgb: np.ndarray) -> np.ndarray:
    """Convert uint8 sRGB rows to Oklab (float64, N x 3)."""
    c = rgb.astype(np.float64) / 255.0
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    lms = linear @ M1.T
    return np.cbrt(lms) @ M2.T


def color_features(rgb: np.ndarray, space: str) -> np.ndarray:
    """Return the color coordinates used by the cost: sRGB [0,1] or Oklab."""
    if space == "srgb":
        return rgb.astype(np.float64) / 255.0
    if space == "oklab":
        return srgb_to_oklab(rgb)
    raise ValueError(f"unsupported color space: {space}")
