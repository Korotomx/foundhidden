# FoundHidden 3.1.0

FoundHidden 3.1.0 focuses on the first run: no terminal archaeology, no manual
Python setup, and a PyPI package you can launch with one command.

## Highlights

- **One-step launchers:** `start.bat` (Windows), `start.command` (macOS), and
  `start.sh` (Linux) install uv when needed, sync the local checkout with the
  `web` and `ffmpeg` extras, start the web UI, and open the browser.
- **PyPI package:** `allrgb-foundhidden` 3.1.0 can be run directly with
  `uvx --from "allrgb-foundhidden[web,ffmpeg]" foundhidden-web --open`.
  Releases are published through PyPI Trusted Publishing from GitHub Actions.
- **Bundled encoder fallback:** a new `[ffmpeg]` extra backed by
  `imageio-ffmpeg` supplies ffmpeg when it is not on `PATH`. Resolution order
  is `FOUNDHIDDEN_FFMPEG`, system `PATH`, then the bundled fallback, and
  missing encoders now produce an actionable error instead of a traceback.
- **Still-only web mode:** choose still-only output in the web UI to skip frame
  rendering and encoding and open the comparison view directly.
- **Creator tools:** pixel-perfect poster export (`--poster-scale`), seamless
  pingpong loops (`--loop pingpong`), directory batch processing with
  `contact_sheet.png` and `batch.json`, and visual λ thumbnails in the preview
  tradeoff curve.
- **English web UI** with a refreshed README gallery that includes
  painting-to-painting conversions.

## Changed

- README is reorganized around the first run; complete CLI flags moved to
  `docs/CLI.md` and development notes moved to `docs/DEVELOPMENT.md`.
- Hardened frame staging, assignment-cache validation, gap math, and web
  progress reporting.

## Install and run

Without a terminal, download the repository ZIP and double-click the launcher
for your system (`start.bat`, `start.command`, or `./start.sh`).

With uv:

```bash
uvx --from "allrgb-foundhidden[web,ffmpeg]" foundhidden-web --open
```

CLI:

```bash
uvx --from "allrgb-foundhidden[web,ffmpeg]" foundhidden --help
```

See `CHANGELOG.md` for the complete list of changes and `docs/CLI.md` for full
command reference.
