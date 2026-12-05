# Spec — allrgb / Obama 工具 v2

## Problem Statement

现有工具已经能完成 12-bit 和 14-bit 的精确分配、物理动画和 Voronoi 渲染，但继续迭代和对外使用时有几个明显痛点：

- **重复计算**：只要改物理参数、帧数或渲染方式，就必须重新跑一次 14-bit 精确 LAP（实测约 24 分钟、峰值 4.18 GB），而这些改动并不影响分配结果。
- **只有精确解**：14-bit 精确解对交互式预览太慢，没有质量可控的快速路径。
- **色彩度量单一**：只支持 sRGB 平方误差，无法选择更接近人眼的感知度量。
- **渲染和编码有浪费**：Voronoi 查询是单线程的；MP4 用 4:2:0 子采样，恰好损失了这个项目最在意的色度；30fps 和硬像素边界在快速运动时不够顺滑。
- **一个物理边界 bug**：两个像素位置完全重合时，排斥力计算为零，可能永久粘在一起。
- **测试只覆盖 CLI 外观**：缺少「最终图必须是调色板的一个排列」「末帧必须收敛」「小规模 LAP 必须最优」这些能防止回归的不变量。
- **命名不一致**：目标图一直叫 Jensen Huang；v2 起统一改名为 **Jesen_Meme**。

## Solution

在原地重构现有包和 CLI，**保持现有参数、输出文件名和精确模式的结果基线不变**，把新能力作为显式选项加入：

- assignment 自动缓存与复用；
- 默认精确 LAP，新增可选的 5D 低秩近似求解器（GPU Sinkhorn，CPU 自动降级）；
- 可选的 Oklab 感知代价，以及与之配套的 λ 自动标定；
- Voronoi 渲染默认并行，可选 2× 超采样；
- 可选的 60fps 与 yuv444p 编码；
- 修复重合粒子的排斥力；
- 补齐三个测试缝上的不变量测试；
- 目标图全面改名为 Jesen_Meme，v2 产物写入新的 `obama_v2` 资产目录，旧 phase1–3 资产保持原样作为历史基线。

## User Stories

1. As a user, I want reruns that only change physics, frames, or rendering to reuse the saved assignment, so that I do not wait 24 minutes for an unchanged LAP.
2. As a user, I want the cache to be validated against the target content and all assignment parameters, so that a stale cache is never silently used.
3. As a user, I want `--no-cache` to disable both reading and writing the cache, so that I can force a clean run.
4. As a user, I want `--load` to point at a specific assignment file, so that I can share or archive assignments.
5. As a user, I want a fast approximate solver as an explicit opt-in, so that I can preview a 14-bit target in under two minutes.
6. As a user, I want the exact solver to remain the default, so that the reported optimum is unchanged.
7. As a user, I want the approximate solver to always produce a perfect matching, so that every source pixel gets a unique destination.
8. As a user, I want the approximate solver to report its runtime and objective, so that I can judge whether it is good enough.
9. As a user, I want the approximate solver to fall back to CPU with a warning when the GPU is unavailable, so that the command still works on other machines.
10. As a user, I want an Oklab color option, so that I can optimize for perceived color difference instead of raw sRGB error.
11. As a user, I want λ auto-calibration to preserve the current movement look when I switch color spaces, so that the animation does not suddenly move much more or less.
12. As a user, I want `--move-target` to override the reference movement, so that I can deliberately choose a calmer or more energetic animation.
13. As a user, I want Voronoi rendering to use all available cores by default, so that the same clip renders faster.
14. As a user, I want optional 2× supersampling, so that Voronoi cell edges are less jagged.
15. As a user, I want the scipy polygon backend to remain available, so that the existing alternative is not lost.
16. As a user, I want an optional 60fps mode, so that fast pixel motion looks smoother.
17. As a user, I want an optional yuv444p MP4, so that chroma is not smeared by 4:2:0 subsampling.
18. As a user, I want all existing defaults and output names to keep working, so that old scripts and notes do not break.
19. As a user, I want the target renamed to Jesen_Meme consistently in filenames, default crop handling, v2 outputs, notes, and reports, so that the material has one name.
20. As a user, I want the old phase1–3 assets to keep their original names, so that the pre-refactor baseline is still directly comparable.
21. As a user, I want v2 outputs in a new `obama_v2` asset directory, so that new and old results do not overwrite each other.
22. As a developer, I want coincident particles to receive a deterministic separation impulse, so that they cannot stay stuck forever.
23. As a developer, I want a test that the simulated trajectory converges to its goals, so that physics changes cannot reintroduce persistent jitter.
24. As a developer, I want a test that the exact assignment matches brute force on a small instance, so that solver changes cannot silently break optimality.
25. As a developer, I want a test that the final image is a permutation of the palette, so that the "every color once" promise is enforced.
26. As a developer, I want a regression test that exact mode reproduces the pre-refactor result for a fixed small input, so that the compatibility contract is executable.
27. As a user, I want `--dry-run` to show whether an assignment cache will be used and which solver will run, so that I can predict the cost before starting.
28. As a user, I want metrics to include RMSE, Oklab error, and movement percentiles, so that MSE alone is not the only quality signal.
29. As a user, I want clear errors when a cache file does not match the requested target or parameters, so that I know whether to delete it or change flags.
30. As a user, I want the note and experiment report updated to Jesen_Meme and the v2 assets, so that the documentation matches the code.

## Implementation Decisions

### Compatibility contract

- The existing package and CLI entry point stay in place; no parallel v2 package.
- Existing flags, positional behavior, default values, and output filenames remain valid.
- Exact LAP remains the default solver. For the same target, palette, size, λ, and color space, exact mode must produce the same assignment and final PNG as the pre-refactor baseline.
- The default `out` directory and frame/fps/render defaults do not change. Quality improvements are opt-in flags.
- Old target filenames continue to trigger the existing default crop; the new Jesen_Meme filenames trigger the same crop.

### CLI surface (new, additive)

- `--color-space srgb|oklab` (default `srgb`).
- `--lambda auto` plus `--move-target FLOAT`; manual numeric λ remains the default.
- `--solver exact|approx` (default `exact`).
- `--save-assignment PATH` / `--load PATH` / `--no-cache`; automatic cache is on by default.
- `--fps INT`, `--pix-fmt yuv420p|yuv444p`, `--supersample INT` (default 0/off), `--canvas INT` if not already exposed.
- `--report-gap` for benchmarks: when both exact and approximate results are available on small inputs, report the objective gap.
- Existing flags keep their meaning; no flag is renamed.

### Assignment cache

- Cache is one `.npz` plus JSON metadata (or JSON sidecar) containing: goal positions, target-to-color indices, final image, MSE, greedy MSE, movement, bits, size, λ, color space, solver family, and a hash of the target file bytes.
- Default path is the output directory's `assignment.npz`. Writing is atomic (temp file + rename).
- On startup, the CLI hashes the target and compares all metadata. A full match is reused; a mismatch is ignored for automatic mode.
- `--load PATH` validates the same metadata and fails loudly on mismatch, because the user explicitly asked for that file.
- `--no-cache` disables both read and write.
- Physics, frame count, fps, renderer, supersampling, and encoding never invalidate the cache.
- λ, color space, bits, size, solver family, and target content always invalidate it.
- Metrics record `cache_hit`, `cache_path`, and `cache_invalid_reason` when relevant.

### Exact solver

- Keep the current dense float64 chunked cost construction and exact LAP.
- Keep the current greedy baseline for diagnostics.
- No change to the optimality contract or memory strategy in this iteration; the cache is the main mitigation for repeated runs.

### Approximate solver (opt-in)

- Use the 5D low-rank view: a source pixel is `[color, sqrt(λ) * position]` and a target pixel is the same, so the cost is squared Euclidean distance in 5 dimensions. The 16k × 16k matrix is never materialized.
- Primary implementation: GPU Sinkhorn with log-domain stabilization, float32, on the 5D features. CPU Sinkhorn is the automatic fallback when cupy is missing or the allocation fails.
- Rounding to a permutation: solve a small assignment on the final coupling / score matrix, or greedily take the best available pair and repair conflicts; the result must be a perfect matching by construction.
- Acceptance for this iteration: on a 12-bit instance, the combined objective (color + λ × movement) may be at most 2% above the exact optimum at the same λ; the 14-bit approximate run must finish in at most 2 minutes on the target machine; the result must be a perfect matching.
- If Sinkhorn cannot reliably meet the 2% bar, the solver must fail with a clear message and suggest exact mode, rather than silently returning a worse assignment.
- Report solver name, iterations, ε, runtime, and objective. Exact-gap reporting is available only in benchmark mode, because a production run does not also solve the exact problem.
- GPU memory fact: the target machine has an 8 GB RTX 5060 Laptop GPU with about 5.6 GB free; a 16k² float32 matrix is about 1.07 GB and fits, but the implementation must free temporaries and fall back cleanly.

### Color metric and λ auto

- `srgb` is the default metric and the baseline for reported MSE.
- `oklab` converts palette and target colors to Oklab before building the metric; positions are still weighted by `sqrt(λ)`.
- Because Oklab distances are on a different scale, `--lambda auto` estimates λ on a reduced grid so that the resulting mean movement matches the reference movement of sRGB λ=0.5, unless `--move-target` is given.
- `--move-target` is a normalized mean squared movement value in the same units as the existing `movement` metric.
- Metrics always report both sRGB MSE and mean Oklab error, plus movement mean/median/p95, regardless of the chosen metric.

### Physics fix

- When two particles are closer than a small epsilon, the repulsion direction is undefined; use a deterministic unit direction derived from the particle indices (or a fixed fallback) so the pair separates.
- Keep the existing critically/over-damped spring and overlap-only repulsion; this iteration does not retune the look.

### Rendering

- KD-tree Voronoi queries use all cores by default (`workers=-1`), with a single-thread fallback if the scipy version does not support it.
- `--supersample N` renders the Voronoi raster at `N × canvas` and downsamples with a high-quality filter. It applies only to the KD-tree backend; the scipy polygon backend ignores it and emits a warning if both are requested.
- The default supersample is 0 (off), preserving current output.
- First frame pinned to the source image and last frame pinned/blended as today; those semantics do not change.

### Encoding

- `--pix-fmt` selects the libx264 pixel format; default remains `yuv420p`, and `yuv444p` is the fidelity option.
- `--fps` controls both the MP4 and the GIF preview (GIF remains capped at 15fps as today).
- The GIF remains a preview; the MP4/PNG are the master artifacts.
- 60fps is opt-in and does not change the default frame count.

### Naming

- The target is renamed Jesen_Meme in v2: filenames, default crop trigger, output stems, docs, and notes.
- The default crop box for Jesen_Meme is the same as the current Jensen Huang crop.
- The old Jensen Huang filenames remain accepted for compatibility; old phase1–3 assets keep their names.
- New official v2 assets go to a new `obama_v2` directory next to the existing phase directories.

### Metrics

- Extend the metrics file with: solver, color space, cache status, supersample, canvas, pix_fmt, RMSE, Oklab error, movement mean/median/p95, approximate-solver runtime/iterations, and gap when available.
- Existing fields keep their names and meanings.

### Modules touched (conceptual)

- Config: new fields with backward-compatible defaults.
- Color metric: a small conversion module for sRGB/Oklab and metric selection.
- Assignment: exact solver unchanged; cache serialization/validation; approximate Sinkhorn path.
- Animation: coincident-particle handling only.
- Rendering: parallel queries and supersampling.
- Encoding: pixel format option.
- CLI: new flags, cache plumbing, dry-run reporting, metrics.
- Tests: new package-level seams for assignment and simulation, plus the existing CLI seam.

## Testing Decisions

**Good tests** observe external behavior at pre-agreed seams, use independent expected values (not recomputed the same way as the implementation), and survive internal refactoring. No private-function tests, no mocking of internal collaborators.

**Seams**

1. **CLI end-to-end** (existing): files, sizes, exit codes, metrics, cache behavior, flag combinations.
2. **`solve_assignment`** (new package seam): small brute-force optimality, palette permutation invariant, λ movement ordering, cache round-trip, approximate perfect matching and gap on a small instance.
3. **`simulate`** (new package seam): final-frame convergence, no persistent late motion, coincident particles separate, output shape/finiteness.

**Test cases**

- Exact optimality: 3×3 or 4×4 random cost compared against brute-force permutations; assert the exact solver matches the known optimum.
- Permutation invariant: for a small palette, the final image contains each palette color exactly once.
- Regression: a fixed 16×16 synthetic target reproduces the pre-refactor MSE and final image hash (golden values captured from the baseline commit).
- Cache: second run with identical parameters reports `cache_hit` and skips LAP; changing λ invalidates; `--no-cache` disables; `--load` with wrong metadata fails.
- Approximate: 12-bit 64×64 instance achieves a perfect matching and combined objective within 2% of exact; `--solver approx` never silently falls back to a non-perfect matching.
- Oklab: with `--lambda auto`, movement is close to the sRGB reference; with a manual λ, the flag does not silently change it.
- Physics: a small grid with two coincident particles separates; the final mean distance to goals is below a threshold and late-frame motion is below a threshold.
- Rendering: supersample output size is correct and the downsampled PNG exists; `workers=-1` path is exercised; scipy backend still works.
- Encoding: yuv444p MP4 exists and is playable; default yuv420p still works.

**Prior art**: the existing CLI tests use `unittest`, synthetic images, temporary directories, and subprocess calls. New package-level tests use the same style and live alongside them.

## Out of Scope

- 24-bit or 4096×4096 exact/approximate images.
- Real-time pairwise-swap preview mode.
- Streamlit or any web UI.
- Changing the exact solver's default, memory strategy, or optimality contract.
- Retuning the physics look.
- New target artwork; Jesen_Meme reuses the existing photo.
- Audio, subtitles, or video editing.

## Further Notes

- Baseline: tag `pre-refactor-2026-12-05` at commit `3db68cd`; backups exist as a git bundle and a work-products tarball under the backup directory.
- Expected gains from the explored experiments: parallel KD-tree query 73.5 ms → 11.0 ms (6.7×); yuv444p roughly halves RGB RMSE versus yuv420p at the same CRF; Oklab reduces mean Oklab error by about 13% at matched movement, at the cost of much higher sRGB MSE; the recovered 14-bit assignment proves that animation re-renders can skip LAP entirely.
- Main risk: the 2% approximate-solver bar. If GPU Sinkhorn cannot meet it reliably, the ticket should stop and report rather than weaken the contract silently.
- The recovered 14-bit assignment can serve as a fixture for cache and animation tests; it was verified to contain every palette color exactly once.
- The existing note and report must be updated only after the v2 outputs exist, so that links do not point at missing files.
