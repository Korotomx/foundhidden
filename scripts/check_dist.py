#!/usr/bin/env python3
"""Assert that built wheels and sdists contain the runnable web UI."""
from __future__ import annotations

import sys
import tarfile
import zipfile
from pathlib import Path

REQUIRED = [
    "allrgb/web/static/index.html",
    "allrgb/web/static/style.css",
    "allrgb/web/static/app.js",
    "allrgb/web/static/space.js",
    "allrgb/web/presets.py",
    "allrgb/web/preview.py",
    "allrgb/web/static/fonts/OFL.txt",
    "allrgb/web/static/fonts/README.md",
    "allrgb/web/static/fonts/fusion-pixel-8px-proportional-zh_hans.otf.woff2",
    "allrgb/web/static/fonts/fusion-pixel-10px-proportional-zh_hans.otf.woff2",
    "allrgb/web/static/fonts/fusion-pixel-12px-proportional-zh_hans.otf.woff2",
    "allrgb/web/static/fonts/LICENSES/ark-pixel/OFL.txt",
    "allrgb/web/static/fonts/LICENSES/boutique-bitmap-7x7/OFL.txt",
    "allrgb/web/static/fonts/LICENSES/boutique-bitmap-9x9/OFL.txt",
    "allrgb/web/static/fonts/LICENSES/cubic-11/OFL.txt",
    "allrgb/web/static/fonts/LICENSES/galmuri/LICENSE.txt",
    "allrgb/web/static/fonts/LICENSES/misaki/misaki.txt",
    "allrgb/web/static/fonts/LICENSES/miseki-bitmap/LICENSE.txt",
]

ENTRY_POINTS = ("foundhidden", "foundhidden-web", "jesen", "jesen-web", "obama")


def archive_names(path: Path) -> list[str]:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            return archive.namelist()
    with tarfile.open(path, "r:gz") as archive:
        return archive.getnames()


def has(names: list[str], required: str) -> bool:
    return any(name == required or name.endswith("/" + required) for name in names)


def check_required(path: Path, names: list[str]) -> list[str]:
    return [required for required in REQUIRED if not has(names, required)]


def read_member(path: Path, suffix: str) -> str:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.endswith(suffix):
                    return archive.read(name).decode("utf-8", errors="replace")
    else:
        with tarfile.open(path, "r:gz") as archive:
            for member in archive.getmembers():
                if member.name.endswith(suffix) and member.isfile():
                    extracted = archive.extractfile(member)
                    if extracted is not None:
                        return extracted.read().decode("utf-8", errors="replace")
    return ""


def check_wheel_metadata(path: Path) -> list[str]:
    errors = []
    metadata = read_member(path, ".dist-info/METADATA")
    if "Name: allrgb-foundhidden" not in metadata:
        errors.append("METADATA is missing the distribution name")
    if "Version: 3.1.0" not in metadata:
        errors.append("METADATA is missing version 3.1.0")
    if "Provides-Extra: ffmpeg" not in metadata:
        errors.append("METADATA is missing the ffmpeg extra")
    if 'imageio-ffmpeg>=0.5; extra == "ffmpeg"' not in metadata:
        errors.append("METADATA is missing the optional imageio-ffmpeg dependency")
    entry_points = read_member(path, ".dist-info/entry_points.txt")
    for name in ENTRY_POINTS:
        if f"{name} =" not in entry_points:
            errors.append(f"entry_points.txt is missing {name}")
    return errors


def main(argv: list[str]) -> int:
    dist = Path(argv[1] if len(argv) > 1 else "dist")
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    if not wheels or not sdists:
        print(f"missing wheel or sdist in {dist}", file=sys.stderr)
        return 1

    failed = False
    for path in [*wheels, *sdists]:
        names = archive_names(path)
        missing = check_required(path, names)
        if missing:
            failed = True
            print(f"{path.name}: missing {len(missing)} required file(s)")
            for item in missing:
                print(f"  - {item}")
        else:
            print(f"{path.name}: assets OK")
        if path.suffix == ".whl":
            errors = check_wheel_metadata(path)
            if errors:
                failed = True
                for error in errors:
                    print(f"{path.name}: {error}")
            else:
                print(f"{path.name}: metadata OK")

    if failed:
        return 1
    print("distribution assets and entry points are complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
