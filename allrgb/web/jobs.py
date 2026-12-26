"""Job management for the local FoundHidden web UI.

A job owns one directory under the data dir, runs the existing CLI in a
subprocess, and turns the optional progress file plus the rendered frame count
into a status payload for the browser. Only one job runs at a time because the
14-bit exact solve needs several gigabytes of RAM.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from ..config import GIF_NAME, VIDEO_NAME

RUNNING_STATES = {"queued", "running", "cancelling"}
TERMINAL_STATES = {"done", "error", "cancelled", "interrupted"}

STAGE_LABELS = {
    "queued": "Queued",
    "loading": "Loading image",
    "lambda": "Calibrating λ",
    "assignment": "Solving assignment",
    "assigned": "Assigned",
    "static": "Rendering still",
    "simulate": "Simulating",
    "rendering": "Rendering frames",
    "encoding": "Encoding video",
    "done": "Done",
}

ARTIFACTS = {
    "video.mp4": ("out", VIDEO_NAME),
    "preview.gif": ("out", GIF_NAME),
    "final.png": ("out", "final_target.png"),
    "comparison.png": ("out", "comparison.png"),
    "metrics.json": ("out", "metrics.json"),
    "target.png": (".", "target.png"),
    "source.png": (".", "source.png"),
    "log.txt": (".", "log.txt"),
}

# Runs created before 3.0.0 used the video source's title as the filename.
# Drop this table when those runs no longer need to be readable.
LEGACY_ARTIFACTS = {
    "video.mp4": ("out", "obama_phase1.mp4"),
    "preview.gif": ("out", "obama_phase1.gif"),
}

MAX_IMAGE_PIXELS = 4096 * 4096
MAX_LOG_TAIL = 8000
MIGRATION_MARKER = "migration.json"


def legacy_data_dir() -> Path:
    """The old Jesen data directory, still honored when it is the only one."""
    configured = os.environ.get("JESEN_WEB_DATA")
    return Path(configured or (Path.home() / ".jesen-web")).expanduser()


def migrate_legacy_runs(
    data_dir: Path | str,
    legacy_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Copy old Jesen runs into the new data directory without deleting them.

    The operation is safe to run repeatedly: an existing run directory is never
    overwritten, and a marker records a completed migration. The old tree stays
    in place as a backup.
    """
    target_root = Path(data_dir).expanduser()
    old_root = (
        Path(legacy_dir).expanduser() if legacy_dir is not None else legacy_data_dir()
    )
    report: dict[str, Any] = {
        "legacy": str(old_root),
        "legacy_found": old_root.is_dir(),
        "copied_runs": 0,
        "skipped_runs": 0,
        "errors": [],
    }
    try:
        same_directory = target_root.resolve() == old_root.resolve()
    except OSError:
        same_directory = target_root == old_root
    if not old_root.is_dir() or same_directory:
        return report
    marker = target_root / MIGRATION_MARKER
    if marker.is_file():
        report["skipped"] = True
        return report

    target_root.mkdir(parents=True, exist_ok=True)
    old_runs = old_root / "runs"
    if old_runs.is_dir():
        for source in sorted(path for path in old_runs.iterdir() if path.is_dir()):
            target = target_root / "runs" / source.name
            if target.exists():
                report["skipped_runs"] += 1
                continue
            temporary = None
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary = tempfile.mkdtemp(
                    dir=target.parent, prefix=target.name + ".migrating-"
                )
                shutil.copytree(source, temporary, dirs_exist_ok=True)
                os.replace(temporary, target)
                report["copied_runs"] += 1
            except OSError as exc:
                if temporary is not None:
                    shutil.rmtree(temporary, ignore_errors=True)
                report["errors"].append(f"{source.name}: {exc}")

    if not report["errors"]:
        payload = {**report, "migrated_at": time.time()}
        temporary = marker.with_suffix(".json.tmp")
        try:
            temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(temporary, marker)
        except OSError as exc:
            report["errors"].append(f"{MIGRATION_MARKER}: {exc}")
    return report


class BusyError(RuntimeError):
    """Another job is already running."""


class ConfigError(ValueError):
    """The submitted configuration is not valid."""


@dataclass(frozen=True)
class WebConfig:
    bits: int = 12
    size: int = 64
    solver: str = "exact"
    lam: float | str = 0.5
    frames: int = 120
    fps: int = 30
    render: str = "voronoi"
    supersample: int = 1
    color_space: str = "srgb"
    pix_fmt: str = "yuv420p"

    @classmethod
    def from_payload(cls, payload: Any) -> "WebConfig":
        if not isinstance(payload, dict):
            raise ConfigError("config must be a JSON object")
        allowed = set(cls.__dataclass_fields__)
        unknown = set(payload) - allowed
        if unknown:
            raise ConfigError(f"unknown config keys: {', '.join(sorted(unknown))}")

        bits = _as_int(payload.get("bits", 12), "bits")
        if bits not in (12, 14):
            raise ConfigError("bits must be 12 or 14")
        default_size = 64 if bits == 12 else 128
        size = _as_int(payload.get("size", default_size), "size")
        if size < 2 or size * size > (4096 if bits == 12 else 16384):
            raise ConfigError(f"size is outside the {bits}-bit grid limit")

        solver = payload.get("solver", "exact")
        if solver not in ("exact", "approx"):
            raise ConfigError("solver must be exact or approx")

        lam_value = payload.get("lam", 0.5)
        if isinstance(lam_value, str) and lam_value.lower() == "auto":
            lam: float | str = "auto"
        else:
            lam = _as_float(lam_value, "lambda")
            if lam < 0 or lam > 20:
                raise ConfigError("lambda must be between 0 and 20, or 'auto'")

        frames = _as_int(payload.get("frames", 120), "frames")
        if not 0 <= frames <= 600:
            raise ConfigError("frames must be between 0 and 600")
        fps = _as_int(payload.get("fps", 30), "fps")
        if not 1 <= fps <= 60:
            raise ConfigError("fps must be between 1 and 60")

        render = payload.get("render", "voronoi")
        if render not in ("square", "voronoi"):
            raise ConfigError("render must be square or voronoi")
        supersample = _as_int(payload.get("supersample", 1), "supersample")
        if not 1 <= supersample <= 3:
            raise ConfigError("supersample must be between 1 and 3")

        color_space = payload.get("color_space", "srgb")
        if color_space not in ("srgb", "oklab"):
            raise ConfigError("color_space must be srgb or oklab")
        pix_fmt = payload.get("pix_fmt", "yuv420p")
        if pix_fmt not in ("yuv420p", "yuv444p"):
            raise ConfigError("pix_fmt must be yuv420p or yuv444p")

        return cls(
            bits=bits,
            size=size,
            solver=solver,
            lam=lam,
            frames=frames,
            fps=fps,
            render=render,
            supersample=supersample,
            color_space=color_space,
            pix_fmt=pix_fmt,
        )

    def cli_args(self) -> list[str]:
        return [
            "--bits", str(self.bits),
            "--size", str(self.size),
            "--solver", self.solver,
            "--lambda", "auto" if self.lam == "auto" else f"{self.lam:g}",
            "--frames", str(self.frames),
            "--fps", str(self.fps),
            "--render", self.render,
            "--voronoi-backend", "kdtree",
            "--supersample", str(self.supersample),
            "--color-space", self.color_space,
            "--pix-fmt", self.pix_fmt,
        ]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def estimate_minutes(self) -> float:
        if self.solver == "approx":
            return 0.5
        n = self.size * self.size
        return 20.9 * (n / 4096) ** 3 / 60


def _as_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ConfigError(f"{name} must be an integer")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if isinstance(value, float) and not value.is_integer():
        raise ConfigError(f"{name} must be an integer")
    return number


def _as_float(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ConfigError(f"{name} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} must be a number") from exc
    if number != number or number in (float("inf"), float("-inf")):
        raise ConfigError(f"{name} must be finite")
    return number


def normalize_image(data: bytes, label: str = "image") -> bytes:
    """Validate an upload and return a metadata-free RGB PNG."""
    if not data:
        raise ConfigError(f"{label} is empty")
    try:
        with Image.open(io.BytesIO(data)) as img:
            width, height = img.size
            if width * height > MAX_IMAGE_PIXELS:
                raise ConfigError(
                    f"{label} is too large ({width}x{height}); "
                    f"limit is {MAX_IMAGE_PIXELS} pixels"
                )
            img.load()
            img = ImageOps.exif_transpose(img).convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(f"cannot read {label}: {exc}") from exc


def safe_name(name: str | None, fallback: str) -> str:
    if not name:
        return fallback
    name = Path(name).name.replace("\x00", "").strip()
    return name[:120] or fallback


@dataclass
class Job:
    id: str
    directory: Path
    config: WebConfig
    has_source: bool
    target_name: str
    source_name: str | None
    created_at: float
    status: str = "queued"
    stage: str = "queued"
    stage_time: float = 0.0
    started_at: float = 0.0
    finished_at: float | None = None
    process: subprocess.Popen | None = None
    thread: threading.Thread | None = None
    cancel_requested: bool = False
    progress_info: dict[str, Any] | None = None
    metrics: dict[str, Any] | None = None
    error: str | None = None

    @property
    def out(self) -> Path:
        return self.directory / "out"

    @property
    def progress_path(self) -> Path:
        return self.directory / "progress.json"

    @property
    def log_path(self) -> Path:
        return self.directory / "log.txt"

    @property
    def frames_dir(self) -> Path:
        return self.out / "frames"


class JobManager:
    def __init__(
        self,
        data_dir: Path,
        repo_root: Path | None = None,
        command: list[str] | None = None,
        migrate_legacy: bool = False,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.migration = migrate_legacy_runs(self.data_dir) if migrate_legacy else None
        self.runs_dir = self.data_dir / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.repo_root = repo_root or _find_repo_root()
        self.command = list(command) if command else None
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._active: Job | None = None
        self._mark_stale()

    # ------------------------------------------------------------------ create
    def create(
        self,
        target_bytes: bytes,
        source_bytes: bytes | None,
        config: WebConfig,
        target_name: str | None = None,
        source_name: str | None = None,
    ) -> Job:
        target_png = normalize_image(target_bytes, "target image")
        source_png = (
            normalize_image(source_bytes, "source image") if source_bytes is not None else None
        )
        with self._lock:
            if self._active is not None and self._active.status in RUNNING_STATES:
                raise BusyError(self._active.id)
            job_id = uuid.uuid4().hex
            directory = self.runs_dir / job_id
            directory.mkdir(parents=True, exist_ok=False)
            try:
                (directory / "target.png").write_bytes(target_png)
                if source_png is not None:
                    (directory / "source.png").write_bytes(source_png)
                job = Job(
                    id=job_id,
                    directory=directory,
                    config=config,
                    has_source=source_png is not None,
                    target_name=safe_name(target_name, "target.png"),
                    source_name=safe_name(source_name, "source.png") if source_png else None,
                    created_at=time.time(),
                )
                self._write_meta(job)
            except Exception:
                shutil.rmtree(directory, ignore_errors=True)
                raise
            self._jobs[job_id] = job
            self._active = job
            job.thread = threading.Thread(target=self._run, args=(job,), daemon=True)
            job.thread.start()
        return job

    # ------------------------------------------------------------------ lookup
    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                return self._status(job)
        return self._status_from_disk(job_id)

    def list_runs(self, limit: int = 6) -> list[dict[str, Any]]:
        runs: list[dict[str, Any]] = []
        try:
            paths = sorted(
                (p for p in self.runs_dir.iterdir() if p.is_dir()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            return runs
        for path in paths:
            meta = _read_json(path / "meta.json")
            if not meta or meta.get("status") != "done":
                continue
            run_id = meta.get("id", path.name)
            run = {
                "id": run_id,
                "created_at": meta.get("created_at"),
                "config": meta.get("config", {}),
                "final": _url(run_id, "final.png"),
                "metrics": meta.get("metrics", {}),
                "has_source": bool(meta.get("has_source")),
            }
            for key, name in (("video", "video.mp4"), ("preview", "preview.gif")):
                if artifact_path(path, name) is not None:
                    run[key] = _url(run_id, name)
            runs.append(run)
            if len(runs) >= limit:
                break
        return runs

    # ------------------------------------------------------------------ cancel
    def cancel(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status not in RUNNING_STATES:
                return False
            job.cancel_requested = True
            job.status = "cancelling"
            process = job.process
        if process is not None:
            _terminate(process)
        return True

    def shutdown(self) -> None:
        with self._lock:
            job = self._active
        if job is None:
            return
        if job.status in RUNNING_STATES:
            self.cancel(job.id)
        thread = job.thread
        if thread is not None and thread is not threading.current_thread():
            # On Windows the child still holds log.txt until it exits, so a
            # caller that deletes the data directory right after shutdown must
            # wait for the worker to close it.
            thread.join(timeout=10)

    # ------------------------------------------------------------------ worker
    def _run(self, job: Job) -> None:
        try:
            base = self.command or [sys.executable, "-u", "-m", "allrgb"]
            cmd = base + ["--target", str(job.directory / "target.png")]
            if job.has_source:
                cmd += ["--source", str(job.directory / "source.png")]
            else:
                cmd += ["--source", "auto"]
            cmd += job.config.cli_args()
            cmd += ["--out", str(job.out), "--keep-frames"]

            env = os.environ.copy()
            env["FOUNDHIDDEN_PROGRESS"] = str(job.progress_path)
            cwd = self.repo_root or self.data_dir
            if self.repo_root is not None:
                existing = env.get("PYTHONPATH", "")
                env["PYTHONPATH"] = (
                    str(self.repo_root) + (os.pathsep + existing if existing else "")
                )

            with job.log_path.open("w", encoding="utf-8") as log:
                process = subprocess.Popen(
                    cmd,
                    cwd=str(cwd),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    text=True,
                    **_popen_session_kwargs(),
                )
            with self._lock:
                job.process = process
                job.started_at = time.time()
                cancel_now = job.cancel_requested
                if not cancel_now:
                    job.status = "running"
            if cancel_now:
                _terminate(process)

            while process.poll() is None:
                self._refresh(job)
                time.sleep(0.5)
            self._refresh(job)

            returncode = process.returncode
            with self._lock:
                job.process = None
                job.finished_at = time.time()
                if job.cancel_requested:
                    job.status = "cancelled"
                    job.stage = "cancelled"
                    _cleanup_partial(job)
                elif returncode == 0:
                    job.status = "done"
                    job.stage = "done"
                    job.metrics = _read_json(job.out / "metrics.json")
                    shutil.rmtree(job.frames_dir, ignore_errors=True)
                else:
                    job.status = "error"
                    job.error = _tail(job.log_path)
                    _cleanup_partial(job)
                self._active = None
                self._write_meta(job)
        except Exception as exc:  # pragma: no cover - defensive
            with self._lock:
                job.status = "error"
                job.error = f"{type(exc).__name__}: {exc}"
                job.finished_at = time.time()
                job.process = None
                self._active = None
                self._write_meta(job)

    def _refresh(self, job: Job) -> None:
        info = _read_json(job.progress_path)
        with self._lock:
            if info:
                job.progress_info = info
                stage = info.get("stage")
                if stage:
                    job.stage = stage
                    job.stage_time = info.get("time", time.time())

    # ------------------------------------------------------------------ status
    def _status(self, job: Job) -> dict[str, Any]:
        now = time.time()
        elapsed = (job.finished_at or now) - (job.started_at or job.created_at)
        frames_total = int(
            (job.progress_info or {}).get("frames") or job.config.frames
        )
        frames_done = _progress_frames(job)
        return {
            "id": job.id,
            "status": job.status,
            "stage": job.stage,
            "stage_label": STAGE_LABELS.get(job.stage, job.stage),
            "created_at": job.created_at,
            "finished_at": job.finished_at,
            "elapsed_s": round(elapsed, 1),
            "config": job.config.to_dict(),
            "has_source": job.has_source,
            "target_name": job.target_name,
            "source_name": job.source_name,
            "progress": _progress(job, frames_done, frames_total),
            "frames_done": frames_done,
            "frames_total": frames_total,
            "estimate_minutes": round(job.config.estimate_minutes(), 1),
            "error": job.error,
            "metrics": _public_metrics(job.metrics),
            "result": _result_urls(job.id, job.directory) if job.status == "done" else {},
        }

    def _status_from_disk(self, job_id: str) -> dict[str, Any] | None:
        if not _valid_job_id(job_id):
            return None
        directory = self.runs_dir / job_id
        meta = _read_json(directory / "meta.json")
        if not meta:
            return None
        status = meta.get("status", "interrupted")
        if status in RUNNING_STATES:
            status = "interrupted"
        return {
            "id": job_id,
            "status": status,
            "stage": meta.get("stage", status),
            "stage_label": STAGE_LABELS.get(meta.get("stage", status), status),
            "created_at": meta.get("created_at"),
            "finished_at": meta.get("finished_at"),
            "elapsed_s": meta.get("elapsed_s", 0),
            "config": meta.get("config", {}),
            "has_source": bool(meta.get("has_source")),
            "target_name": meta.get("target_name"),
            "source_name": meta.get("source_name"),
            "progress": {"mode": "determinate", "value": 1.0 if status == "done" else 0.0},
            "frames_done": 0,
            "frames_total": meta.get("config", {}).get("frames", 0),
            "estimate_minutes": meta.get("estimate_minutes", 0),
            "error": meta.get("error"),
            "metrics": _public_metrics(meta.get("metrics")),
            "result": _result_urls(job_id, directory) if status == "done" else {},
        }

    def _write_meta(self, job: Job) -> None:
        meta = {
            "id": job.id,
            "status": job.status,
            "stage": job.stage,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "elapsed_s": round(
                (job.finished_at or time.time()) - (job.started_at or job.created_at), 1
            ),
            "config": job.config.to_dict(),
            "has_source": job.has_source,
            "target_name": job.target_name,
            "source_name": job.source_name,
            "estimate_minutes": round(job.config.estimate_minutes(), 1),
            "metrics": _public_metrics(job.metrics),
            "error": job.error,
        }
        _atomic_json(job.directory / "meta.json", meta)

    def _mark_stale(self) -> None:
        try:
            paths = [p for p in self.runs_dir.iterdir() if p.is_dir()]
        except OSError:
            return
        for path in paths:
            meta_path = path / "meta.json"
            meta = _read_json(meta_path)
            if meta and meta.get("status") in RUNNING_STATES:
                meta["status"] = "interrupted"
                meta["error"] = "server restarted before this job finished"
                _atomic_json(meta_path, meta)


def _progress(job: Job, frames_done: int, frames_total: int) -> dict[str, Any]:
    stage = job.stage
    if stage in ("queued", "loading"):
        return {"mode": "indeterminate", "value": 0.02}
    if stage == "assignment":
        if (job.progress_info or {}).get("cache_hit"):
            return {"mode": "determinate", "value": 0.28}
        return {"mode": "indeterminate", "value": 0.05}
    if stage == "assigned":
        return {"mode": "determinate", "value": 0.32}
    if stage == "static":
        return {"mode": "determinate", "value": 0.34}
    if stage == "simulate":
        return {"mode": "determinate", "value": 0.36}
    if stage == "rendering":
        total = max(frames_total, 1)
        ratio = min(1.0, frames_done / total)
        return {
            "mode": "determinate",
            "value": round(0.38 + 0.52 * ratio, 3),
            "frames_done": frames_done,
            "frames_total": total,
        }
    if stage == "encoding":
        return {"mode": "determinate", "value": 0.94}
    if stage == "done":
        return {"mode": "determinate", "value": 1.0}
    if job.status in TERMINAL_STATES:
        return {"mode": "determinate", "value": 1.0 if job.status == "done" else 0.0}
    return {"mode": "indeterminate", "value": 0.0}


def artifact_path(directory: Path, name: str) -> Path | None:
    """Resolve an artifact, falling back to the pre-3.0.0 filename."""
    entry = ARTIFACTS.get(name)
    if entry is None:
        return None
    subdir, filename = entry
    path = directory / subdir / filename
    if path.is_file():
        return path
    legacy = LEGACY_ARTIFACTS.get(name)
    if legacy is not None:
        subdir, filename = legacy
        path = directory / subdir / filename
        if path.is_file():
            return path
    return None


def _result_urls(job_id: str, directory: Path) -> dict[str, str]:
    urls = {}
    for name in ARTIFACTS:
        if name == "log.txt":
            continue
        if artifact_path(directory, name) is not None:
            urls[name.split(".")[0]] = _url(job_id, name)
    return urls


def _url(job_id: str, name: str) -> str:
    return f"/runs/{job_id}/{name}"


def _public_metrics(metrics: dict[str, Any] | None) -> dict[str, Any] | None:
    if not metrics:
        return None
    keys = (
        "mse", "rmse", "objective", "solver", "lambda", "frames", "fps",
        "elapsed_s", "peak_rss_mb", "cache_hit", "render", "supersample",
        "pix_fmt", "color_space", "approx_backend", "approx_repair_method",
        "objective_gap_percent", "movement", "oklab_error",
    )
    return {key: metrics.get(key) for key in keys if key in metrics}


def _valid_job_id(job_id: str) -> bool:
    return len(job_id) == 32 and all(c in "0123456789abcdef" for c in job_id)


def _progress_frames(job: Job) -> int:
    try:
        staged = max(
            (path for path in job.out.glob(".frames-tmp-*") if path.is_dir()),
            key=lambda path: path.stat().st_mtime_ns,
            default=None,
        )
        if staged is not None:
            count = _count_frames(staged)
            if staged.is_dir():
                return count
    except OSError:
        pass  # Publication can move the directory during polling.
    return _count_frames(job.frames_dir)


def _count_frames(frames_dir: Path) -> int:
    try:
        return sum(1 for _ in frames_dir.glob("frame_*.png"))
    except OSError:
        return 0


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _atomic_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _tail(path: Path, lines: int = 40) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    except OSError:
        return ""
    return "\n".join(text)[-MAX_LOG_TAIL:]


def _cleanup_partial(job: Job) -> None:
    shutil.rmtree(job.frames_dir, ignore_errors=True)
    for staged in job.out.glob(".frames-tmp-*"):
        shutil.rmtree(staged, ignore_errors=True)
    for name in (VIDEO_NAME, GIF_NAME, "obama_phase1.mp4",
                 "obama_phase1.gif", "metrics.json", "final_target.png",
                 "comparison.png"):
        try:
            (job.out / name).unlink()
        except OSError:
            pass
    for pattern in ("source_all_colors_*.png", "target_target_*.png"):
        for path in job.out.glob(pattern):
            try:
                path.unlink()
            except OSError:
                pass


def _find_repo_root() -> Path | None:
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "pyproject.toml").is_file() and (candidate / "allrgb").is_dir():
        return candidate
    return None


def _popen_session_kwargs() -> dict[str, Any]:
    if os.name == "posix":
        return {"start_new_session": True}
    return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}


def _terminate(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        else:  # pragma: no cover - Windows fallback
            process.terminate()
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            else:  # pragma: no cover - Windows fallback
                process.kill()
        except ProcessLookupError:
            pass
    except (ProcessLookupError, PermissionError):
        pass
