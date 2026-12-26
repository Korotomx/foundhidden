# FoundHidden algorithm

**Every color used exactly once.** Turn a reduced RGB cube into an arbitrary
target image with an optimal assignment, then animate the pixels moving into
place.

[![tests](https://github.com/Korotomx/foundhidden/actions/workflows/test.yml/badge.svg)](https://github.com/Korotomx/foundhidden/actions/workflows/test.yml)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![version](https://img.shields.io/badge/version-3.0.0-ff5a36)

**Version 3.0.0** — see [CHANGELOG.md](CHANGELOG.md) and the
[3.0.0 release notes](docs/RELEASE_NOTES_v3.0.0.md). Post-release additions
(still-only web mode, poster / pingpong exports, batch mode, English UI) are
tracked in the changelog.

## Contents

- [What this is](#what-this-is)
- [Gallery](#gallery)
- [Quickstart](#quickstart)
- [Migrating from Jesen](#migrating-from-jesen)
- [Web UI](#web-ui-optional)
- [How it works](#how-it-works)
- [Exact vs approximate](#exact-vs-approximate)
- [CLI](#cli)
- [Performance](#performance)
- [Project layout](#project-layout)
- [Tests](#tests)
- [Development](#development)
- [Limitations](#limitations)
- [References](#references)
- [License and attribution](#license-and-attribution)

## What this is

An independent implementation of the all-colors assignment idea: the source
image contains **every color in a reduced RGB cube exactly once**, so turning
it into a target photo is a perfect matching problem, not an image filter.
The original video and related work are listed in
[References](#references).

- 12-bit RGB: 4,096 colors on a 64×64 grid.
- 14-bit RGB: 16,384 colors on a 128×128 grid (5-5-4).
- Exact mode: dense cost matrix + `scipy.optimize.linear_sum_assignment`.
- Approximate mode: Sinkhorn on 5D features, top-k rounding, exact repair.
- Animation: critically damped spring + overlap-only repulsion.
- Rendering: square cells or nearest-site Voronoi, optional supersampling.
- Output: MP4, GIF, final PNG, source/target/final comparison, metrics JSON.
- Sharing: optional nearest-neighbor poster PNG and seamless pingpong loops.
- Batch: process a directory and get a contact sheet plus a JSON summary.

## Gallery

**The Starry Night → Café Terrace at Night** — painting-to-painting conversion,
12-bit / 64×64, Voronoi animation over 120 simulation frames (4 s at 30 fps).

<p>
  <img src="docs/assets/example_starry_to_cafe_comparison.png" width="520" alt="Starry Night to Café Terrace comparison">
  <img src="docs/assets/example_starry_to_cafe.gif" width="240" alt="Starry Night to Café Terrace Voronoi animation">
</p>

**The Great Wave off Kanagawa → South Wind, Clear Sky (Red Fuji)** —
painting-to-painting conversion, 12-bit / 64×64, Voronoi animation over 120
simulation frames (4 s at 30 fps).

<p>
  <img src="docs/assets/example_wave_to_fuji_comparison.png" width="520" alt="Great Wave to Red Fuji comparison">
  <img src="docs/assets/example_wave_to_fuji.gif" width="240" alt="Great Wave to Red Fuji Voronoi animation">
</p>

| Local web UI — pixel observatory | Result observation view |
| --- | --- |
| <img src="docs/assets/web-ui.png" width="360" alt="Local web UI"> | <img src="docs/assets/result-view.png" width="360" alt="Result observation view"> |

The gallery pairs are public-domain paintings: Vincent van Gogh's *The Starry
Night* (1889) and *Café Terrace at Night* (1888), and Katsushika Hokusai's
*The Great Wave off Kanagawa* (c. 1831) and *South Wind, Clear Sky* / *Red
Fuji* (c. 1831). The Quickstart below still uses the deterministic synthetic
`examples/target.png` for checked-in reproducibility.

## Quickstart

Requirements: Python 3.10+, `ffmpeg` and `ffprobe` on `PATH`.

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e .

# optional GPU Sinkhorn
pip install -e '.[gpu]'
```

Run the example:

```bash
# 12-bit exact preview
foundhidden --target examples/target.png --bits 12 --size 64 \
      --lambda 0.5 --frames 150 --render voronoi --out out

# 14-bit exact (about 24 minutes for the first solve)
foundhidden --target examples/target.png --bits 14 --size 128 \
      --lambda 0.5 --frames 180 --render voronoi \
      --supersample 2 --pix-fmt yuv444p --out out14

# 14-bit approximate (about 20-30 seconds on a GPU)
foundhidden --target examples/target.png --bits 14 --size 128 \
      --lambda 0.5 --frames 180 --render voronoi --solver approx --out out14fast

# pixel-perfect poster for sharing (nearest-neighbor, no blur)
foundhidden --target examples/target.png --bits 12 --frames 0 \
      --poster-scale 32 --out poster

# seamless loop for GIF / short-form video
foundhidden --target examples/target.png --bits 12 --size 64 \
      --lambda 0.5 --frames 30 --loop pingpong --out loop

# batch a directory; writes out/<stem>/ plus contact_sheet.png and batch.json
foundhidden --target examples/ --bits 12 --size 64 --frames 0 --out batch-out
```

`foundhidden` is the primary command. `jesen` and `obama` remain as
compatibility aliases for existing scripts and for the source video's title.
The assignment is cached in `out/assignment.npz` (or
`assignment_approx.npz`). Changing physics, frame count, or rendering reuses
it; use `--no-cache` to force a fresh solve.

`python -m allrgb` runs the same CLI from a checkout or an install.

If `--target` is a directory, every supported image runs in its own
subdirectory and the batch emits `contact_sheet.png` plus `batch.json`.
Failures do not stop the batch; the command exits non-zero if any image
failed. `--load` / `--save-assignment` are rejected in batch mode because a
shared assignment path is ambiguous.

## Migrating from Jesen

The distribution is now `allrgb-foundhidden` 3.0.0. If an older install exists:

```bash
pip uninstall allrgb-jesen
pip install -e '.[web]'
```

The new names are additive, not destructive:

- `foundhidden` and `foundhidden-web` are the primary commands.
- `jesen`, `jesen-web`, and `obama` still work.
- New data lives in `~/.foundhidden`; `FOUNDHIDDEN_WEB_DATA` and
  `FOUNDHIDDEN_PROGRESS` are the new environment variables.
- On first default startup, runs from `~/.jesen-web` are copied into the new
  directory. The old tree is kept as a backup and the copy is idempotent.
- `JESEN_WEB_DATA` and `JESEN_PROGRESS` are still read when the new names are
  absent.

## Web UI (optional)

For a browser workflow instead of flags:

```bash
pip install -e '.[web]'
foundhidden-web              # http://127.0.0.1:8765
# or: python -m allrgb.web
foundhidden-web --port 9000 --data-dir ~/.foundhidden
```

Drag in a target image (and optionally a source image), crop both to a square,
then work in the pixel observatory:

- **Every parameter is editable.** Presets are starting points; changing any
  value enters a visible custom state and shows the final config before a run.
- **Save your own presets.** The server keeps named presets in
  `~/.foundhidden/presets.json`; built-ins stay read-only. Import and export
  JSON files with validation and a rename-on-conflict policy.
- **Preview before the wait.** A 32×32 preview updates after a short debounce,
  with color error, movement, timing, a λ tradeoff curve with clickable
  thumbnails, and a spring/repulsion particle preview.
- **Choose the output.** Animation + still, or still-only; still mode skips
  frame rendering and encoding and opens directly to the comparison view.
- **See the transformation.** The result view plays the MP4 and provides
  target↔final and source↔final comparison sliders with mouse, touch, and
  keyboard support. Recent runs appear as a numbered pixel contact sheet.
- **Watch the gravity.** During a run, colored particles orbit and fall into
  Gargantua; the segmented progress bar follows the stages, and the final
  preview re-forms in the scene when the job completes.

- Only one job runs at a time; cancel stops the whole process group, including
  ffmpeg.
- Job data lives in `~/.foundhidden/` and is never uploaded anywhere. Images
  are cropped and re-encoded in the browser before they reach the server.
- On WSL, open the printed `http://127.0.0.1:8765/` from the Windows browser.
  Use `--host 0.0.0.0` only if you intentionally want LAN access.
- 14-bit exact still takes about 25 minutes and 4.6 GB; the UI warns before the
  run and surfaces the CLI's memory-guard error if it trips.
- The UI respects `prefers-reduced-motion` and pauses ambient animation when
  the tab is hidden.

## How it works

```mermaid
flowchart LR
    A[All-colors source] --> C[5D cost]
    B[Target image] --> C
    C --> D{Exact LAP or Sinkhorn}
    D --> E[Goal positions]
    E --> F[Spring + repulsion]
    F --> G[Voronoi frames]
    G --> H[MP4 / GIF / PNG]
```

### 1. Build the cost

Each source pixel `i` has a color `c_i` and a start position `p_i`; each target
pixel `j` has a color `t_j` and a target position `q_j`.

```text
C[i,j] = ||c_i - t_j||² + λ ||p_i - q_j||²
       = || [c_i, sqrt(λ) p_i] - [t_j, sqrt(λ) q_j] ||²
```

The second line matters: the cost is squared Euclidean distance in **5D**, so
an approximate solver never has to materialize the full 16k × 16k matrix.

### 2. Solve the assignment

- **Exact**: `linear_sum_assignment` on the dense matrix. Guaranteed optimal
  for the chosen palette, λ, and color metric.
- **Approximate**: log-domain Sinkhorn on the 5D features (GPU, CPU fallback),
  take the top-k plan entries per source, greedily match them, then solve the
  remaining submatrix exactly. The result is always a perfect matching.

### 3. Animate

The assignment gives each pixel a goal position. A critically damped spring
pulls it there; particles repel only when they overlap, so the final grid is
stable instead of jittering forever. `--lambda` controls the trade-off between
color accuracy and movement.

### 4. Render

Each frame is a nearest-site Voronoi diagram: every pixel owns the region
closest to it. Squares can be used for debugging. `--supersample 2` renders at
2× and downsamples for smoother cell edges.

## Exact vs approximate

| | exact | approximate |
| --- | --- | --- |
| solver | dense LAP | Sinkhorn + top-k + exact repair |
| 14-bit time | ~24 min | ~17–24 s (GPU) |
| optimality | optimal for the given metric | +0.29% objective on the reference run |
| default | yes | opt-in with `--solver approx` |
| matching | perfect | perfect |

`--report-gap` also runs exact LAP so the approximate objective gap is written
to `metrics.json`. Use it on small grids; on 14-bit it costs another 24 minutes.

`--color-space oklab` swaps the sRGB metric for a perceptual one. Oklab
distances are on a different scale, so pair it with `--lambda auto` (or
`--move-target`); the default remains sRGB.

## CLI

| Flag | Meaning |
| --- | --- |
| `--target PATH` | Target image, or a directory for batch mode (required). |
| `--source auto\|PATH` | `auto` = all-colors source; a path uses that image's colors. |
| `--bits 12\|14` | Color cube size; default 12. |
| `--size N` | Grid side; default 64 for 12-bit, 128 for 14-bit. |
| `--crop x0,y0,x1,y1` | Crop before resizing. |
| `--lambda FLOAT\|auto` | Movement penalty; default 0.5. |
| `--move-target FLOAT` | Mean squared movement target for `--lambda auto`. |
| `--solver auto\|exact\|dense\|approx` | Default `auto`; `exact` is an alias for `auto` (dense LAP). `sparse` is rejected for photo costs. |
| `--color-space srgb\|oklab` | Default `srgb`. |
| `--frames N`, `--fps N` | Animation length and frame rate. |
| `--loop off\|pingpong` | `pingpong` appends interior frames in reverse for a seamless loop. |
| `--poster-scale N` | Export `poster.png` at N× native size (1–64), nearest-neighbor. |
| `--render square\|voronoi` | Cell style. |
| `--supersample N` | kdtree Voronoi supersampling; default off. |
| `--pix-fmt yuv420p\|yuv444p` | MP4 pixel format; default `yuv420p`. |
| `--load PATH`, `--save-assignment PATH` | Explicit assignment cache. |
| `--no-cache` | Disable automatic cache read/write. |
| `--report-gap` | Also solve exact and report the approximate gap. |
| `--dry-run` | Print the plan, cache decision, and resource estimates; in batch mode, list targets without running. |

## Performance

Measured on an RTX 5060 Laptop GPU, Python 3.11, NumPy 2.4, SciPy 1.17:

| Workload | Result |
| --- | --- |
| 12-bit exact LAP, 64×64 | MSE 4,785; greedy 5,501; ~21 s |
| 14-bit exact LAP, 128×128 | MSE 4,737.9; objective 4,883.4; 1,459 s; ~4.18 GB peak |
| 14-bit approximate | MSE 4,740.4; objective 4,897.8; ~17–24 s |
| 14-bit Voronoi, 180 frames | 2× supersample; 125 ms/frame; 22.6 s |
| MP4 color fidelity | yuv420p RGB RMSE 15.6–19.5 → yuv444p 8.1–9.5 |

The exact and approximate runs use the same 16,384-color palette, λ=0.5, and
the sRGB squared-error metric. Numbers vary with the target image and hardware.

## Project layout

```text
.
├── allrgb/            # package: colors, assignment, cache, physics, render, CLI
│   └── web/           # optional local Flask UI (static assets and fonts bundled)
├── benchmarks/        # dense/sparse LAP and approximate-solver benchmarks
├── docs/
│   ├── agents/        # issue-tracker configuration
│   ├── spec.md        # historical v2 design decisions
│   ├── tickets/       # historical v2 tickets
│   ├── RELEASE_NOTES_v3.0.0.md
│   ├── RESULTS.md     # measured numbers
│   └── assets/        # README screenshots
├── examples/
│   ├── make_target.py # deterministic non-personal example target
│   └── target.png
├── scripts/           # pre-commit checks, distribution checker
├── tests/             # 124 tests
├── CHANGELOG.md
├── jesen.py           # compatibility wrapper; use foundhidden instead
├── obama.py           # compatibility alias for the source video's title
├── MANIFEST.in        # bundles the web static assets in sdists
└── pyproject.toml
```

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite covers exact and approximate assignment, cache behavior, Oklab and
λ calibration, the simulation seam, rendering/encoding options, the CLI, the
progress file, the web API (a tiny real job, Range requests, cancel, and path
checks), the preset library and import/export, previews/tradeoff points, and
the brand/migration compatibility layer. The golden-image regression runs only
on the SciPy version that captured it; other versions skip that one test. Web
tests skip if the `web` extra is not installed. `scripts/e2e_smoke.py` exercises
the browser path (upload → crop → preview → preset → run → compare → history).

## Development

```bash
pip install -e '.[web,dev]'
python -m unittest discover -s tests -v
ruff check allrgb tests scripts
python -m build
python scripts/check_dist.py dist

# optional browser smoke (Chromium required)
pip install -e '.[web,e2e]'
playwright install chromium
python scripts/e2e_smoke.py
```

The package job in CI installs the built wheel into a clean virtual environment,
checks that the static UI and fonts are present, starts `foundhidden-web`, and
requests the page, stylesheet, script, font, and OFL file.

## Limitations

- **24-bit exact assignment is not feasible.** The full 4096×4096 problem has
  about 2.8×10¹⁴ cost entries; the video's own estimate is ~150 billion years.
  This project does not attempt it.
- The 14-bit palette is 5-5-4: blue has 16 levels. That is a property of the
  "every color once" constraint, not a bug.
- The approximate solver is fast and perfect-matching, but its quality depends
  on the target; the +0.29% figure is measured, not a universal guarantee.
- CPU Sinkhorn works but is much slower than the GPU path.
- The reproduction matches the mechanism, not the video frame-by-frame.
- This repository contains no personal photos or generated clips of real
  people. `examples/target.png` is generated from arithmetic.

## References

1. LEMMiNO, *I invented the Obama algorithm* (video):
   <https://www.youtube.com/watch?v=9q1uC5FilOs>
2. allrgb.com — images that use every RGB color exactly once:
   <https://allrgb.com/>
3. SciPy, `scipy.optimize.linear_sum_assignment` (assignment problem):
   <https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.linear_sum_assignment.html>
4. M. Cuturi, *Sinkhorn Distances: Lightspeed Computation of Optimal
   Transport* (2013): <https://arxiv.org/abs/1306.0895>
5. G. Peyré and M. Cuturi, *Computational Optimal Transport* (2019):
   <https://arxiv.org/abs/1803.00567>
6. B. Ottosson, *A perceptual color space for image processing* (Oklab):
   <https://bottosson.github.io/posts/oklab/>
7. Hilbert curve: <https://en.wikipedia.org/wiki/Hilbert_curve>
8. `hilbertcurve` Python package: <https://pypi.org/project/hilbertcurve/>
9. SciPy, `scipy.spatial.Voronoi`:
   <https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.Voronoi.html>
10. SciPy, `scipy.spatial.cKDTree`:
    <https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.cKDTree.html>

## License and attribution

Code is MIT licensed; see [LICENSE](LICENSE). The example image `examples/target.png`
and the generated stills/clips are derived from the repository's deterministic
examples and public-domain paintings.

The gallery conversions use public-domain works sourced from Wikimedia
Commons:

- Vincent van Gogh, *The Starry Night* (1889):
  <https://commons.wikimedia.org/wiki/File:Van_Gogh_-_Starry_Night_-_Google_Art_Project.jpg>
- Vincent van Gogh, *Café Terrace at Night* (1888):
  <https://commons.wikimedia.org/wiki/File:Vincent_Willem_van_Gogh_-_Cafe_Terrace_at_Night_(Yorck).jpg>
- Katsushika Hokusai, *The Great Wave off Kanagawa* (c. 1831):
  <https://commons.wikimedia.org/wiki/File:Great_Wave_off_Kanagawa2.jpg>
- Katsushika Hokusai, *South Wind, Clear Sky* / *Red Fuji* (c. 1831):
  <https://commons.wikimedia.org/wiki/File:Red_Fuji_southern_wind_clear_morning.jpg>

The original video, its narration, and its visuals belong to LEMMiNO. This
project is an independent implementation of the described mechanism and does
not include any video assets.

The web UI bundles [Fusion Pixel Font](https://github.com/TakWolf/fusion-pixel-font)
by TakWolf under the SIL Open Font License 1.1. The license text and upstream
component licenses are in `allrgb/web/static/fonts/`.
