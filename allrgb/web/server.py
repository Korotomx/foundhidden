"""Flask server and HTTP API for the local FoundHidden web UI."""
from __future__ import annotations

import argparse
import io
import json
import logging
import os
import secrets
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, request, send_file
from PIL import Image

from .. import __version__
from ..colors import make_all_colors
from .jobs import (
    ARTIFACTS,
    BusyError,
    ConfigError,
    JobManager,
    WebConfig,
    _valid_job_id,
)
from .presets import (
    PresetConflict,
    PresetError,
    PresetNotFound,
    PresetReadOnly,
    PresetStore,
)
from .preview import PreviewBusy, PreviewError, PreviewService

STATIC_DIR = Path(__file__).with_name("static")
MAX_UPLOAD_MB = 32


def preset_error_response(exc: Exception) -> tuple:
    if isinstance(exc, PresetReadOnly):
        status = 403
    elif isinstance(exc, PresetNotFound):
        status = 404
    elif isinstance(exc, PresetConflict):
        status = 409
    else:
        status = 400
    return jsonify({"error": str(exc)}), status


def create_app(
    data_dir: Path | str | None = None,
    token: str | None = None,
    repo_root: Path | str | None = None,
    command: list[str] | None = None,
    allow_lan: bool = False,
) -> Flask:
    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
    app.config["JESEN_TOKEN"] = token or secrets.token_urlsafe(24)
    app.config["JESEN_ALLOW_LAN"] = allow_lan

    explicit_data_dir = data_dir is not None
    if data_dir is None:
        data_dir = default_data_dir()
    manager = JobManager(
        Path(data_dir).expanduser(),
        repo_root=repo_root,
        command=command,
        migrate_legacy=not explicit_data_dir,
    )
    app.config["JESEN_MANAGER"] = manager
    app.extensions["jesen"] = manager
    preset_store = PresetStore(manager.data_dir)
    app.config["FOUNDHIDDEN_PRESETS"] = preset_store
    preview_service = PreviewService()
    app.config["FOUNDHIDDEN_PREVIEW"] = preview_service

    preview_cache: dict[int, bytes] = {}

    def require_token() -> None:
        supplied = (
            request.headers.get("X-FoundHidden-Token")
            or request.headers.get("X-Jesen-Token")
        )
        if supplied != app.config["JESEN_TOKEN"]:
            abort(403)

    @app.before_request
    def same_origin_guard() -> None:
        if request.path.startswith("/api/") and not app.config["JESEN_ALLOW_LAN"]:
            host = request.host.split(":", 1)[0].strip("[]").lower()
            if host not in ("127.0.0.1", "localhost", "::1"):
                abort(403)
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and urlsplit(origin).netloc != request.host:
                abort(403)

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' blob: data:; "
            "media-src 'self' blob:; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; base-uri 'none'; form-action 'self'; "
            "frame-ancestors 'none'",
        )
        if request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/")
    def index():
        return send_file(STATIC_DIR / "index.html", mimetype="text/html")

    @app.get("/favicon.ico")
    def favicon():
        return ("", 204)

    @app.get("/api/info")
    def api_info():
        return jsonify({
            "token": app.config["JESEN_TOKEN"],
            "version": __version__,
            "max_upload_mb": MAX_UPLOAD_MB,
            "source_preview": {
                "12": "/api/source-preview?bits=12",
                "14": "/api/source-preview?bits=14",
            },
        })

    @app.get("/api/source-preview")
    def api_source_preview():
        try:
            bits = int(request.args.get("bits", "12"))
        except ValueError:
            abort(400)
        if bits not in (12, 14):
            abort(400)
        if bits not in preview_cache:
            size = 64 if bits == 12 else 128
            source, _, _ = make_all_colors(bits, size)
            buf = io.BytesIO()
            Image.fromarray(source).save(buf, format="PNG")
            preview_cache[bits] = buf.getvalue()
        return send_file(
            io.BytesIO(preview_cache[bits]),
            mimetype="image/png",
            max_age=3600,
        )

    @app.get("/api/presets")
    def api_presets():
        return jsonify(preset_store.list_all())

    @app.post("/api/presets")
    def api_create_preset():
        require_token()
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "preset payload must be a JSON object"}), 400
        try:
            item = preset_store.create(payload.get("name"), payload.get("config"))
        except (ConfigError, PresetError) as exc:
            return preset_error_response(exc)
        return jsonify({"preset": item}), 201

    @app.put("/api/presets/<preset_id>")
    def api_update_preset(preset_id: str):
        require_token()
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "preset payload must be a JSON object"}), 400
        try:
            item = preset_store.update(
                preset_id,
                name=payload.get("name"),
                config=payload.get("config"),
            )
        except (ConfigError, PresetError) as exc:
            return preset_error_response(exc)
        return jsonify({"preset": item})

    @app.delete("/api/presets/<preset_id>")
    def api_delete_preset(preset_id: str):
        require_token()
        try:
            preset_store.delete(preset_id)
        except (ConfigError, PresetError) as exc:
            return preset_error_response(exc)
        return jsonify({"deleted": True})

    @app.post("/api/presets/<preset_id>/default")
    def api_default_preset(preset_id: str):
        require_token()
        try:
            item = preset_store.set_default(preset_id)
        except (ConfigError, PresetError) as exc:
            return preset_error_response(exc)
        return jsonify({"preset": item})

    @app.get("/api/presets/export")
    def api_export_presets():
        require_token()
        payload = preset_store.export_payload()
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        return send_file(
            io.BytesIO(data),
            mimetype="application/json",
            as_attachment=True,
            download_name="foundhidden-presets.json",
        )

    @app.post("/api/presets/import")
    def api_import_presets():
        require_token()
        payload = request.get_json(silent=True)
        mode = request.args.get("mode", "rename")
        try:
            report = preset_store.import_presets(payload, mode=mode)
        except (ConfigError, PresetError) as exc:
            return preset_error_response(exc)
        return jsonify({"report": report})

    @app.post("/api/preview")
    def api_preview():
        require_token()
        target = request.files.get("target")
        if target is None:
            return jsonify({"error": "target image is required"}), 400
        source = request.files.get("source")
        raw_config = request.form.get("config", "{}")
        try:
            config = WebConfig.from_payload(json.loads(raw_config))
            result = preview_service.preview(
                target.read(),
                source.read() if source is not None else None,
                config,
            )
        except json.JSONDecodeError:
            return jsonify({"error": "config is not valid JSON"}), 400
        except ConfigError as exc:
            return jsonify({"error": str(exc)}), 400
        except PreviewBusy as exc:
            return jsonify({"error": str(exc)}), 503
        except PreviewError as exc:
            return jsonify({"error": str(exc)}), 500
        except Exception as exc:  # pragma: no cover - defensive
            return jsonify({"error": f"{type(exc).__name__}: {exc}"}), 500
        return jsonify(result)

    @app.post("/api/preview/tradeoff")
    def api_tradeoff():
        require_token()
        target = request.files.get("target")
        if target is None:
            return jsonify({"error": "target image is required"}), 400
        source = request.files.get("source")
        raw_config = request.form.get("config", "{}")
        try:
            config = WebConfig.from_payload(json.loads(raw_config))
            result = preview_service.tradeoff(
                target.read(),
                source.read() if source is not None else None,
                config,
            )
        except json.JSONDecodeError:
            return jsonify({"error": "config is not valid JSON"}), 400
        except ConfigError as exc:
            return jsonify({"error": str(exc)}), 400
        except PreviewBusy as exc:
            return jsonify({"error": str(exc)}), 503
        except PreviewError as exc:
            return jsonify({"error": str(exc)}), 500
        except Exception as exc:  # pragma: no cover - defensive
            return jsonify({"error": f"{type(exc).__name__}: {exc}"}), 500
        return jsonify(result)

    @app.post("/api/jobs")
    def api_create_job():
        require_token()
        target = request.files.get("target")
        if target is None:
            return jsonify({"error": "target image is required"}), 400
        source = request.files.get("source")
        raw_config = request.form.get("config", "{}")
        try:
            config = WebConfig.from_payload(json.loads(raw_config))
            job = manager.create(
                target.read(),
                source.read() if source is not None else None,
                config,
                target_name=target.filename,
                source_name=source.filename if source is not None else None,
            )
        except json.JSONDecodeError:
            return jsonify({"error": "config is not valid JSON"}), 400
        except ConfigError as exc:
            return jsonify({"error": str(exc)}), 400
        except BusyError as exc:
            return jsonify({"error": "another job is running", "active": exc.args[0]}), 409
        return jsonify({"id": job.id, "status": job.status}), 202

    @app.get("/api/jobs/<job_id>")
    def api_job(job_id: str):
        if not _valid_job_id(job_id):
            abort(404)
        payload = manager.get(job_id)
        if payload is None:
            abort(404)
        return jsonify(payload)

    @app.post("/api/jobs/<job_id>/cancel")
    def api_cancel_job(job_id: str):
        require_token()
        if not _valid_job_id(job_id):
            abort(404)
        if not manager.cancel(job_id):
            return jsonify({"error": "job is not running"}), 409
        return jsonify({"cancelled": True})

    @app.get("/api/runs")
    def api_runs():
        return jsonify({"runs": manager.list_runs()})

    @app.get("/runs/<job_id>/<name>")
    def run_file(job_id: str, name: str):
        if not _valid_job_id(job_id) or name not in ARTIFACTS:
            abort(404)
        subdir, filename = ARTIFACTS[name]
        path = manager.runs_dir / job_id / subdir / filename
        if not path.is_file():
            abort(404)
        download = request.args.get("download") == "1"
        return send_file(
            path,
            conditional=True,
            max_age=0,
            as_attachment=download,
            download_name=filename,
        )

    @app.errorhandler(413)
    def too_large(_error):
        return jsonify({"error": f"upload exceeds the {MAX_UPLOAD_MB} MB limit"}), 413

    @app.errorhandler(404)
    def not_found(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "not found"}), 404
        return error

    return app


def default_data_dir() -> Path:
    configured = os.environ.get("FOUNDHIDDEN_WEB_DATA") or os.environ.get(
        "JESEN_WEB_DATA"
    )
    return Path(configured or (Path.home() / ".foundhidden")).expanduser()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="foundhidden-web",
        description="Local browser UI for the FoundHidden algorithm.",
    )
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address (default: local only)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", type=Path, default=None,
                        help=f"job storage (default: {default_data_dir()})")
    parser.add_argument("--open", action="store_true",
                        help="open the UI in the default browser")
    args = parser.parse_args(argv)

    loopback = ("127.0.0.1", "localhost", "::1")
    app = create_app(
        data_dir=args.data_dir,
        allow_lan=args.host not in loopback,
    )
    manager: JobManager = app.config["JESEN_MANAGER"]
    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}/"
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    print(f"FoundHidden web UI: {url}")
    print(f"Job data:           {manager.data_dir}")
    migration = getattr(manager, "migration", None)
    if migration:
        if migration.get("copied_runs"):
            print(f"Migrated {migration['copied_runs']} old run(s) from {migration['legacy']}")
        for error in migration.get("errors", []):
            print(f"Migration warning: {error}")
    if args.open:
        webbrowser.open(url)
    try:
        app.run(host=args.host, port=args.port, threaded=True,
                debug=False, use_reloader=False)
    finally:
        manager.shutdown()
    return 0


def entry() -> None:
    raise SystemExit(main())
