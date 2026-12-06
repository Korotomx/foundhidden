"""Fast approximate assignment with Sinkhorn on 5D features."""
from __future__ import annotations

import time

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.special import logsumexp

from .assign import Assignment, _mse, normalized_grid
from .color import color_features

MAX_EXACT_REPAIR = 8192


class ApproxRepairError(RuntimeError):
    """Raised when greedy rounding leaves too many pairs to repair exactly."""


def make_features(
    colors: np.ndarray,
    target_img: np.ndarray,
    lam: float,
    color_space: str,
    size: int,
) -> tuple[np.ndarray, np.ndarray]:
    pos = normalized_grid(size)
    X = np.concatenate(
        [color_features(colors, color_space), np.sqrt(lam) * pos], axis=1
    ).astype(np.float32)
    Y = np.concatenate(
        [color_features(target_img.reshape(-1, 3), color_space), np.sqrt(lam) * pos],
        axis=1,
    ).astype(np.float32)
    return X, Y


def _squared_costs(X: np.ndarray, Y: np.ndarray) -> np.ndarray:
    X2 = np.sum(X * X, axis=1)
    Y2 = np.sum(Y * Y, axis=1)
    C = X2[:, None] + Y2[None, :] - 2.0 * (X @ Y.T)
    np.maximum(C, 0.0, out=C)
    return C


def _sinkhorn_numpy(X: np.ndarray, Y: np.ndarray, eps: float, iters: int) -> np.ndarray:
    """Return logP = (f + g - C) / eps for the entropic plan."""
    C = _squared_costs(X, Y).astype(np.float32)
    n = len(X)
    f = np.zeros(n, dtype=np.float32)
    g = np.zeros(n, dtype=np.float32)
    for _ in range(iters):
        f = (-eps * logsumexp((g[None, :] - C) / eps, axis=1)).astype(np.float32)
        g = (-eps * logsumexp((f[:, None] - C) / eps, axis=0)).astype(np.float32)
    logP = (-C + f[:, None] + g[None, :]) / eps
    return logP


def _topk_rows(logP: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n = logP.shape[0]
    rows, cols, vals = [], [], []
    for start in range(0, n, 2048):
        block = logP[start:start + 2048]
        kth = min(k, block.shape[1] - 1)
        idx = np.argpartition(-block, kth, axis=1)[:, :k]
        local = np.arange(block.shape[0])[:, None]
        rows.append(np.repeat(np.arange(start, start + block.shape[0]), k))
        cols.append(idx.ravel())
        vals.append(block[local, idx].ravel())
    return np.concatenate(rows), np.concatenate(cols), np.concatenate(vals)


def _topk_rows_gpu(logP, k: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    import cupy as cp

    n = logP.shape[0]
    rows, cols, vals = [], [], []
    for start in range(0, n, 2048):
        block = logP[start:start + 2048]
        kth = min(k, block.shape[1] - 1)
        idx = cp.argpartition(-block, kth, axis=1)[:, :k]
        local = cp.arange(block.shape[0])[:, None]
        rows.append(np.repeat(np.arange(start, start + block.shape[0]), k))
        cols.append(cp.asnumpy(idx.ravel()))
        vals.append(cp.asnumpy(block[local, idx].ravel()))
    return np.concatenate(rows), np.concatenate(cols), np.concatenate(vals)


def _greedy_repair(
    X: np.ndarray,
    Y: np.ndarray,
    free_r: np.ndarray,
    free_c: np.ndarray,
    row_match: np.ndarray,
    chunk: int = 256,
) -> float:
    """Complete a perfect matching with chunked nearest-free-column choices."""
    used = np.zeros(len(free_c), dtype=bool)
    total = 0.0
    for start in range(0, len(free_r), chunk):
        rows = free_r[start:start + chunk]
        block = np.sum(
            (X[rows][:, None, :] - Y[free_c][None, :, :]) ** 2, axis=2
        )
        order = np.argsort(block, axis=1)
        for local, row in enumerate(rows):
            for index in order[local]:
                if not used[index]:
                    used[index] = True
                    row_match[row] = free_c[index]
                    total += float(block[local, index])
                    break
    return total


def _greedy_match(
    rows: np.ndarray,
    cols: np.ndarray,
    vals: np.ndarray,
    n: int,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Match the highest-probability free pairs; returns (row, col, assigned)."""
    order = np.argsort(-vals)
    row_match = np.full(n, -1, dtype=np.int64)
    col_match = np.full(n, -1, dtype=np.int64)
    assigned = 0
    for i, j in zip(rows[order], cols[order]):
        if row_match[i] < 0 and col_match[j] < 0:
            row_match[i] = j
            col_match[j] = i
            assigned += 1
    return row_match, col_match, assigned


def solve_approx(
    colors: np.ndarray,
    target_img: np.ndarray,
    lam: float = 0.5,
    color_space: str = "srgb",
    eps: float | None = None,
    iters: int = 100,
    k: int = 32,
    use_gpu: bool = True,
) -> tuple[Assignment, dict]:
    """Approximate assignment; always returns a perfect matching."""
    size = target_img.shape[0]
    n = size * size
    if colors.shape[0] != n:
        raise ValueError(f"need {n} colors for a {size}x{size} target, got {colors.shape[0]}")
    k = max(1, min(k, n))

    started = time.perf_counter()
    X, Y = make_features(colors, target_img, lam, color_space, size)

    backend = "gpu"
    reason = None
    rows = cols = vals = None
    if use_gpu:
        try:
            import cupy as cp
            from cupyx.scipy.special import logsumexp as cp_logsumexp

            Xg = cp.asarray(X)
            Yg = cp.asarray(Y)
            X2 = cp.sum(Xg * Xg, axis=1)
            Y2 = cp.sum(Yg * Yg, axis=1)
            C = X2[:, None] + Y2[None, :] - 2.0 * (Xg @ Yg.T)
            cp.maximum(C, 0.0, out=C)
            if eps is None:
                stride = max(1, n // 1024)
                sample = C[::stride, ::stride]
                eps = max(1e-4, 0.02 * float(cp.median(sample)))
            f = cp.zeros(n, dtype=cp.float32)
            g = cp.zeros(n, dtype=cp.float32)
            for _ in range(iters):
                f = -eps * cp_logsumexp((g[None, :] - C) / eps, axis=1)
                g = -eps * cp_logsumexp((f[:, None] - C) / eps, axis=0)
            logP = (-C + f[:, None] + g[None, :]) / eps
            del C, f, g
            cp.get_default_memory_pool().free_all_blocks()
            rows, cols, vals = _topk_rows_gpu(logP, k)
            del logP
            cp.get_default_memory_pool().free_all_blocks()
        except Exception as exc:  # GPU missing or out of memory
            backend = "cpu"
            reason = f"{type(exc).__name__}: {exc}"
            rows = cols = vals = None
    else:
        backend = "cpu"

    if eps is None:
        stride = max(1, n // 128)
        eps = max(1e-4, 0.02 * float(np.median(
            _squared_costs(X[::stride], Y[::stride])
        )))

    if rows is None:
        logP = _sinkhorn_numpy(X, Y, eps, iters)
        rows, cols, vals = _topk_rows(logP, k)
        del logP

    row_match, col_match, assigned = _greedy_match(rows, cols, vals, n)
    greedy_unmatched = n - assigned
    matched = row_match >= 0
    objective = float(np.sum((X[matched] - Y[row_match[matched]]) ** 2))
    free_r = np.flatnonzero(row_match < 0)
    free_c = np.flatnonzero(col_match < 0)
    repair_method = None
    if len(free_r):
        if len(free_r) <= MAX_EXACT_REPAIR:
            sub = np.sum(
                (X[free_r][:, None, :] - Y[free_c][None, :, :]) ** 2, axis=2
            ).astype(np.float64)
            rr, cc = linear_sum_assignment(sub)
            objective += float(sub[rr, cc].sum())
            row_match[free_r[rr]] = free_c[cc]
            repair_method = "exact"
        else:
            objective += _greedy_repair(X, Y, free_r, free_c, row_match)
            repair_method = "greedy"

    source_to_target = row_match.astype(np.int32)
    target_to_color = np.empty(n, dtype=np.int32)
    target_to_color[source_to_target] = np.arange(n, dtype=np.int32)
    goal_pos = normalized_grid(size)[source_to_target]
    final_colors = colors[target_to_color]
    final_img = final_colors.reshape(size, size, 3)
    mse = _mse(final_colors, target_img)

    result = Assignment(
        target_to_color=target_to_color,
        goal_pos=goal_pos,
        final_img=final_img,
        mse=mse,
        greedy_mse=None,
        objective=objective,
    )
    info = {
        "solver": "approx",
        "backend": backend,
        "eps": float(eps),
        "iters": iters,
        "k": k,
        "unmatched": 0,
        "repaired": int(greedy_unmatched),
        "repair_method": repair_method,
        "greedy_unmatched": int(greedy_unmatched),
        "runtime_s": round(time.perf_counter() - started, 3),
        "fallback_reason": reason,
    }
    return result, info
