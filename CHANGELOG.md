# Changelog

All notable changes to FoundHidden are recorded here. The project was formerly
published as the Jesen / allrgb tool.

## 3.1.0 — 2026-12-27

### Added

- One-step launchers (`start.bat`, `start.command`, `start.sh`) that install
  uv when needed, sync the local checkout with `web` + `ffmpeg` extras, start
  the web UI, and open the browser.
- Optional `[ffmpeg]` extra backed by `imageio-ffmpeg`, with `ffmpeg`
  resolution order: `FOUNDHIDDEN_FFMPEG`, system `PATH`, bundled fallback.
  Missing encoders now produce an actionable CLI error instead of a traceback.
- Still-only output mode in the web UI (`frames=0` skips frame rendering and
  encoding and opens the comparison view directly).
- Pixel-perfect poster export (`--poster-scale`), seamless `--loop pingpong`
  loops, and directory batch mode with `contact_sheet.png` / `batch.json`.
- Visual λ thumbnails in the web preview tradeoff curve.
- English web UI copy and a refreshed README gallery with extra examples.

### Changed

- README reorganized around the user's first run; full CLI flags moved to
  `docs/CLI.md`, and development notes moved to `docs/DEVELOPMENT.md`.
- Hardened frame staging, assignment-cache validation, gap math, and web
  progress reporting.

## 3.0.0 — 2026-12-06

### Changed

- Renamed the distribution to `allrgb-foundhidden` and the product to
  **FoundHidden**. The internal Python package remains `allrgb`.
- Added `foundhidden` and `foundhidden-web`; `jesen`, `jesen-web`, and `obama`
  remain as compatibility aliases.
- Output files are now `foundhidden.mp4` / `foundhidden.gif`, and the default
  output directory is `foundhidden_out/`. Runs made before 3.0.0 still resolve
  their `obama_phase1.*` files in the web UI.
- Moved the default data directory to `~/.foundhidden` and added
  `FOUNDHIDDEN_WEB_DATA` / `FOUNDHIDDEN_PROGRESS`; the old `JESEN_*` names and
  `~/.jesen-web` are still read.
- The web UI is now a pixel-art space observatory: Fusion Pixel Font, a pixel
  starfield and Gargantua, segmented gravity progress, and a 2× pixel lattice.
- Presets are now starting points. Every parameter is visible and editable;
  changing one enters an explicit custom state and shows the final config
  before a run.
- Added a server-side preset library with immutable built-ins, user presets,
  default selection, atomic JSON storage, and validated import/export.
- Added a 32×32 live preview with debounce, stale-request cancellation, cache,
  a λ tradeoff curve, and a spring/repulsion particle preview.
- Added the result observation view: video, final image, comparison image,
  metrics, downloads, and target↔final / source↔final comparison sliders.
- Recent runs are shown as a numbered pixel contact sheet; clicking a run
  restores the result observation view.
- Added pre-commit checks, a Linux Python 3.10–3.12 CI matrix, a Windows smoke
  job, and a wheel/sdist asset + install smoke job.

### Added

- Migration of old `~/.jesen-web` runs into `~/.foundhidden` (non-destructive
  and idempotent; the old tree is kept).
- `foundhidden_target*` as an alias for the default-crop target filename.
- Bundled Fusion Pixel Font (OFL-1.1) subsets and upstream license notices.
- `CHANGELOG.md`, GitHub Issue templates, and release notes for 3.0.0.
- A Playwright browser smoke test and CI job covering upload → crop → preview →
  preset → run → compare → history.

### Fixed

- Approximate assignment no longer fails when a custom source image has many
  repeated colors. The exact repair cap is now 8192 pairs; beyond that the
  solver completes the matching with a chunked greedy repair, so the result is
  still a perfect matching.

### Migration

```bash
pip uninstall allrgb-jesen
pip install -e '.[web]'
foundhidden-web
```

Existing scripts can continue using `jesen`, `jesen-web`, or `obama`. Old
environment variables still work when the new names are absent. The first
default startup copies old runs into `~/.foundhidden`; the old directory is
not deleted.

### Known limitations

- 14-bit exact assignment still takes about 24 minutes and several gigabytes
  of RAM on the first solve; use the cache or the approximate solver.
- 24-bit exact assignment remains out of scope.
- The comparison slider uses the cropped target and the default all-colors
  source when a run has no custom source; runs created before 3.0.0 may not
  include a stored target artifact.
