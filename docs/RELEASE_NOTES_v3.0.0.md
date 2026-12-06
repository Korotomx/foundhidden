# FoundHidden 3.0.0

FoundHidden 3.0.0 is the first release under the project's new name. It keeps
the all-colors assignment engine and turns the local web UI into a pixel space
observatory with live previews, custom parameter work, shareable presets, and
comparison tools.

## Highlights

- **One name:** `allrgb-foundhidden` 3.0.0, with `foundhidden` and
  `foundhidden-web` commands. The old `jesen`, `jesen-web`, and `obama` commands
  still work. Outputs are now `foundhidden.mp4` and `foundhidden.gif`; older
  runs still resolve their `obama_phase1.*` files in the web UI.
- **Pixel observatory:** Fusion Pixel Font, a pixel starfield and Gargantua,
  a solid workbench, segmented gravity progress, and a 2× lattice.
- **Your parameters:** all run parameters are visible and editable. Presets
  fill starting values; any edit becomes an explicit custom configuration.
- **Your presets:** save, rename, delete, set a default, and import/export
  named configurations. Built-in presets stay read-only.
- **Preview before the wait:** a 32×32 live preview, a λ tradeoff curve, and a
  spring/repulsion particle preview.
- **See the result:** target↔final and source↔final comparison sliders,
  keyboard and touch support, metrics, and downloads.
- **Approximate runs keep a perfect matching:** custom sources with repeated
  colors no longer hit the old 4096-pair repair cap; exact repair now covers
  up to 8192 pairs and a greedy fallback completes anything larger.

## Install

Requirements: Python 3.10+ and `ffmpeg`/`ffprobe` on `PATH`.

```bash
pip install -e '.[web]'
foundhidden-web
```

Open <http://127.0.0.1:8765/>. For the full development setup:

```bash
pip install -e '.[web,dev]'
python -m unittest discover -s tests -v
```

## Upgrade from Jesen

The new distribution is named `allrgb-foundhidden`.

```bash
pip uninstall allrgb-jesen
pip install -e '.[web]'
```

- New data directory: `~/.foundhidden`.
- New environment variables: `FOUNDHIDDEN_WEB_DATA`, `FOUNDHIDDEN_PROGRESS`.
- Old `~/.jesen-web`, `JESEN_WEB_DATA`, and `JESEN_PROGRESS` are still read.
- On first default startup, old runs are copied into the new data directory.
  The old tree is kept as a backup, and the migration is idempotent.
- Old runs are not deleted.

## Tag

`foundhidden-v3.0.0`

## Known limitations

- 14-bit exact assignment still needs about 24 minutes and 4.6 GB on the first
  solve. Use the assignment cache or the approximate solver for quick runs.
- 24-bit exact assignment is out of scope.
- The web comparison for a run without a custom source uses the default
  all-colors source. Runs created before 3.0.0 may not have a stored target
  artifact, so target↔final comparison can be unavailable for those runs.
- The font is bundled under the SIL Open Font License 1.1; see
  `allrgb/web/static/fonts/OFL.txt` and `LICENSES/`.
