#!/usr/bin/env python3
"""Benchmark dense vs sparse LAP for the 14-bit 'every color once' problem.

Problem size: 128x128 target pixels = 16,384, and 14-bit RGB 5-5-4 =
32*32*16 = 16,384 colors.  A dense cost matrix at that size is 1.07 GB
(float32) / 2.15 GB (float64) before solver workspace.

This script never runs the full 16,384 dense problem.  It measures:

* dense scipy.optimize.linear_sum_assignment at N=2048 and N=4096,
  for float32 and float64 cost matrices;
* sparse scipy.sparse.csgraph.min_weight_full_bipartite_matching on
  row-wise k-nearest-neighbor graphs (k=8, 16, 32) at N=4096 and N=8192;
* if a row-kNN graph has no full matching, whether adding the reverse
  (column-wise) kNN edges fixes it.

Each measured case runs in a fresh subprocess so peak RSS is attributable
to that case.  Peak RSS is ru_maxrss from resource.getrusage(RUSAGE_SELF),
which on Linux is the maximum resident set size in KiB.

Run the whole benchmark with:
    /home/akiha/dl_env/bin/python Scripts/obama_lap_benchmark.py

Run only one part:
    ... obama_lap_benchmark.py --dense-only
    ... obama_lap_benchmark.py --sparse-only
"""
from __future__ import annotations

import argparse
import gc
import json
import math
import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

SCRIPT = Path(__file__).resolve()
DEFAULT_SEED = 12345
FULL_N = 128 * 128  # 16,384 pixels / 16,384 colors
PHOTO = SCRIPT.parents[1] / "examples" / "target.png"
PHOTO_CROP = None


# ---------------------------------------------------------------------------
# Measurement helpers
# ---------------------------------------------------------------------------

def rss_mb() -> float:
    """Current RSS in MiB from /proc/self/status."""
    with open("/proc/self/status", "r", encoding="ascii") as fh:
        for line in fh:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024.0
    return float("nan")


def peak_rss_mb() -> float:
    """Peak RSS in MiB.  Linux ru_maxrss is in KiB."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def mb(nbytes: int) -> float:
    return nbytes / 1e6


# ---------------------------------------------------------------------------
# Dense LAP
# ---------------------------------------------------------------------------

def run_dense(n: int, dtype: str, seed: int) -> dict:
    from scipy.optimize import linear_sum_assignment

    np_dtype = np.dtype(dtype)
    rng = np.random.default_rng(seed)

    t0 = time.perf_counter()
    cost = rng.random((n, n), dtype=np_dtype)
    build_s = time.perf_counter() - t0
    rss_after_cost = rss_mb()
    peak_after_cost = peak_rss_mb()

    t0 = time.perf_counter()
    row_ind, col_ind = linear_sum_assignment(cost)
    solve_s = time.perf_counter() - t0
    rss_after_solve = rss_mb()
    peak_final = peak_rss_mb()

    # Force use of the result so it is not optimized away; this is cheap.
    objective = float(cost[row_ind, col_ind].sum(dtype=np.float64))
    result = {
        "mode": "dense",
        "n": n,
        "dtype": dtype,
        "seed": seed,
        "matrix_mb": mb(cost.nbytes),
        "build_s": build_s,
        "solve_s": solve_s,
        "objective": objective,
        "rss_baseline_mb": rss_after_cost - mb(cost.nbytes),
        "rss_after_cost_mb": rss_after_cost,
        "peak_after_cost_mb": peak_after_cost,
        "rss_after_solve_mb": rss_after_solve,
        "peak_rss_mb": peak_final,
        "full_matching": len(row_ind) == n and len(col_ind) == n,
        "status": "ok",
    }
    # Free explicitly before measuring the final peak print (already recorded).
    del cost, row_ind, col_ind
    gc.collect()
    return result


def make_photo_cost(n: int, dtype: str, lam: float) -> tuple[np.ndarray, float]:
    """Return (cost, build_seconds) for the project's color+position cost.

    N=4096 is the 12-bit prototype: all 16^3 RGB colors matched to a 64x64
    example target, cost = color^2 + lambda * position^2.  This is much
    harder for LAP than i.i.d. random costs because photo colors cluster.
    """
    from PIL import Image
    from scipy.spatial.distance import cdist

    side = int(round(math.sqrt(n)))
    if side * side != n:
        raise ValueError("photo cost requires a perfect-square N")
    levels = np.linspace(0, 255, 16).round().astype(np.float32)
    cube = np.stack(
        np.meshgrid(levels, levels, levels, indexing="ij"), axis=-1
    ).reshape(-1, 3)
    if cube.shape[0] != n:
        raise ValueError("photo cost currently expects the 12-bit 16^3 cube")
    c = cube.astype(np.float32) / 255.0

    im = Image.open(PHOTO).convert("RGB")
    if PHOTO_CROP is not None:
        im = im.crop(PHOTO_CROP)
    im = im.resize((side, side), Image.LANCZOS)
    t = np.asarray(im, dtype=np.float32).reshape(-1, 3) / 255.0

    yy, xx = np.mgrid[0:side, 0:side]
    pos = np.stack([xx.ravel(), yy.ravel()], axis=1).astype(np.float32)
    pos /= (side - 1)

    # Build in row blocks.  A whole-matrix cdist returns float64 and would
    # temporarily need another N x N array before the cast, which dominates
    # peak RSS at N=16,384.  Blocking keeps build memory at O(block * N).
    t0 = time.perf_counter()
    cost = np.empty((n, n), dtype=dtype)
    block_rows = max(1, min(n, 1_000_000 // n))
    for start in range(0, n, block_rows):
        stop = min(start + block_rows, n)
        cost[start:stop] = cdist(c[start:stop], t, metric="sqeuclidean")
        cost[start:stop] += lam * cdist(pos[start:stop], pos, metric="sqeuclidean")
    return cost, time.perf_counter() - t0


def run_dense_photo(n: int, dtype: str, seed: int, lam: float) -> dict:
    """Dense LAP on the project's Euclidean color+position cost."""
    from scipy.optimize import linear_sum_assignment

    t0 = time.perf_counter()
    cost, build_s = make_photo_cost(n, dtype, lam)
    rss_after_cost = rss_mb()
    peak_after_cost = peak_rss_mb()

    t0 = time.perf_counter()
    row_ind, col_ind = linear_sum_assignment(cost)
    solve_s = time.perf_counter() - t0
    rss_after_solve = rss_mb()
    peak_final = peak_rss_mb()
    objective = float(cost[row_ind, col_ind].sum(dtype=np.float64))
    result = {
        "mode": "dense_photo",
        "n": n,
        "dtype": dtype,
        "seed": seed,
        "lambda": lam,
        "matrix_mb": mb(cost.nbytes),
        "build_s": build_s,
        "solve_s": solve_s,
        "objective": objective,
        "rss_baseline_mb": rss_after_cost - mb(cost.nbytes),
        "rss_after_cost_mb": rss_after_cost,
        "peak_after_cost_mb": peak_after_cost,
        "rss_after_solve_mb": rss_after_solve,
        "peak_rss_mb": peak_final,
        "full_matching": len(row_ind) == n and len(col_ind) == n,
        "status": "ok",
    }
    del cost, row_ind, col_ind
    gc.collect()
    return result


# ---------------------------------------------------------------------------
# Sparse k-NN LAP
# ---------------------------------------------------------------------------

def build_knn_edges(
    cost: np.ndarray,
    k: int,
    orientation: str,
    block_elems: int = 2_000_000,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (rows, cols, weights) for a k-NN bipartite graph.

    orientation='row': for each row i, keep its k smallest columns.
    orientation='col': for each column j, keep its k smallest rows.
    Work is chunked so we never allocate an N x N int64 argpartition index.
    """
    n = cost.shape[0]
    step = max(1, min(n, block_elems // max(n, 1)))
    rows_parts: list[np.ndarray] = []
    cols_parts: list[np.ndarray] = []
    data_parts: list[np.ndarray] = []

    for start in range(0, n, step):
        stop = min(start + step, n)
        width = stop - start
        if orientation == "row":
            block = cost[start:stop]  # width x n, contiguous view
            idx = np.argpartition(block, kth=k - 1, axis=1)[:, :k]
            vals = np.take_along_axis(block, idx, axis=1)
            rows_parts.append(np.repeat(np.arange(start, stop, dtype=np.int64), k))
            cols_parts.append(idx.astype(np.int64, copy=False).ravel())
            data_parts.append(vals.ravel())
        elif orientation == "col":
            block = cost[:, start:stop].T  # width x n
            idx = np.argpartition(block, kth=k - 1, axis=1)[:, :k]
            vals = np.take_along_axis(block, idx, axis=1)
            rows_parts.append(idx.astype(np.int64, copy=False).ravel())
            cols_parts.append(np.repeat(np.arange(start, stop, dtype=np.int64), k))
            data_parts.append(vals.ravel())
        else:
            raise ValueError(f"unknown orientation {orientation!r}")

    return (
        np.concatenate(rows_parts),
        np.concatenate(cols_parts),
        np.concatenate(data_parts).astype(cost.dtype, copy=False),
    )


def unique_edges(
    rows: np.ndarray, cols: np.ndarray, data: np.ndarray, n: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Remove duplicate (row, col) edges.  CSR would otherwise sum weights."""
    key = rows * n + cols
    _, first = np.unique(key, return_index=True)
    return rows[first], cols[first], data[first]


def make_csr(rows: np.ndarray, cols: np.ndarray, data: np.ndarray, n: int):
    from scipy.sparse import csr_array

    # min_weight_full_bipartite_matching requires non-zero stored weights.
    # Random benchmark costs are positive; guard anyway for real color costs
    # where an exact color match would otherwise produce a zero edge.
    if data.size and float(data.min()) <= 0.0:
        data = data - float(data.min()) + 1e-12
    return csr_array((data, (rows, cols)), shape=(n, n))


def solve_sparse(graph, n: int) -> dict:
    from scipy.sparse.csgraph import (
        maximum_bipartite_matching,
        min_weight_full_bipartite_matching,
    )

    t0 = time.perf_counter()
    error = None
    row_ind = col_ind = None
    try:
        row_ind, col_ind = min_weight_full_bipartite_matching(graph)
        full = len(row_ind) == n and len(col_ind) == n
        if full:
            full = int(np.unique(col_ind).size) == n
        obj = float(graph[row_ind, col_ind].sum()) if full else None
    except ValueError as exc:
        full = False
        obj = None
        error = str(exc)
    solve_s = time.perf_counter() - t0

    max_matching_rows = None
    max_matching_cols = None
    if not full:
        # Maximum cardinality matching on the same unweighted structure.
        t0 = time.perf_counter()
        perm = maximum_bipartite_matching(graph, perm_type="column")
        max_matching_s = time.perf_counter() - t0
        max_matching_rows = int(np.count_nonzero(perm >= 0))
        max_matching_cols = int(np.unique(perm[perm >= 0]).size)
    else:
        max_matching_s = None

    return {
        "full_matching": bool(full),
        "solve_s": solve_s,
        "objective": obj,
        "error": error,
        "max_matching_rows": max_matching_rows,
        "max_matching_cols": max_matching_cols,
        "max_matching_s": max_matching_s,
    }


def run_sparse(
    n: int,
    k: int,
    seed: int,
    fallback: bool,
    cost_kind: str = "random",
    lam: float = 0.5,
) -> dict:
    rng = np.random.default_rng(seed)

    if cost_kind == "photo":
        cost, build_cost_s = make_photo_cost(n, np.float32, lam)
    else:
        t0 = time.perf_counter()
        cost = rng.random((n, n), dtype=np.float32)
        build_cost_s = time.perf_counter() - t0
    rss_after_cost = rss_mb()

    t0 = time.perf_counter()
    rows, cols, data = build_knn_edges(cost, k, "row")
    build_graph_s = time.perf_counter() - t0
    rss_after_edges = rss_mb()

    graph = make_csr(rows, cols, data, n)
    graph_nbytes = graph.data.nbytes + graph.indices.nbytes + graph.indptr.nbytes
    col_degree = np.bincount(cols, minlength=n)
    row_degree = np.bincount(rows, minlength=n)

    base = {
        "mode": "sparse",
        "n": n,
        "k": k,
        "seed": seed,
        "cost": cost_kind,
        "matrix_mb": mb(cost.nbytes),
        "build_cost_s": build_cost_s,
        "build_graph_s": build_graph_s,
        "nnz": int(graph.nnz),
        "graph_mb": mb(graph_nbytes),
        "isolated_cols": int(np.count_nonzero(col_degree == 0)),
        "min_row_degree": int(row_degree.min()),
        "min_col_degree": int(col_degree.min()),
        "rss_after_cost_mb": rss_after_cost,
        "rss_after_edges_mb": rss_after_edges,
    }

    sol = solve_sparse(graph, n)
    base.update(sol)
    base["peak_rss_mb_after_row_graph"] = peak_rss_mb()

    if fallback and not sol["full_matching"]:
        # Add the reverse kNN edges: each column points to its k nearest rows.
        # This is the cheapest deterministic repair for columns that the row
        # kNN graph never offers as a candidate.
        t0 = time.perf_counter()
        crows, ccols, cdata = build_knn_edges(cost, k, "col")
        urows = np.concatenate([rows, crows])
        ucols = np.concatenate([cols, ccols])
        udata = np.concatenate([data, cdata])
        urows, ucols, udata = unique_edges(urows, ucols, udata, n)
        ugraph = make_csr(urows, ucols, udata, n)
        union_build_s = time.perf_counter() - t0
        fallback_sol = solve_sparse(ugraph, n)
        fallback_sol.update(
            {
                "added_col_knn_edges": int(crows.size),
                "union_nnz": int(ugraph.nnz),
                "union_build_s": union_build_s,
                "union_graph_mb": mb(
                    ugraph.data.nbytes + ugraph.indices.nbytes + ugraph.indptr.nbytes
                ),
            }
        )
        base["fallback_union"] = fallback_sol
        base["peak_rss_mb"] = peak_rss_mb()
        del ugraph, urows, ucols, udata, crows, ccols, cdata
    else:
        base["fallback_union"] = None
        base["peak_rss_mb"] = peak_rss_mb()

    base["status"] = "ok"
    del graph, cost
    gc.collect()
    return base


# ---------------------------------------------------------------------------
# Child / parent plumbing
# ---------------------------------------------------------------------------

def child(args: argparse.Namespace) -> int:
    if args.child == "dense":
        if args.cost == "photo":
            result = run_dense_photo(args.n, args.dtype, args.seed, args.lam)
        else:
            result = run_dense(args.n, args.dtype, args.seed)
    elif args.child == "sparse":
        result = run_sparse(
            args.n, args.k, args.seed, args.fallback, args.cost, args.lam
        )
    else:
        raise ValueError(args.child)
    print(json.dumps(result, sort_keys=True), flush=True)
    return 0


def run_child(args: list[str], timeout: float) -> dict:
    cmd = [sys.executable, str(SCRIPT), "--child", *args]
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd, text=True, capture_output=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "status": "timeout",
            "timeout_s": timeout,
            "wall_s": time.perf_counter() - t0,
            "cmd": cmd,
            "stdout": (exc.stdout or "")[-2000:],
            "stderr": (exc.stderr or "")[-2000:],
        }
    wall_s = time.perf_counter() - t0
    out_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if proc.returncode != 0 or not out_lines:
        return {
            "status": "error",
            "returncode": proc.returncode,
            "wall_s": wall_s,
            "cmd": cmd,
            "stdout": proc.stdout[-2000:],
            "stderr": proc.stderr[-4000:],
        }
    try:
        result = json.loads(out_lines[-1])
    except json.JSONDecodeError:
        return {
            "status": "bad_json",
            "returncode": proc.returncode,
            "wall_s": wall_s,
            "cmd": cmd,
            "stdout": proc.stdout[-2000:],
            "stderr": proc.stderr[-4000:],
        }
    result["wall_s"] = wall_s
    return result


def fmt(x, unit: str = "", nd: int = 2) -> str:
    if x is None:
        return "-"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, str):
        return x
    return f"{x:.{nd}f}{unit}"


def print_dense(results: list[dict]) -> None:
    print("\n=== DENSE: scipy.optimize.linear_sum_assignment ===")
    header = (
        f"{'N':>6} {'dtype':>8} {'cost':>16} {'matrix MB':>10} "
        f"{'build s':>8} {'solve s':>9} {'peak RSS MB':>12} "
        f"{'RSS-matrix MB':>13}"
    )
    print(header)
    print("-" * len(header))
    for r in results:
        if r.get("status") != "ok":
            print(f"{r.get('n','?'):>6} {r.get('dtype','?'):>8}  FAILED: "
                  f"{r.get('status')} {r.get('stderr','')[-300:]}")
            continue
        cost_label = "photo color+pos" if r["mode"] == "dense_photo" else "iid random"
        print(
            f"{r['n']:>6} {r['dtype']:>8} {cost_label:>16} "
            f"{r['matrix_mb']:>10.1f} {r['build_s']:>8.2f} "
            f"{r['solve_s']:>9.2f} {r['peak_rss_mb']:>12.1f} "
            f"{r['peak_rss_mb'] - r['matrix_mb']:>13.1f}"
        )

    print("\nDense extrapolation to N=16,384 (O(N^3) from N=4,096):")
    for r in results:
        if r.get("status") != "ok" or r["n"] != 4096:
            continue
        factor = (FULL_N / r["n"]) ** 3
        label = "photo" if r["mode"] == "dense_photo" else "iid"
        print(
            f"  {r['dtype']:>8} {label:>5}: {r['solve_s'] * factor / 60.0:.1f} min "
            f"(factor {factor:.0f}x), measured peak {r['peak_rss_mb']:.0f} MB"
        )
    # Empirical exponent where both sizes exist for the same cost kind.
    by_key: dict[tuple[str, str], dict[int, dict]] = {}
    for r in results:
        if r.get("status") == "ok":
            by_key.setdefault((r["dtype"], r["mode"]), {})[r["n"]] = r
    for (dtype, mode), vals in sorted(by_key.items()):
        if 2048 in vals and 4096 in vals:
            p = math.log(vals[4096]["solve_s"] / vals[2048]["solve_s"]) / math.log(2.0)
            t_full = vals[4096]["solve_s"] * (FULL_N / 4096) ** p
            label = "photo" if mode == "dense_photo" else "iid"
            print(
                f"  empirical exponent {dtype} {label}: p={p:.2f}, "
                f"N=16,384 ~ {t_full / 60.0:.1f} min"
            )
    print(
        "  Dense matrix only: float32 1,073.7 MB; float64 2,147.5 MB "
        f"at N={FULL_N:,}."
    )


def print_sparse(results: list[dict]) -> None:
    print("\n=== SPARSE: row k-NN + min_weight_full_bipartite_matching ===")
    header = (
        f"{'N':>6} {'k':>3} {'cost':>16} {'nnz':>9} {'graph MB':>9} "
        f"{'build s':>8} {'solve s':>9} {'peak MB':>9} {'iso cols':>9} {'full?':>6}"
    )
    print(header)
    print("-" * len(header))
    for r in results:
        if r.get("status") != "ok":
            print(f"{r.get('n','?'):>6} {r.get('k','?'):>3}  FAILED: "
                  f"{r.get('status')} {r.get('stderr','')[-300:]}")
            continue
        cost_label = "photo color+pos" if r.get("cost") == "photo" else "iid random"
        print(
            f"{r['n']:>6} {r['k']:>3} {cost_label:>16} {r['nnz']:>9,} "
            f"{r['graph_mb']:>9.2f} {r['build_graph_s']:>8.2f} "
            f"{r['solve_s']:>9.2f} {r['peak_rss_mb']:>9.1f} "
            f"{r['isolated_cols']:>9,} {fmt(r['full_matching']):>6}"
        )
        fb = r.get("fallback_union")
        if fb:
            print(
                f"       fallback +column kNN: nnz={fb['union_nnz']:,}, "
                f"build={fb['union_build_s']:.2f}s, solve={fb['solve_s']:.2f}s, "
                f"full={fmt(fb['full_matching'])}, "
                f"maxmatch rows/cols={fb['max_matching_rows']}/"
                f"{fb['max_matching_cols']}, peak={r['peak_rss_mb']:.1f} MB"
            )
        elif not r["full_matching"]:
            print(
                f"       no full matching; max-match rows/cols="
                f"{r['max_matching_rows']}/{r['max_matching_cols']}; "
                f"error={r['error']}"
            )


def parent(args: argparse.Namespace) -> int:
    results: list[dict] = []
    if not args.sparse_only:
        dense_specs = [
            (2048, "float32", "random"),
            (2048, "float64", "random"),
            (4096, "float32", "random"),
            (4096, "float64", "random"),
        ]
        if args.photo:
            dense_specs += [
                (4096, "float32", "photo"),
                (4096, "float64", "photo"),
            ]
        for n, dtype, cost_kind in dense_specs:
            label = "photo color+pos" if cost_kind == "photo" else "iid random"
            print(f"[dense] N={n} dtype={dtype} ({label}) ...", flush=True)
            r = run_child(
                [
                    "dense", "--n", str(n), "--dtype", dtype,
                    "--seed", str(args.seed), "--cost", cost_kind,
                    "--lam", str(args.lam),
                    "--photo-path", str(PHOTO),
                    *(["--photo-crop", ",".join(map(str, PHOTO_CROP))] if PHOTO_CROP else []),
                ],
                args.timeout,
            )
            print(f"        -> {r.get('status')} "
                  f"{r.get('solve_s', '-')} s, peak {r.get('peak_rss_mb', '-')} MB",
                  flush=True)
            results.append(r)

    if not args.dense_only:
        sparse_specs = [
            (n, k, "random") for n in (4096, 8192) for k in (8, 16, 32)
        ]
        if args.photo:
            sparse_specs += [(4096, k, "photo") for k in (8, 16, 32)]
        for n, k, cost_kind in sparse_specs:
            label = "photo color+pos" if cost_kind == "photo" else "iid random"
            print(f"[sparse] N={n} k={k} ({label}) ...", flush=True)
            r = run_child(
                [
                    "sparse", "--n", str(n), "--k", str(k),
                    "--seed", str(args.seed), "--cost", cost_kind,
                    "--lam", str(args.lam),
                    "--photo-path", str(PHOTO),
                    *(["--photo-crop", ",".join(map(str, PHOTO_CROP))] if PHOTO_CROP else []),
                    *(["--fallback"] if args.fallback else []),
                ],
                args.timeout,
            )
            extra = ""
            if r.get("status") == "ok":
                extra = (f"full={r['full_matching']} "
                         f"iso_cols={r['isolated_cols']}")
            print(f"        -> {r.get('status')} "
                  f"{r.get('solve_s', '-')} s, peak {r.get('peak_rss_mb', '-')} MB "
                  f"{extra}", flush=True)
            results.append(r)

    print_dense([r for r in results if str(r.get("mode", "")).startswith("dense")
                 or (r.get("status") != "ok" and "dense" in " ".join(r.get("cmd", [])))])
    print_sparse([r for r in results if r.get("mode") == "sparse"
                  or (r.get("status") != "ok" and "sparse" in " ".join(r.get("cmd", [])))])

    out = SCRIPT.with_name("obama_lap_benchmark_results.json")
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nJSON results: {out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--child", choices=["dense", "sparse"], default=None,
                        help=argparse.SUPPRESS)
    parser.add_argument("--n", type=int, default=0)
    parser.add_argument("--dtype", default="float32")
    parser.add_argument("--cost", choices=["random", "photo"], default="random")
    parser.add_argument("--lam", type=float, default=0.5)
    parser.add_argument("--k", type=int, default=16)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--fallback", action="store_true",
                        help="try reverse kNN edges if row kNN has no full matching")
    parser.add_argument("--photo", action="store_true",
                        help="also run the realistic N=4096 photo cost cases")
    parser.add_argument("--photo-path", type=Path, default=PHOTO)
    parser.add_argument("--photo-crop", default=None,
                        help="x0,y0,x1,y1 for the photo cost")
    parser.add_argument("--dense-only", action="store_true")
    parser.add_argument("--sparse-only", action="store_true")
    parser.add_argument("--timeout", type=float, default=1800.0,
                        help="per-case subprocess timeout in seconds")
    args = parser.parse_args()
    global PHOTO, PHOTO_CROP
    PHOTO = args.photo_path
    if args.photo_crop:
        PHOTO_CROP = tuple(int(v) for v in args.photo_crop.split(","))
    if args.child:
        return child(args)
    if args.dense_only and args.sparse_only:
        parser.error("choose at most one of --dense-only / --sparse-only")
    return parent(args)


if __name__ == "__main__":
    raise SystemExit(main())
