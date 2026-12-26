# Development

## Setup

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[web,dev,ffmpeg]'

# optional GPU Sinkhorn
pip install -e '.[gpu]'
```

Requirements: Python 3.10+. `ffmpeg` can come from `PATH`, from
`FOUNDHIDDEN_FFMPEG`, or from the optional `[ffmpeg]` extra (bundled
`imageio-ffmpeg`). `ffprobe` is only used by optional output-quality tests and
is not bundled; those tests skip when it is unavailable.

Start the web UI directly from the checkout:

```bash
foundhidden-web --open
# or: python -m allrgb.web --open
```

## Tests

```bash
python -m unittest discover -s tests -v
ruff check allrgb tests scripts
```

The suite covers exact and approximate assignment, cache behavior, Oklab and
λ calibration, the simulation seam, rendering/encoding options, the CLI,
ffmpeg discovery and error paths, the progress file, the web API (a tiny real
job, Range requests, cancel, and path checks), the preset library and
import/export, previews/tradeoff points, and the brand/migration compatibility
layer. The golden-image regression runs only on the SciPy version that captured
it; other versions skip that one test. Web tests skip if the `web` extra is not
installed. `scripts/e2e_smoke.py` exercises the browser path (upload → crop →
preview → preset → run → compare → history).

```bash
# optional browser smoke (Chromium required)
pip install -e '.[web,e2e]'
playwright install chromium
python scripts/e2e_smoke.py
```

## Build and distribution check

```bash
python -m build
python scripts/check_dist.py dist
```

The package job in CI installs the built wheel into a clean virtual environment,
checks that the static UI and fonts are present, starts `foundhidden-web`, and
requests the page, stylesheet, script, font, and OFL file.

## Project layout

```text
.
├── allrgb/            # package: colors, assignment, cache, physics, render, CLI
│   └── web/           # optional local Flask UI (static assets and fonts bundled)
├── benchmarks/        # dense/sparse LAP and approximate-solver benchmarks
├── docs/
│   ├── agents/        # issue-tracker configuration
│   ├── CLI.md         # complete CLI reference and references
│   ├── DEVELOPMENT.md # this guide
│   ├── RELEASE_NOTES_v3.0.0.md
│   ├── RESULTS.md     # measured numbers
│   ├── spec.md        # historical v2 design decisions
│   ├── tickets/       # historical v2 tickets
│   └── assets/        # README screenshots and gallery
├── examples/
│   ├── make_target.py # deterministic non-personal example target
│   └── target.png
├── scripts/           # distribution checker, browser smoke
├── tests/             # unittest suite
├── CHANGELOG.md
├── start.bat          # Windows launcher
├── start.command      # macOS launcher
├── start.sh           # Linux/macOS launcher
├── jesen.py           # compatibility wrapper; use foundhidden instead
├── obama.py           # compatibility alias for the source video's title
├── MANIFEST.in        # bundles the web static assets in sdists
└── pyproject.toml
```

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

## CI

The workflow has four jobs: an Ubuntu Python 3.10–3.12 test matrix, a Windows
web/API smoke job, a Playwright browser smoke job, and a package job that
builds and installs the wheel in a clean environment and starts the web UI.
