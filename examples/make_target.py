"""Generate a deterministic, non-personal example target image."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


def main() -> None:
    size = 512
    yy, xx = np.mgrid[0:size, 0:size]
    r = (xx / (size - 1) * 255).astype(np.uint8)
    g = (yy / (size - 1) * 255).astype(np.uint8)
    b = np.clip(
        ((xx - size / 2) ** 2 + (yy - size / 2) ** 2) ** 0.5, 0, 255
    ).astype(np.uint8)
    img = Image.fromarray(np.stack([r, g, b], axis=-1))
    draw = ImageDraw.Draw(img)
    draw.ellipse((120, 120, 392, 392), outline=(255, 255, 255), width=12)
    draw.ellipse((200, 200, 312, 312), fill=(20, 20, 20))
    out = Path(__file__).resolve().parent / "target.png"
    img.save(out)
    print(out)


if __name__ == "__main__":
    main()
