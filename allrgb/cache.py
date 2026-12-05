"""Save and load an assignment together with its parameters."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np

from .assign import Assignment

CACHE_VERSION = 1


def target_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_digest(source: str) -> str:
    if source == "auto":
        return "auto"
    path = Path(source)
    return target_digest(path) if path.exists() else str(source)


def cache_key(
    target_path: Path,
    crop: tuple[int, int, int, int] | None,
    bits: int,
    size: int,
    lam: float,
    color_space: str = "srgb",
    solver: str = "exact",
    source: str = "auto",
) -> dict:
    return {
        "version": CACHE_VERSION,
        "target_hash": target_digest(target_path),
        "source": source_digest(source),
        "crop": list(crop) if crop is not None else None,
        "bits": bits,
        "size": size,
        "lambda": lam,
        "color_space": color_space,
        "solver": solver,
    }


def save_assignment(path: Path, result: Assignment, key: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    meta = dict(
        key,
        mse=float(result.mse),
        greedy_mse=None if result.greedy_mse is None else float(result.greedy_mse),
        objective=float(result.objective),
    )
    with open(tmp, "wb") as f:
        np.savez_compressed(
            f,
            target_to_color=result.target_to_color.astype(np.int32),
            goal_pos=result.goal_pos.astype(np.float32),
            final_img=result.final_img.astype(np.uint8),
            meta=np.array(json.dumps(meta, sort_keys=True)),
        )
    os.replace(tmp, path)


def read_meta(path: Path) -> dict:
    with np.load(path, allow_pickle=False) as data:
        return json.loads(str(data["meta"].item()))


def load_assignment(path: Path) -> tuple[Assignment, dict]:
    with np.load(path, allow_pickle=False) as data:
        meta = json.loads(str(data["meta"].item()))
        result = Assignment(
            target_to_color=data["target_to_color"].astype(np.int32),
            goal_pos=data["goal_pos"].astype(np.float32),
            final_img=data["final_img"].astype(np.uint8),
            mse=float(meta["mse"]),
            greedy_mse=None if meta.get("greedy_mse") is None else float(meta["greedy_mse"]),
            objective=float(meta.get("objective", float("nan"))),
        )
    return result, meta


def mismatch(meta: dict, key: dict) -> str | None:
    for name, expected in key.items():
        if meta.get(name) != expected:
            return f"{name} differs (cached {meta.get(name)!r}, requested {expected!r})"
    return None
