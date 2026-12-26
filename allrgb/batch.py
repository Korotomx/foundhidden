"""Process a directory using isolated single-image CLI runs."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}


def find_images(directory: Path) -> list[Path]:
    return sorted(
        path for path in directory.iterdir()
        if not path.name.startswith(".") and path.suffix.lower() in EXTENSIONS and path.is_file()
    )


def unique_out_dir(root: Path, stem: str, used: set[str]) -> Path:
    name = stem
    suffix = 2
    while name in used:
        name = f"{stem}-{suffix}"
        suffix += 1
    used.add(name)
    return root / name


def strip_target_out(argv: list[str]) -> list[str]:
    shared = []
    tokens = iter(argv)
    for token in tokens:
        if token in ("--target", "--out"):
            next(tokens, None)
        elif not token.startswith(("--target=", "--out=")):
            shared.append(token)
    return shared


def _contact_sheet(root: Path, records: list[dict]) -> None:
    cell, gap, label = 256, 16, 24
    columns = min(4, len(records))
    rows = (len(records) + columns - 1) // columns
    size = (columns * (cell + gap) + gap, rows * (cell + label + gap) + gap)
    sheet = Image.new("RGB", size, "#202020")
    for index, record in enumerate(records):
        stem = Path(record["image"]).stem
        tile = Image.new("RGB", (cell, cell + label), "#303030")
        draw = ImageDraw.Draw(tile)
        if record["returncode"]:
            draw.text((cell // 2, cell // 2), "FAILED", fill="red", anchor="mm")
        else:
            with Image.open(Path(record["out"]) / f"final_{stem}.png") as final:
                tile.paste(final.resize((cell, cell)), (0, 0))
        draw.text((6, cell + 4), stem, fill="white")
        row, col = divmod(index, columns)
        sheet.paste(tile, (gap + col * (cell + gap), gap + row * (cell + label + gap)))
    sheet.save(root / "contact_sheet.png")


def run_batch(args: argparse.Namespace, raw_argv: list[str]) -> int:
    images = find_images(args.target)
    if not images:
        print(f"No images found in {args.target}", file=sys.stderr)
        return 2

    shared = strip_target_out(raw_argv)
    used = {"batch.json", "contact_sheet.png"}
    records = []
    for image in images:
        out = unique_out_dir(args.out, image.stem, used)
        if args.dry_run:
            print(f"{image} -> {out}")
            continue

        out.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            [sys.executable, "-m", "allrgb", *shared, "--target", str(image), "--out", str(out)],
            capture_output=True, text=True,
        )
        status = "OK"
        if result.returncode:
            status = "FAILED"
            if result.stderr.strip():
                last_error = result.stderr.strip().splitlines()[-1]
                status += f": {last_error}"
                print(f"error: {image.name}: {last_error}", file=sys.stderr)
        print(f"{image.name} -> {out} | {status}", flush=True)
        metrics = out / "metrics.json"
        records.append({
            "image": str(image), "out": str(out), "returncode": result.returncode,
            "metrics": str(metrics) if metrics.is_file() else None,
        })

    if args.dry_run:
        return 0

    ok = sum(record["returncode"] == 0 for record in records)
    failed = len(records) - ok
    summary = {"targets": len(images), "ok": ok, "failed": failed, "results": records}
    (args.out / "batch.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    _contact_sheet(args.out, records)
    return 1 if failed else 0
