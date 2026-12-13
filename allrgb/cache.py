"""Save and load an assignment together with its parameters."""
from __future__ import annotations

import hashlib
import json
import math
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


def _parse_meta(data) -> dict:
    if "meta" not in data.files:
        raise ValueError("missing meta")
    raw = data["meta"]
    if not isinstance(raw, np.ndarray):
        raise ValueError("meta is not an array")
    meta = json.loads(str(raw.item()))
    if not isinstance(meta, dict):
        raise ValueError("meta must be a JSON object")
    if type(meta.get("size")) is not int or meta["size"] <= 0:
        raise ValueError("meta.size must be a positive integer")
    return meta


def read_meta(path: Path) -> dict:
    try:
        with np.load(path, allow_pickle=False) as data:
            return _parse_meta(data)
    except Exception as exc:
        raise ValueError(f"cannot read meta: {exc}") from exc


def validate_assignment(path: Path, meta: dict, *, arrays: dict | None = None) -> str | None:
    """Return an error reason, optionally retaining validated arrays for loading."""
    try:
        with np.load(path, allow_pickle=False) as data:
            stored = _parse_meta(data)
            if not isinstance(meta, dict) or stored["size"] != meta.get("size"):
                return "meta.size differs from archive"
            size = stored["size"]
            n = size * size
            members = {}
            for name in ("target_to_color", "goal_pos", "final_img"):
                if name not in data.files:
                    return f"missing {name}"
                member = data[name]
                if not isinstance(member, np.ndarray):
                    return f"{name} is not an array"
                members[name] = member

        colors = members["target_to_color"]
        goals = members["goal_pos"]
        image = members["final_img"]
        if colors.shape != (n,) or colors.dtype.kind not in "iu":
            return f"target_to_color must be an integer array of shape ({n},)"
        if colors.min() < 0 or colors.max() >= n:
            return f"target_to_color values must be in [0, {n})"
        if np.unique(colors).size != n:
            return "target_to_color contains duplicates"
        if goals.shape != (n, 2) or goals.dtype.kind not in "iuf":
            return f"goal_pos must be a numeric array of shape ({n}, 2)"
        with np.errstate(over="ignore"):
            goals = goals.astype(np.float32, copy=False)
        if not np.isfinite(goals).all():
            return f"goal_pos must contain finite coordinates of shape ({n}, 2)"
        if image.shape != (size, size, 3) or image.dtype != np.uint8:
            return f"final_img must be uint8 of shape ({size}, {size}, 3)"
        for name in ("mse", "objective", "greedy_mse"):
            value = stored.get(name)
            if name == "greedy_mse" and value is None:
                continue
            try:
                if not math.isfinite(float(value)):
                    return f"{name} must be finite"
            except (TypeError, ValueError, OverflowError):
                return f"{name} must be finite"
        if arrays is not None:
            arrays.update(target_to_color=colors, goal_pos=goals, final_img=image)
        return None
    except Exception as exc:
        return f"invalid archive: {exc}"


def load_assignment(path: Path) -> tuple[Assignment, dict]:
    meta = read_meta(path)
    arrays = {}
    reason = validate_assignment(path, meta, arrays=arrays)
    if reason:
        raise ValueError(reason)
    try:
        result = Assignment(
            target_to_color=arrays["target_to_color"].astype(np.int32, copy=False),
            goal_pos=arrays["goal_pos"],
            final_img=arrays["final_img"],
            mse=float(meta["mse"]),
            greedy_mse=None if meta.get("greedy_mse") is None else float(meta["greedy_mse"]),
            objective=float(meta["objective"]),
        )
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"invalid assignment metrics: {exc}") from exc
    return result, meta


def mismatch(meta: dict, key: dict) -> str | None:
    for name, expected in key.items():
        if meta.get(name) != expected:
            return f"{name} differs (cached {meta.get(name)!r}, requested {expected!r})"
    return None
