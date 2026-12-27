# FoundHidden algorithm

**Every color used exactly once.** Turn a reduced RGB cube into an arbitrary
target image with an optimal assignment, then animate the pixels moving into
place.

[![tests](https://github.com/Korotomx/foundhidden/actions/workflows/test.yml/badge.svg)](https://github.com/Korotomx/foundhidden/actions/workflows/test.yml)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![version](https://img.shields.io/badge/version-3.1.0-ff5a36)

**Version 3.1.0** — see [CHANGELOG.md](https://github.com/Korotomx/foundhidden/blob/main/CHANGELOG.md).

## Run it

### Without the command line

1. Download this repository (**Code → Download ZIP**) and extract it.
2. Start the app:
   - **Windows:** double-click `start.bat`
   - **macOS:** double-click `start.command`
   - **Linux:** run `./start.sh`
3. The first launch installs [uv](https://docs.astral.sh/uv/) if needed, sets
   up the local dependencies, starts the web UI, and opens
   <http://127.0.0.1:8765/> in your browser. Drop an image into **Target**
   (optionally another into **Source**) and press **Start**. Later launches
   reuse the environment and open directly.

No preinstalled Python or ffmpeg is required: uv manages Python, and the
`[ffmpeg]` extra supplies a bundled encoder fallback when system ffmpeg is
absent. The first launch needs internet access. Everything runs locally in
`~/.foundhidden/`; images are never uploaded anywhere.

On Windows, allow the downloaded script if PowerShell or Windows shows a
security prompt (or run `start.bat` from a terminal). If startup fails, the
window stays open with the error; check internet access and rerun. On WSL, open
the printed local URL in the Windows browser if it does not open automatically.

### Terminal one-liner

From PyPI, run the web UI without cloning with [uv](https://docs.astral.sh/uv/):

```bash
uvx --from "allrgb-foundhidden[web,ffmpeg]" foundhidden-web --open
```

From a checkout, `./start.sh` does the same. Extra arguments pass through to
`foundhidden-web`, for example `./start.sh --port 9000 --data-dir ~/.foundhidden`.

## Gallery

**The Starry Night → Café Terrace at Night** — painting-to-painting conversion,
12-bit / 64×64, Voronoi animation over 120 simulation frames (4 s at 30 fps).

<p>
  <img src="https://raw.githubusercontent.com/Korotomx/foundhidden/main/docs/assets/example_starry_to_cafe_comparison.png" width="520" alt="Starry Night to Café Terrace comparison">
  <img src="https://raw.githubusercontent.com/Korotomx/foundhidden/main/docs/assets/example_starry_to_cafe.gif" width="240" alt="Starry Night to Café Terrace Voronoi animation">
</p>

**The Great Wave off Kanagawa → South Wind, Clear Sky (Red Fuji)** —
painting-to-painting conversion, 12-bit / 64×64, Voronoi animation over 120
simulation frames (4 s at 30 fps).

<p>
  <img src="https://raw.githubusercontent.com/Korotomx/foundhidden/main/docs/assets/example_wave_to_fuji_comparison.png" width="520" alt="Great Wave to Red Fuji comparison">
  <img src="https://raw.githubusercontent.com/Korotomx/foundhidden/main/docs/assets/example_wave_to_fuji.gif" width="240" alt="Great Wave to Red Fuji Voronoi animation">
</p>

| Local web UI — pixel observatory | Result observation view |
| --- | --- |
| <img src="https://raw.githubusercontent.com/Korotomx/foundhidden/main/docs/assets/web-ui.png" width="360" alt="Local web UI"> | <img src="https://raw.githubusercontent.com/Korotomx/foundhidden/main/docs/assets/result-view.png" width="360" alt="Result observation view"> |

## Web UI

Drag in a target image (and optionally a source image), crop both to a square,
then work in the pixel observatory:

- **Every parameter is editable.** Presets are starting points; changing any
  value enters a visible custom state and shows the final config before a run.
- **Save your own presets.** Named presets live in `~/.foundhidden/presets.json`;
  built-ins stay read-only, and import/export validates JSON with a
  rename-on-conflict policy.
- **Preview before the wait.** A 32×32 preview updates after a short debounce,
  with color error, movement, timing, a λ tradeoff curve with clickable
  thumbnails, and a spring/repulsion particle preview.
- **Choose the output.** Animation + still, or still-only; still mode skips
  frame rendering and encoding and opens directly to the comparison view.
- **See the transformation.** The result view plays the MP4 and provides
  target↔final and source↔final comparison sliders. Recent runs appear as a
  numbered pixel contact sheet.

Only one job runs at a time; cancel stops the whole process group, including
ffmpeg. Images are cropped and re-encoded in the browser before reaching the
server. On WSL, open the printed `http://127.0.0.1:8765/` from the Windows
browser; use `--host 0.0.0.0` only if you intentionally want LAN access.
14-bit exact still takes about 25 minutes and 4.6 GB; the UI warns before the
run. The UI respects `prefers-reduced-motion` and pauses ambient animation when
the tab is hidden.

## CLI

The web launchers cover everyday use. The command line is for scripts and
batch runs. With uv, prefix commands with
`uvx --from "allrgb-foundhidden[web,ffmpeg]"`; or install
`allrgb-foundhidden[web,ffmpeg]` into a Python environment.

```bash
# 12-bit exact animation with Voronoi cells
foundhidden --target examples/target.png --bits 12 --size 64 \
      --lambda 0.5 --frames 150 --render voronoi --out out

# still image only (fast; skips video encoding)
foundhidden --target examples/target.png --bits 12 --frames 0 --out still

# batch a directory; writes <out>/<stem>/ plus contact_sheet.png and batch.json
foundhidden --target examples/ --bits 12 --size 64 --frames 0 --out batch-out
```

Full flags, batch/cache rules, exact vs approximate tradeoffs, the Jesen
migration guide, and references are in [docs/CLI.md](https://github.com/Korotomx/foundhidden/blob/main/docs/CLI.md). Development,
tests, performance measurements, and the architecture walkthrough are in
[docs/DEVELOPMENT.md](https://github.com/Korotomx/foundhidden/blob/main/docs/DEVELOPMENT.md).

## How it works

An independent implementation of the all-colors assignment idea: the source
image contains **every color in a reduced RGB cube exactly once** (12-bit:
4,096 colors on 64×64; 14-bit: 16,384 on 128×128), so turning it into a target
photo is a perfect matching problem, not an image filter. The cost is squared
Euclidean distance in 5D (RGB + scaled position), solved with dense LAP or
Sinkhorn. Pixels then move under a critically damped spring with overlap-only
repulsion; frames render as nearest-site Voronoi diagrams.

## Docs

- [docs/CLI.md](https://github.com/Korotomx/foundhidden/blob/main/docs/CLI.md) — complete flags, examples, cache, batch, migration, references
- [docs/DEVELOPMENT.md](https://github.com/Korotomx/foundhidden/blob/main/docs/DEVELOPMENT.md) — development setup, tests, performance, CI, architecture, project layout
- [docs/RELEASING.md](https://github.com/Korotomx/foundhidden/blob/main/docs/RELEASING.md) — PyPI Trusted Publishing setup and release checklist
- [CHANGELOG.md](https://github.com/Korotomx/foundhidden/blob/main/CHANGELOG.md) — release history
- [docs/RELEASE_NOTES_v3.1.0.md](https://github.com/Korotomx/foundhidden/blob/main/docs/RELEASE_NOTES_v3.1.0.md) — 3.1.0 release notes
- [docs/RELEASE_NOTES_v3.0.0.md](https://github.com/Korotomx/foundhidden/blob/main/docs/RELEASE_NOTES_v3.0.0.md) — historical 3.0.0 release notes

## Limitations

- **24-bit exact assignment is not feasible** (~2.8×10¹⁴ cost entries; the
  source video estimates ~150 billion years).
- The 14-bit palette is 5-5-4: blue has 16 levels, a property of the
  "every color once" constraint.
- The approximate solver is fast and always a perfect matching, but its quality
  depends on the target; the +0.29% figure is measured, not a universal
  guarantee.
- This repository contains no personal photos or generated clips of real
  people. `examples/target.png` is generated from arithmetic.

## License and attribution

Code is MIT licensed; see [LICENSE](https://github.com/Korotomx/foundhidden/blob/main/LICENSE). The example image
`examples/target.png` and generated stills/clips derive from the repository's
deterministic examples and public-domain paintings.

Gallery paintings are public domain, sourced from Wikimedia Commons:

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

The optional `[ffmpeg]` extra and the launchers install
[`imageio-ffmpeg`](https://pypi.org/project/imageio-ffmpeg/) (BSD-2-Clause
wrapper). Its platform wheels bundle FFmpeg executables built from GPL sources
(including libx264), so installing that extra pulls a third-party GPL binary;
it is not part of FoundHidden's MIT-licensed code. The base install does not
include `imageio-ffmpeg`. If you prefer not to install it, use a system ffmpeg
on `PATH` or point `FOUNDHIDDEN_FFMPEG` at an ffmpeg executable.
