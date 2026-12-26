# CLI reference

`foundhidden` is the primary command. `jesen` and `obama` remain compatibility
aliases for existing scripts and the source video's title. `python -m allrgb`
runs the same CLI from a checkout or an install.

If you use the downloaded repository, the launchers set up an environment for
you; for direct CLI use install with:

```bash
pip install '.[web,ffmpeg]'        # from a checkout
# or, once published: uvx --from "allrgb-foundhidden[web,ffmpeg]" foundhidden ...
```

The `[ffmpeg]` extra pulls `imageio-ffmpeg`, whose wheels bundle GPL FFmpeg
builds; see the License and attribution section of the README for how to use a
system ffmpeg or `FOUNDHIDDEN_FFMPEG` instead.

## Web UI command

For a checkout or an installed environment, start the local server directly:

```bash
foundhidden-web --open              # http://127.0.0.1:8765
python -m allrgb.web --open        # same from a checkout
foundhidden-web --port 9000 --data-dir ~/.foundhidden
foundhidden-web --host 0.0.0.0      # only if you intentionally want LAN access
```

| Flag | Meaning |
| --- | --- |
| `--host HOST` | Bind address; default `127.0.0.1` (local only). |
| `--port PORT` | Port; default `8765`. |
| `--data-dir PATH` | Job storage; default `~/.foundhidden` (`FOUNDHIDDEN_WEB_DATA` overrides). |
| `--open` | Open the UI in the default browser. |

## Examples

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

# still image only (skips frame rendering and video encoding)
foundhidden --target examples/target.png --bits 12 --frames 0 --out still

# pixel-perfect poster for sharing (nearest-neighbor, no blur)
foundhidden --target examples/target.png --bits 12 --frames 0 \
      --poster-scale 32 --out poster

# seamless loop for GIF / short-form video
foundhidden --target examples/target.png --bits 12 --size 64 \
      --lambda 0.5 --frames 30 --loop pingpong --out loop

# batch a directory; writes <out>/<stem>/ plus contact_sheet.png and batch.json
foundhidden --target examples/ --bits 12 --size 64 --frames 0 --out batch-out
```

The assignment is cached in `out/assignment.npz` (or
`assignment_approx.npz`). Changing physics, frame count, or rendering reuses
it; use `--no-cache` to force a fresh solve.

If `--target` is a directory, every supported image runs in its own
subdirectory and the batch emits `contact_sheet.png` plus `batch.json`.
Failures do not stop the batch; the command exits non-zero if any image
failed. `--load` / `--save-assignment` are rejected in batch mode because a
shared assignment path is ambiguous.

## All flags

| Flag | Meaning |
| --- | --- |
| `--help` | Print usage and exit. |
| `--target PATH` | Target image, or a directory for batch mode (required). |
| `--source auto\|PATH` | `auto` = all-colors source; a path uses that image's colors. |
| `--bits 12\|14` | Color cube size; default 12. |
| `--size N` | Grid side; default 64 for 12-bit, 128 for 14-bit. |
| `--crop x0,y0,x1,y1` | Crop before resizing. |
| `--out PATH` | Output directory; default `foundhidden_out/` (in batch mode, root for per-image subdirectories). |
| `--lambda FLOAT\|auto` | Movement penalty; default 0.5. |
| `--move-target FLOAT` | Mean squared movement target for `--lambda auto`. |
| `--solver auto\|exact\|dense\|approx` | Default `auto`; `exact` is an alias for `auto` (dense LAP). `sparse` is rejected for photo costs. |
| `--color-space srgb\|oklab` | Default `srgb`. |
| `--frames N`, `--fps N` | Animation length and frame rate. |
| `--loop off\|pingpong` | `pingpong` appends interior frames in reverse for a seamless loop. |
| `--poster-scale N` | Export `poster.png` at N× native size (1–64), nearest-neighbor. |
| `--render square\|voronoi` | Cell style. |
| `--voronoi-backend kdtree\|scipy` | Voronoi renderer backend; default `kdtree`. |
| `--supersample N` | kdtree Voronoi supersampling; default off. |
| `--pix-fmt yuv420p\|yuv444p` | MP4 pixel format; default `yuv420p`. |
| `--load PATH`, `--load-assignment PATH` | Explicit assignment cache to load (`--load-assignment` is an alias). |
| `--save-assignment PATH` | Explicit path to write the assignment cache. |
| `--no-cache` | Disable automatic cache read/write. |
| `--keep-frames` | Keep intermediate rendered frames in `out/frames/`. |
| `--force` | Run even if the memory guard trips. |
| `--report-gap` | Also solve exact and report the approximate gap. |
| `--dry-run` | Print the plan, cache decision, and resource estimates; in batch mode, list targets without running. |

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

## Migrating from Jesen

The distribution is now `allrgb-foundhidden` 3.1.0. If an older install exists:

```bash
pip uninstall allrgb-jesen
pip install '.[web]'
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
