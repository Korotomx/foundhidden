"""Fast 32x32 previews for the FoundHidden web UI.

Previews never touch the job queue or the assignment cache. They reuse the
same color/assignment code at a small grid, and cache results by image content
plus configuration.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import math
import threading
import time
from collections import OrderedDict
from typing import Any

import numpy as np
from PIL import Image

from ..approx import solve_approx
from ..assign import normalized_grid, solve_assignment
from ..colors import make_all_colors
from .jobs import WebConfig, normalize_image

PREVIEW_SIZE = 32
CACHE_SIZE = 64
TRADEOFF_CACHE_SIZE = 32
MAX_WORKERS = 2
TRADEOFF_LAMBDAS = (0.0, 0.1, 0.5, 2.0, 8.0)


class PreviewBusy(RuntimeError):
    """Too many preview computations are already in flight."""


class PreviewError(RuntimeError):
    """A preview could not be produced."""


_GPU_STATE: bool | None = None
_GPU_LOCK = threading.Lock()
_WARM_STARTED = False


def gpu_available() -> bool:
    global _GPU_STATE
    if _GPU_STATE is None:
        with _GPU_LOCK:
            if _GPU_STATE is None:
                try:
                    import cupy  # noqa: F401
                except Exception:
                    _GPU_STATE = False
                else:
                    _GPU_STATE = True
    return _GPU_STATE


def _warm_gpu_once() -> None:
    global _WARM_STARTED
    if _WARM_STARTED or not gpu_available():
        return
    with _GPU_LOCK:
        if _WARM_STARTED:
            return
        _WARM_STARTED = True

    def warm() -> None:
        try:
            image, colors, _ = make_all_colors(12, 16)
            solve_approx(colors, np.asarray(image, dtype=np.uint8), 0.5)
        except Exception:
            pass

    threading.Thread(target=warm, daemon=True).start()


def _solve_for_calibration(
    colors: np.ndarray,
    target: np.ndarray,
    lam: float,
    color_space: str,
    use_approx: bool,
):
    if use_approx:
        try:
            result, _ = solve_approx(colors, target, lam, color_space=color_space)
            return result
        except Exception:
            pass
    return solve_assignment(
        colors, target, lam, color_space=color_space, compute_greedy=False
    )


def mean_movement(goal_pos: np.ndarray, size: int) -> float:
    source = normalized_grid(size)
    return float(np.mean(np.sum((goal_pos - source) ** 2, axis=1)))


def _resize_png(png: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(png)) as image:
        resized = image.convert("RGB").resize(
            (PREVIEW_SIZE, PREVIEW_SIZE), Image.Resampling.LANCZOS
        )
    return np.asarray(resized, dtype=np.uint8)


def _data_url(image: np.ndarray) -> str:
    buffer = io.BytesIO()
    Image.fromarray(image).save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _resolve_lambda(
    colors: np.ndarray,
    target: np.ndarray,
    requested: float | str,
    color_space: str,
    use_approx: bool = False,
) -> tuple[float, str]:
    if requested != "auto":
        return float(requested), "manual"

    reference = _solve_for_calibration(
        colors, target, 0.5, color_space, use_approx
    )
    target_move = mean_movement(reference.goal_pos, PREVIEW_SIZE)
    low, high = 1e-4, 20.0

    def movement_at(lam: float) -> float:
        result = _solve_for_calibration(
            colors, target, lam, color_space, use_approx
        )
        return mean_movement(result.goal_pos, PREVIEW_SIZE)

    if target_move >= movement_at(low):
        return low, "auto"
    if target_move <= movement_at(high):
        return high, "auto"
    for _ in range(12):
        middle = (low + high) / 2
        if movement_at(middle) > target_move:
            low = middle
        else:
            high = middle
    return (low + high) / 2, "auto"


def _cache_key(
    target_png: bytes,
    source_png: bytes | None,
    config: WebConfig,
    prefix: str = "preview",
) -> str:
    digest = hashlib.sha256()
    digest.update(prefix.encode("ascii"))
    digest.update(b"\0")
    digest.update(target_png)
    digest.update(b"\0")
    if source_png is not None:
        digest.update(source_png)
    digest.update(b"\0")
    digest.update(
        f"{config.bits}|{config.solver}|{config.lam}|{config.color_space}".encode("utf-8")
    )
    return digest.hexdigest()


class PreviewService:
    def __init__(self) -> None:
        self._slots = threading.BoundedSemaphore(MAX_WORKERS)
        self._cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._tradeoff_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.RLock()
        _warm_gpu_once()

    def preview(
        self,
        target_bytes: bytes,
        source_bytes: bytes | None,
        config: WebConfig,
    ) -> dict[str, Any]:
        target_png = normalize_image(target_bytes, "target image")
        source_png = (
            normalize_image(source_bytes, "source image")
            if source_bytes is not None
            else None
        )
        key = _cache_key(target_png, source_png, config, prefix="preview")
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                result = copy.deepcopy(cached)
                result["cached"] = True
                result["compute_ms"] = result["elapsed_ms"]
                result["elapsed_ms"] = 0.0
                return result

        if not self._slots.acquire(timeout=2.0):
            raise PreviewBusy("preview service is busy; try again")
        try:
            result = self._compute(target_png, source_png, config)
        finally:
            self._slots.release()

        with self._lock:
            self._cache[key] = copy.deepcopy(result)
            self._cache.move_to_end(key)
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return result

    def tradeoff(
        self,
        target_bytes: bytes,
        source_bytes: bytes | None,
        config: WebConfig,
    ) -> dict[str, Any]:
        target_png = normalize_image(target_bytes, "target image")
        source_png = (
            normalize_image(source_bytes, "source image")
            if source_bytes is not None
            else None
        )
        key = _cache_key(target_png, source_png, config, prefix="tradeoff")
        with self._lock:
            cached = self._tradeoff_cache.get(key)
            if cached is not None:
                self._tradeoff_cache.move_to_end(key)
                result = copy.deepcopy(cached)
                result["cached"] = True
                result["compute_ms"] = result["elapsed_ms"]
                result["elapsed_ms"] = 0.0
                return result

        if not self._slots.acquire(timeout=2.0):
            raise PreviewBusy("preview service is busy; try again")
        try:
            result = self._compute_tradeoff(target_png, source_png, config)
        finally:
            self._slots.release()

        with self._lock:
            self._tradeoff_cache[key] = copy.deepcopy(result)
            self._tradeoff_cache.move_to_end(key)
            while len(self._tradeoff_cache) > TRADEOFF_CACHE_SIZE:
                self._tradeoff_cache.popitem(last=False)
        return result

    def _compute_tradeoff(
        self,
        target_png: bytes,
        source_png: bytes | None,
        config: WebConfig,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        target = _resize_png(target_png)
        if source_png is not None:
            source = _resize_png(source_png)
            colors = source.reshape(-1, 3).copy()
        else:
            _, colors, _ = make_all_colors(config.bits, PREVIEW_SIZE)

        use_approx = gpu_available()
        current_lam, current_mode = _resolve_lambda(
            colors, target, config.lam, config.color_space, use_approx
        )
        values = {round(value, 6) for value in TRADEOFF_LAMBDAS}
        values.add(round(current_lam, 6))
        points = []
        for lam in sorted(values):
            point_started = time.perf_counter()
            try:
                result = _solve_for_calibration(
                    colors, target, lam, config.color_space, use_approx
                )
                movement = mean_movement(result.goal_pos, PREVIEW_SIZE)
                points.append({
                    "lambda": float(lam),
                    "mse": float(result.mse),
                    "rmse": math.sqrt(float(result.mse)),
                    "movement": movement,
                    "thumbnail": _data_url(result.final_img),
                    "elapsed_ms": round(
                        (time.perf_counter() - point_started) * 1000, 1
                    ),
                    "failed": False,
                })
            except Exception as exc:  # pragma: no cover - defensive
                points.append({
                    "lambda": float(lam),
                    "failed": True,
                    "error": str(exc),
                })

        return {
            "width": PREVIEW_SIZE,
            "height": PREVIEW_SIZE,
            "points": points,
            "current_lambda": float(current_lam),
            "current_mode": current_mode,
            "sampled_with": "approx" if use_approx else "exact",
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            "cached": False,
        }

    def _compute(
        self,
        target_png: bytes,
        source_png: bytes | None,
        config: WebConfig,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        target = _resize_png(target_png)
        if source_png is not None:
            source = _resize_png(source_png)
            colors = source.reshape(-1, 3).copy()
        else:
            _, colors, _ = make_all_colors(config.bits, PREVIEW_SIZE)

        lam, lambda_mode = _resolve_lambda(
            colors, target, config.lam, config.color_space, gpu_available()
        )
        requested_solver = config.solver
        solver_used = requested_solver
        note = None
        try:
            if requested_solver == "approx":
                result, info = solve_approx(
                    colors, target, lam, color_space=config.color_space
                )
                note = info.get("backend")
            else:
                result = solve_assignment(
                    colors, target, lam,
                    solver="exact",
                    color_space=config.color_space,
                    compute_greedy=False,
                )
        except Exception as exc:
            if requested_solver != "approx":
                raise PreviewError(str(exc)) from exc
            result = solve_assignment(
                colors, target, lam,
                solver="exact",
                color_space=config.color_space,
                compute_greedy=False,
            )
            solver_used = "exact"
            note = f"approximate failed, used exact: {exc}"

        movement = mean_movement(result.goal_pos, PREVIEW_SIZE)
        source_pos = normalized_grid(PREVIEW_SIZE)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        return {
            "preview": True,
            "width": PREVIEW_SIZE,
            "height": PREVIEW_SIZE,
            "image": _data_url(result.final_img),
            "mse": float(result.mse),
            "rmse": math.sqrt(float(result.mse)),
            "movement": movement,
            "movement_rms": math.sqrt(movement),
            "lambda": float(lam),
            "lambda_mode": lambda_mode,
            "requested_lambda": config.lam,
            "solver": solver_used,
            "requested_solver": requested_solver,
            "color_space": config.color_space,
            "backend": note,
            "elapsed_ms": elapsed_ms,
            "cached": False,
            "source_positions": np.round(source_pos, 4).tolist(),
            "goal_positions": np.round(result.goal_pos, 4).tolist(),
            "colors": colors.astype(int).tolist(),
        }
