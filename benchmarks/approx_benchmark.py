"""Benchmark the approximate solver and optionally compare it with exact LAP."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from allrgb.approx import solve_approx  # noqa: E402
from allrgb.assign import solve_assignment  # noqa: E402
from allrgb.cli import load_target, parse_crop  # noqa: E402
from allrgb.colors import make_all_colors  # noqa: E402
from allrgb.config import DEFAULT_CROP  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--bits", type=int, default=14)
    parser.add_argument("--size", type=int, default=None)
    parser.add_argument("--crop", default=None)
    parser.add_argument("--lambda", dest="lam", type=float, default=0.5)
    parser.add_argument("--color-space", choices=("srgb", "oklab"), default="srgb")
    parser.add_argument("--exact", action="store_true", help="also run exact LAP")
    parser.add_argument("--cpu", action="store_true", help="force the CPU path")
    args = parser.parse_args()

    size = args.size if args.size is not None else (64 if args.bits == 12 else 128)
    crop = parse_crop(args.crop) if args.crop else None
    if crop is None and args.target.name.startswith(
        ("jesen_meme_target", "jensen_huang_target")
    ):
        crop = DEFAULT_CROP
    target = load_target(args.target, crop, size)
    _, colors, _ = make_all_colors(args.bits, size)

    result, info = solve_approx(
        colors, target, args.lam,
        color_space=args.color_space, use_gpu=not args.cpu,
    )
    report = {
        "bits": args.bits,
        "size": size,
        "lambda": args.lam,
        "color_space": args.color_space,
        "crop": list(crop) if crop is not None else None,
        "mse": result.mse,
        "objective": result.objective,
        **info,
    }
    if args.exact:
        exact = solve_assignment(
            colors, target, args.lam, color_space=args.color_space
        )
        report["exact_objective"] = exact.objective
        report["gap_percent"] = 100.0 * (result.objective / exact.objective - 1.0)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
