# Results

All numbers were measured on an RTX 5060 Laptop GPU (8 GB) with Python 3.11,
NumPy 2.4, SciPy 1.17.

| Workload | Result |
| --- | --- |
| 12-bit exact LAP, 64×64 | MSE 4,785; greedy baseline 5,501; ~21 s |
| 14-bit exact LAP, 128×128 | MSE 4,737.9; objective 4,883.4; 1,459 s; ~4.18 GB peak |
| 14-bit approximate | MSE 4,740.4; objective 4,897.8; ~17–24 s; +0.29% objective |
| 14-bit Voronoi, 180 frames | 2× supersample; 125 ms/frame; 22.6 s |
| MP4 color fidelity | yuv420p RGB RMSE 15.6–19.5 → yuv444p 8.1–9.5 |

The exact and approximate runs use the same 16,384-color 5-5-4 palette, λ=0.5,
and the sRGB squared-error metric. The approximate solver always returns a
perfect matching; the gap is measured against the exact assignment.

The reference photo and the generated clips are not part of this repository.
To reproduce the numbers, use `examples/target.png` (results will differ because
the target is different) or your own image.
