"""Command-line interface for the FoundHidden algorithm."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys

try:
    import resource
except ImportError:  # pragma: no cover - Windows has no resource module
    resource = None
import tempfile
import time
import uuid
from pathlib import Path

import numpy as np
from PIL import Image

from . import batch
from .animate import simulate
from .approx import ApproxRepairError, solve_approx
from .assign import Assignment, normalized_grid, solve_assignment
from .cache import cache_key, load_assignment, mismatch, read_meta, save_assignment
from .color import srgb_to_oklab
from .colors import make_all_colors
from .config import DEFAULT_CROP, DEFAULT_OUT, GIF_NAME, VIDEO_NAME, Config
from .encode import FFmpegNotFoundError, encode_gif, encode_mp4
from .render import render_frames, save_static


def progress_path() -> str | None:
    """Return the progress file path, preferring the FoundHidden name."""
    return os.environ.get("FOUNDHIDDEN_PROGRESS") or os.environ.get("JESEN_PROGRESS")


def emit_progress(stage: str, **fields) -> None:
    """Write an atomic stage marker for the web UI.

    Inactive unless FOUNDHIDDEN_PROGRESS or the legacy JESEN_PROGRESS is set,
    so the CLI behaves exactly as before for normal command-line use.
    """
    path = progress_path()
    if not path:
        return
    payload = {"stage": stage, "time": time.time(), **fields}
    try:
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.replace(tmp, path)
    except OSError:
        pass


def parse_crop(text: str) -> tuple[int, int, int, int]:
    parts = text.split(",")
    if len(parts) != 4:
        raise ValueError("expected x0,y0,x1,y1")
    try:
        return tuple(int(p) for p in parts)  # type: ignore[return-value]
    except ValueError as exc:
        raise ValueError("crop values must be integers") from exc


def load_target(path: Path, crop: tuple[int, int, int, int] | None, size: int) -> np.ndarray:
    try:
        img = Image.open(path).convert("RGB")
    except Exception as exc:
        raise ValueError(f"cannot open target image: {path}") from exc
    w, h = img.size
    if crop is None:
        side = min(w, h)
        x0, y0 = (w - side) // 2, (h - side) // 2
        x1, y1 = x0 + side, y0 + side
    else:
        x0, y0, x1, y1 = crop
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError(f"crop {crop} is outside the {w}x{h} target image")
    img = img.crop((x0, y0, x1, y1)).resize((size, size), Image.LANCZOS)
    return np.asarray(img, dtype=np.uint8)


def load_source(path: Path, size: int) -> tuple[np.ndarray, np.ndarray]:
    try:
        img = Image.open(path).convert("RGB")
    except Exception as exc:
        raise ValueError(f"cannot open source image: {path}") from exc
    img = img.resize((size, size), Image.LANCZOS)
    arr = np.asarray(img, dtype=np.uint8)
    return arr, arr.reshape(-1, 3).copy()


def relative_gap(approx_objective: float, exact_objective: float) -> float | None:
    if exact_objective == 0:
        return 0.0 if approx_objective == 0 else None
    return 100.0 * (approx_objective / exact_objective - 1.0)


def mean_movement(goal_pos: np.ndarray, size: int) -> float:
    src = normalized_grid(size)
    return float(np.mean(np.sum((goal_pos - src) ** 2, axis=1)))


def resolve_lambda(cfg: Config) -> tuple[float, dict]:
    """Resolve --lambda auto by matching a movement target on a reduced grid."""
    if not cfg.lambda_auto and cfg.move_target is None:
        return cfg.lam, {"lambda_mode": "manual"}

    reduced = min(cfg.size, 32)
    target_r = load_target(cfg.target, cfg.crop, reduced)
    _, colors_r, _ = make_all_colors(cfg.bits, reduced)

    reference = None
    if cfg.move_target is None:
        ref_result = solve_assignment(
            colors_r, target_r, 0.5,
            color_space="srgb", compute_greedy=False,
        )
        reference = mean_movement(ref_result.goal_pos, reduced)
        target_move = reference
    else:
        target_move = cfg.move_target

    def movement_at(lam: float) -> float:
        result = solve_assignment(
            colors_r, target_r, lam,
            color_space=cfg.color_space, compute_greedy=False,
        )
        return mean_movement(result.goal_pos, reduced)

    lo, hi = 1e-4, 20.0
    clamped = False
    if target_move >= movement_at(lo):
        lam = lo
        clamped = True
    elif target_move <= movement_at(hi):
        lam = hi
        clamped = True
    else:
        for _ in range(16):
            mid = (lo + hi) / 2.0
            if movement_at(mid) > target_move:
                lo = mid
            else:
                hi = mid
        lam = (lo + hi) / 2.0

    return lam, {
        "lambda_mode": "auto",
        "reference_movement": reference,
        "target_movement": target_move,
        "lambda_grid": reduced,
        "lambda_clamped": clamped,
    }


def available_ram_mb() -> float | None:
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    try:
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e6
    except (AttributeError, OSError, ValueError):
        return None


def cache_status(cfg: Config, key: dict, auto_path: Path) -> tuple[bool, str | None, str | None]:
    result, path, reason = _lookup_cache(cfg, key, auto_path)
    return result is not None, path, reason


def _lookup_cache(
    cfg: Config, key: dict, auto_path: Path,
) -> tuple[Assignment | None, str | None, str | None]:
    """Keep the validated assignment so a hit needs only one array read."""
    candidate = cfg.load_assignment
    if candidate is None:
        candidate = None if cfg.no_cache else auto_path
    if candidate is None:
        return None, None, None
    if not candidate.exists():
        return None, str(candidate), "missing"
    try:
        reason = mismatch(read_meta(candidate), key)
        if reason:
            return None, str(candidate), reason
        result, _ = load_assignment(candidate)
    except Exception as exc:
        return None, str(candidate), f"invalid cache: {exc}"
    return result, str(candidate), None


def peak_rss_mb() -> float:
    """Return peak RSS in MiB, or 0 where the platform cannot report it."""
    if resource is None:
        return 0.0
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes; Linux and the BSDs report KiB.
    divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
    return value / divisor


def build_parser() -> argparse.ArgumentParser:
    prog = Path(sys.argv[0]).name
    if prog not in {"foundhidden", "jesen", "obama"}:
        prog = "foundhidden"
    p = argparse.ArgumentParser(
        prog=prog,
        description="FoundHidden algorithm: turn an all-colors source into a target image.",
    )
    p.add_argument("--target", type=Path, required=True, help="target image or directory")
    p.add_argument("--source", default="auto", help="auto (all colors) or a path (ticket 02)")
    p.add_argument("--bits", type=int, default=12, help="12 (4-4-4) or 14 (5-5-4)")
    p.add_argument("--size", type=int, default=None,
                   help="output grid size (default 64 for 12-bit, 128 for 14-bit)")
    p.add_argument("--crop", default=None, help="crop box x0,y0,x1,y1")
    p.add_argument("--lambda", dest="lam", default="0.5",
                   help="movement penalty weight (default 0.5) or 'auto'")
    p.add_argument("--move-target", type=float, default=None,
                   help="target mean squared movement for --lambda auto")
    p.add_argument("--color-space", choices=("srgb", "oklab"), default="srgb")
    p.add_argument("--frames", type=int, default=150, help="forward animation frames")
    p.add_argument(
        "--loop", choices=("off", "pingpong"), default="off",
        help="pingpong appends the interior frames in reverse order",
    )
    p.add_argument("--poster-scale", type=int, help="export poster.png at 1–64 times native size")
    p.add_argument("--fps", type=int, default=30, help="animation fps (ticket 02)")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output directory")
    p.add_argument("--save-assignment", type=Path, default=None,
                   help="write the assignment here (default: out/assignment[_approx].npz)")
    p.add_argument("--load", "--load-assignment", type=Path, dest="load_assignment", default=None,
                   help="load an assignment file; fails if its parameters do not match")
    p.add_argument("--no-cache", action="store_true",
                   help="disable automatic assignment cache read/write")
    p.add_argument("--solver", choices=("auto", "exact", "dense", "sparse", "approx"),
                   default="auto", help="exact is an alias for auto (dense LAP)")
    p.add_argument("--report-gap", action="store_true",
                   help="also run exact LAP and report the approximate objective gap")
    p.add_argument("--render", choices=("square", "voronoi"), default="square")
    p.add_argument("--voronoi-backend", choices=("kdtree", "scipy"), default="kdtree")
    p.add_argument("--supersample", type=int, default=1,
                   help="Voronoi supersampling factor for kdtree (1 = off)")
    p.add_argument("--pix-fmt", choices=("yuv420p", "yuv444p"), default="yuv420p",
                   help="MP4 pixel format (yuv444p preserves chroma)")
    p.add_argument("--keep-frames", action="store_true", help="keep intermediate frames")
    p.add_argument("--force", action="store_true", help="run even if the memory guard trips")
    p.add_argument("--dry-run", action="store_true", help="validate and print the plan")
    return p


def _publish_frames(staged: Path, destination: Path, replace_existing: bool) -> None:
    if not replace_existing:
        os.replace(staged, destination)
        return

    backup = destination.with_name(f"frames.bak-{uuid.uuid4().hex}")
    os.replace(destination, backup)
    try:
        os.replace(staged, destination)
    except OSError:
        os.replace(backup, destination)
        raise
    shutil.rmtree(backup)


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    if args.target.is_dir():
        if args.load_assignment or args.save_assignment:
            parser.error("batch mode cannot share --load/--load-assignment or --save-assignment")
        return batch.run_batch(args, raw_argv)

    if not args.target.exists():
        parser.error(f"target not found: {args.target}")
    if args.bits not in (12, 14):
        parser.error("bits must be 12 or 14")
    size = args.size if args.size is not None else (64 if args.bits == 12 else 128)
    if size < 2:
        parser.error("size must be at least 2")
    capacity = 4096 if args.bits == 12 else 16384
    if size * size > capacity:
        max_side = 64 if args.bits == 12 else 128
        parser.error(f"{args.bits}-bit mode supports at most {max_side}x{max_side}")
    args.size = size
    if args.solver == "sparse":
        parser.error("sparse matching cannot guarantee a perfect matching on photo costs; use dense")
    solver_family = "approx" if args.solver == "approx" else "exact"
    solver_arg = "auto" if args.solver == "exact" else args.solver
    if args.source != "auto" and not Path(args.source).exists():
        parser.error(f"source not found: {args.source}")
    if args.frames < 0 or args.fps < 1:
        parser.error("frames must be non-negative and fps positive")
    if args.poster_scale is not None and not 1 <= args.poster_scale <= 64:
        parser.error("--poster-scale must be between 1 and 64")
    if args.supersample < 1:
        args.supersample = 1
    lambda_auto = str(args.lam).lower() == "auto"
    if lambda_auto:
        lam = 0.5
    else:
        try:
            lam = float(args.lam)
        except (TypeError, ValueError):
            parser.error("lambda must be a number or 'auto'")
    if not math.isfinite(lam) or lam < 0:
        parser.error("lambda must be a finite non-negative number or 'auto'")
    if args.move_target is not None and (
        not math.isfinite(args.move_target) or args.move_target < 0
    ):
        parser.error("move target must be a finite non-negative number")

    try:
        crop = parse_crop(args.crop) if args.crop else None
    except ValueError as exc:
        parser.error(f"invalid crop: {exc}")

    if crop is None and args.target.name.startswith(
        ("foundhidden_target", "jesen_meme_target", "jensen_huang_target")
    ):
        crop = DEFAULT_CROP
    if crop is None:
        try:
            with Image.open(args.target) as img:
                width, height = img.size
        except Exception:
            parser.error(f"cannot open target image: {args.target}")
        side = min(width, height)
        x0, y0 = (width - side) // 2, (height - side) // 2
        crop = (x0, y0, x0 + side, y0 + side)

    cfg = Config(
        target=args.target,
        source=args.source,
        bits=args.bits,
        size=args.size,
        crop=crop,
        lam=lam,
        lambda_auto=lambda_auto,
        move_target=args.move_target,
        frames=args.frames,
        loop_mode=args.loop,
        poster_scale=args.poster_scale,
        fps=args.fps,
        out=args.out,
        solver=solver_arg,
        render=args.render,
        voronoi_backend=args.voronoi_backend,
        supersample=args.supersample,
        pix_fmt=args.pix_fmt,
        color_space=args.color_space,
        save_assignment=args.save_assignment,
        load_assignment=args.load_assignment,
        no_cache=args.no_cache,
        keep_frames=args.keep_frames,
        dry_run=args.dry_run,
        force=args.force,
    )

    emit_progress("loading", bits=cfg.bits, size=cfg.size, solver=solver_family)

    try:
        target = load_target(cfg.target, cfg.crop, cfg.size)
    except ValueError as exc:
        if "crop" in str(exc).lower():
            parser.error(str(exc))
        print(f"error: {exc}", file=sys.stderr)
        return 1

    emit_progress("lambda", lambda_auto=cfg.lambda_auto, move_target=cfg.move_target)
    lam, lambda_info = resolve_lambda(cfg)

    n = cfg.size * cfg.size
    available = 4096 if cfg.bits == 12 else 16384
    matrix_mb = n * n * 8 / 1e6
    exact_min = 20.9 * (n / 4096) ** 3 / 60
    # Measured 4.18 GB at 16k; the factor 2 covers solver workspace/copies.
    exact_mb = matrix_mb * 2 + 300
    auto_cache = cfg.out / (
        "assignment.npz" if solver_family == "exact" else "assignment_approx.npz"
    )
    key = cache_key(
        cfg.target, cfg.crop, cfg.bits, cfg.size, lam,
        cfg.color_space, solver=solver_family, source=cfg.source,
    )
    if cfg.load_assignment is not None and not cfg.load_assignment.exists():
        parser.error(f"assignment cache not found: {cfg.load_assignment}")
    cached, cache_path, cache_reason = _lookup_cache(cfg, key, auto_cache)
    if cfg.load_assignment is not None and cache_reason is not None:
        parser.error(f"assignment cache mismatch: {cache_reason}")
    cache_hit = cached is not None
    report_gap = args.report_gap and solver_family == "approx"
    if cache_hit:
        estimated_lap_min, estimated_peak_mb = (exact_min, exact_mb) if report_gap else (0.0, 500.0)
    elif solver_family == "approx":
        estimated_lap_min = 0.5
        estimated_peak_mb = min(exact_mb, 3500.0)
        if report_gap:
            estimated_lap_min += exact_min
            estimated_peak_mb = max(estimated_peak_mb, exact_mb)
    else:
        estimated_lap_min, estimated_peak_mb = exact_min, exact_mb
    display_lap_min = round(estimated_lap_min, 2)
    if report_gap and display_lap_min == 0:
        display_lap_min = estimated_lap_min
    if cfg.dry_run:
        print(json.dumps({
            "bits": cfg.bits,
            "size": cfg.size,
            "crop": list(cfg.crop) if cfg.crop is not None else None,
            "colors_used": n,
            "available_colors": available,
            "subset": n < available,
            "solver": solver_family,
            "lambda": lam,
            "lambda_mode": lambda_info["lambda_mode"],
            "reference_movement": lambda_info.get("reference_movement"),
            "move_target": cfg.move_target,
            "color_space": cfg.color_space,
            "supersample": cfg.supersample,
            "pix_fmt": cfg.pix_fmt,
            "render_workers": -1,
            "cost_matrix_mb": round(matrix_mb, 1),
            "estimated_lap_min": display_lap_min,
            "estimated_peak_mb": round(estimated_peak_mb, 0),
            "cache_hit": cache_hit,
            "cache_path": cache_path,
            "cache_invalid_reason": cache_reason,
        }, ensure_ascii=False))
        return 0
    emit_progress(
        "assignment",
        lambda_=lam,
        lambda_mode=lambda_info["lambda_mode"],
        cache_hit=cache_hit,
        estimated_lap_min=display_lap_min,
    )
    free_mb = available_ram_mb()
    if free_mb is not None and estimated_peak_mb > free_mb * 0.9 and not cfg.force:
        parser.error(
            f"estimated peak {estimated_peak_mb:.0f} MB exceeds available "
            f"{free_mb:.0f} MB; use --force to try anyway"
        )

    started = time.perf_counter()
    if cfg.source == "auto":
        source, colors, meta = make_all_colors(cfg.bits, cfg.size)
    else:
        try:
            source, colors = load_source(Path(cfg.source), cfg.size)
        except ValueError as exc:
            parser.error(str(exc))
        meta = {
            "subset": False,
            "available_colors": int(len(np.unique(colors, axis=0))),
        }

    approx_info: dict = {}
    gap_info: dict = {}
    if cached is not None:
        result = cached
        lap_s = 0.0
        if cfg.save_assignment is not None:
            save_assignment(cfg.save_assignment, result, key)
            cache_path = str(cfg.save_assignment)
    else:
        if solver_family == "approx":
            try:
                result, approx_info = solve_approx(
                    colors, target, lam, color_space=cfg.color_space,
                )
            except ApproxRepairError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 1
            lap_s = float(approx_info["runtime_s"])
            if approx_info.get("backend") == "cpu" and approx_info.get("fallback_reason"):
                print(
                    "warning: approximate solver fell back to CPU "
                    f"({approx_info['fallback_reason']}); this run will be slower",
                    file=sys.stderr,
                )
        else:
            lap_started = time.perf_counter()
            result = solve_assignment(
                colors, target, lam, solver=cfg.solver,
                color_space=cfg.color_space,
            )
            lap_s = time.perf_counter() - lap_started
        save_to = cfg.save_assignment or auto_cache
        if not cfg.no_cache or cfg.save_assignment is not None:
            save_assignment(save_to, result, key)
            cache_path = str(save_to)
    if report_gap:
        exact = solve_assignment(
            colors, target, lam, solver=cfg.solver,
            color_space=cfg.color_space,
        )
        gap = relative_gap(float(result.objective), float(exact.objective))
        gap_info = {"exact_objective": float(exact.objective), "gap_percent": gap}
        if gap is None:
            gap_info["gap_note"] = "exact objective is zero; relative gap undefined"
    emit_progress(
        "assigned",
        lap_s=round(lap_s, 3),
        objective=float(result.objective),
        cache_hit=cache_hit,
        solver=solver_family,
    )
    paths = save_static(
        source, target, result.final_img, cfg.out, cfg.target.stem, poster_scale=cfg.poster_scale,
    )
    emit_progress("static")

    src_pos = normalized_grid(cfg.size)
    move_sq = np.sum((result.goal_pos - src_pos) ** 2, axis=1)
    movement = float(move_sq.mean())
    movement_median = float(np.median(move_sq))
    movement_p95 = float(np.percentile(move_sq, 95))
    final_ok = srgb_to_oklab(result.final_img.reshape(-1, 3))
    target_ok = srgb_to_oklab(target.reshape(-1, 3))
    oklab_error = float(np.linalg.norm(final_ok - target_ok, axis=1).mean())

    frames_written = 0
    render_s = 0.0
    render_stats: dict = {}
    if cfg.frames > 0:
        with tempfile.TemporaryDirectory(dir=cfg.out, prefix=".frames-tmp-") as tmp:
            frames_dir = Path(tmp)
            emit_progress("simulate", frames=cfg.frames)
            traj = simulate(src_pos, result.goal_pos, cfg.frames, cfg.physics)
            emit_progress("rendering", frames=cfg.frames)
            render_started = time.perf_counter()
            frames_written = render_frames(
                traj, colors, frames_dir,
                source_img=source, final_img=result.final_img,
                render=cfg.render, backend=cfg.voronoi_backend,
                supersample=cfg.supersample, workers=-1,
                stats=render_stats,
            )
            render_s = time.perf_counter() - render_started
            if render_stats.get("fallback"):
                print(
                    f"warning: scipy Voronoi fell back to kdtree on "
                    f"{render_stats['fallback']} frame(s)",
                    file=sys.stderr,
                )
            if render_stats.get("supersample_ignored"):
                print(
                    "warning: --supersample is only supported by the kdtree "
                    "Voronoi backend; rendering without it",
                    file=sys.stderr,
                )
            if (
                cfg.render == "voronoi"
                and frames_written
                and render_s * 1000 / frames_written > 1000
            ):
                hint = (
                    "try --voronoi-backend kdtree"
                    if cfg.voronoi_backend != "kdtree"
                    else "try fewer frames or a smaller canvas"
                )
                print(
                    f"warning: voronoi {cfg.voronoi_backend} is slow "
                    f"({render_s * 1000 / frames_written:.0f} ms/frame); {hint}",
                    file=sys.stderr,
                )
            if cfg.loop_mode == "pingpong" and cfg.frames > 2:
                for src_idx in range(cfg.frames - 2, 0, -1):
                    shutil.copyfile(
                        frames_dir / f"frame_{src_idx:04d}.png",
                        frames_dir / f"frame_{frames_written:04d}.png",
                    )
                    frames_written += 1

            emit_progress("encoding", frames=frames_written)
            try:
                encode_mp4(
                    frames_dir, cfg.out / VIDEO_NAME, cfg.fps,
                    pix_fmt=cfg.pix_fmt,
                )
                encode_gif(frames_dir, cfg.out / GIF_NAME, cfg.fps)
            except FFmpegNotFoundError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 1
            if cfg.keep_frames:
                destination = cfg.out / "frames"
                replace_existing = destination.is_symlink() or destination.exists()
                if replace_existing:
                    if (
                        destination.is_symlink()
                        or not destination.is_dir()
                        or any(
                            entry.is_symlink() or not entry.is_file()
                            or not entry.match("frame_*.png")
                            for entry in destination.iterdir()
                        )
                    ):
                        print(
                            f"error: refusing to replace {destination}: expected a "
                            "directory containing only regular frame_*.png files",
                            file=sys.stderr,
                        )
                        return 1
                try:
                    _publish_frames(frames_dir, destination, replace_existing)
                except OSError as exc:
                    print(f"error: failed to publish frames to {destination}: {exc}", file=sys.stderr)
                    return 1

    metrics = {
        "mse": result.mse,
        "greedy_mse": result.greedy_mse,
        "objective": result.objective,
        "solver": solver_family,
        "approx_backend": approx_info.get("backend"),
        "approx_eps": approx_info.get("eps"),
        "approx_iters": approx_info.get("iters"),
        "approx_k": approx_info.get("k"),
        "approx_unmatched": approx_info.get("unmatched"),
        "approx_repair_method": approx_info.get("repair_method"),
        "approx_repaired": approx_info.get("repaired"),
        "approx_runtime_s": approx_info.get("runtime_s"),
        "approx_fallback_reason": approx_info.get("fallback_reason"),
        "exact_objective": gap_info.get("exact_objective"),
        "objective_gap_percent": gap_info.get("gap_percent"),
        **({"gap_note": gap_info["gap_note"]} if "gap_note" in gap_info else {}),
        "n": n,
        "bits": cfg.bits,
        "size": cfg.size,
        "lambda": lam,
        "lambda_mode": lambda_info["lambda_mode"],
        "reference_movement": lambda_info.get("reference_movement"),
        "move_target": cfg.move_target,
        "color_space": cfg.color_space,
        "subset": meta["subset"],
        "available_colors": meta["available_colors"],
        "source": cfg.source,
        "frames": cfg.frames,
        "loop": cfg.loop_mode,
        "output_frames": frames_written,
        "fps": cfg.fps,
        "movement": movement,
        "movement_median": movement_median,
        "movement_p95": movement_p95,
        "rmse": float(np.sqrt(result.mse)),
        "oklab_error": oklab_error,
        "unique_colors": int(len(np.unique(colors, axis=0))),
        "lap_s": round(lap_s, 3),
        "final_hash": hashlib.sha256(result.final_img.tobytes()).hexdigest(),
        "cache_hit": cache_hit,
        "cache_path": cache_path,
        "cache_invalid_reason": cache_reason,
        "peak_rss_mb": round(peak_rss_mb(), 1),
        "render": cfg.render,
        "render_backend": cfg.voronoi_backend if cfg.render == "voronoi" else "square",
        "supersample": cfg.supersample,
        "pix_fmt": cfg.pix_fmt,
        "render_workers": -1,
        "render_supersample_ignored": bool(render_stats.get("supersample_ignored")),
        "render_backend_used": (
            "scipy"
            if render_stats.get("scipy", 0) and not render_stats.get("fallback", 0)
            else "kdtree"
            if render_stats.get("kdtree", 0) or render_stats.get("fallback", 0)
            else ("square" if cfg.render == "square" else cfg.voronoi_backend)
        ),
        "render_fallback": render_stats.get("fallback", 0),
        "render_s": round(render_s, 3),
        "render_ms_per_frame": round(render_s * 1000 / cfg.frames, 2) if cfg.frames else 0.0,
        "elapsed_s": round(time.perf_counter() - started, 3),
    }
    (cfg.out / "metrics.json").write_text(
        json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    emit_progress("done", elapsed_s=metrics["elapsed_s"])

    anim = f" | {frames_written} frames" if frames_written else ""
    greedy = (
        f"{result.greedy_mse:.1f}" if result.greedy_mse is not None else "n/a"
    )
    print(
        f"wrote {paths['final']} | MSE {result.mse:.1f} "
        f"(greedy {greedy}){anim} | {metrics['elapsed_s']}s"
    )
    return 0


def entry() -> None:
    """Console-script entry point."""
    raise SystemExit(main())
