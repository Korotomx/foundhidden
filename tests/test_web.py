"""Tests for the local web UI: config, API, a tiny real job, and cancel."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

try:
    import flask  # noqa: F401

    from allrgb.web import server as web_server
    from allrgb.web.jobs import (
        JobManager,
        WebConfig,
        artifact_path,
        normalize_image,
    )

    HAVE_WEB = True
except ModuleNotFoundError:  # pragma: no cover - web extra not installed
    HAVE_WEB = False

SLOW_COMMAND = [sys.executable, "-c", "import time; time.sleep(30)"]


def make_png(size: int = 32) -> bytes:
    image = Image.new("RGB", (size, size))
    pixels = image.load()
    last = max(size - 1, 1)
    for y in range(size):
        for x in range(size):
            pixels[x, y] = (
                x * 255 // last,
                y * 255 // last,
                (x + y) * 255 // (2 * last),
            )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def tiny_config(**overrides) -> dict:
    config = {
        "bits": 12,
        "size": 16,
        "solver": "exact",
        "lam": 0,
        "frames": 8,
        "fps": 8,
        "render": "square",
        "supersample": 1,
        "color_space": "srgb",
        "pix_fmt": "yuv420p",
    }
    config.update(overrides)
    return config


@unittest.skipUnless(HAVE_WEB, "Flask web extra is not installed")
class WebConfigTest(unittest.TestCase):
    def test_defaults_follow_bits(self) -> None:
        self.assertEqual(WebConfig.from_payload({"bits": 14}).size, 128)
        self.assertEqual(WebConfig.from_payload({}).size, 64)

    def test_rejects_bad_values(self) -> None:
        for payload in (
            {"bits": 13},
            {"bits": 12, "size": 128},
            {"frames": -1},
            {"fps": 61},
            {"lam": -1},
            {"solver": "sparse"},
            {"render": "blur"},
            {"unknown": 1},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    WebConfig.from_payload(payload)

    def test_lambda_auto(self) -> None:
        config = WebConfig.from_payload({"lam": "auto"})
        self.assertEqual(config.lam, "auto")
        self.assertIn("auto", config.cli_args())

    def test_still_frames_zero(self) -> None:
        config = WebConfig.from_payload({"frames": 0})
        self.assertEqual(config.frames, 0)
        self.assertEqual(config.cli_args()[config.cli_args().index("--frames") + 1], "0")

    def test_normalize_image_rejects_garbage(self) -> None:
        with self.assertRaises(ValueError):
            normalize_image(b"not an image")


@unittest.skipUnless(HAVE_WEB, "Flask web extra is not installed")
class WebApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.token = "test-token"
        self.app = web_server.create_app(data_dir=self.tmp.name, token=self.token)
        self.client = self.app.test_client()
        self.manager: JobManager = self.app.config["JESEN_MANAGER"]
        self.addCleanup(self.manager.shutdown)

    def post_job(self, config: dict, target: bool = True, source: bool = False,
                 token: bool = True, token_header: str = "X-Jesen-Token"):
        data: dict = {"config": json.dumps(config)}
        if target:
            data["target"] = (io.BytesIO(make_png()), "target.png")
        if source:
            data["source"] = (io.BytesIO(make_png(24)), "source.png")
        headers = {token_header: self.token} if token else {}
        return self.client.post(
            "/api/jobs", data=data, headers=headers,
            content_type="multipart/form-data",
        )

    def wait_for(self, job_id: str, states: set[str], timeout: float = 120) -> dict:
        deadline = time.time() + timeout
        payload: dict = {}
        while time.time() < deadline:
            payload = self.client.get(f"/api/jobs/{job_id}").get_json()
            if payload["status"] in states:
                return payload
            time.sleep(0.2)
        self.fail(f"job did not reach {states}: {payload}")

    def test_index_and_static(self) -> None:
        index = self.client.get("/")
        self.assertEqual(index.status_code, 200)
        self.assertIn(b"FOUNDHIDDEN", index.data)
        self.assertIn(b'id="spaceScene"', index.data)
        self.assertIn(b'class="params"', index.data)
        self.assertIn(b'id="configSummary"', index.data)
        self.assertIn(b'id="presetList"', index.data)
        self.assertIn(b'id="presetDialog"', index.data)
        self.assertIn(b'id="importPresetBtn"', index.data)
        self.assertIn(b'id="exportPresetBtn"', index.data)
        self.assertIn(b'id="previewImage"', index.data)
        self.assertIn(b'id="previewStatus"', index.data)
        self.assertIn(b'id="previewMetrics"', index.data)
        self.assertIn(b'id="tradeoffChart"', index.data)
        self.assertIn(b'id="tradeoffChips"', index.data)
        self.assertIn(b'id="particleCanvas"', index.data)
        self.assertIn(b'id="particlePlay"', index.data)
        self.assertIn(b'id="compareStage"', index.data)
        self.assertIn(b'id="compareRange"', index.data)
        self.assertIn(b'id="gravityCanvas"', index.data)
        self.assertIn(b'id="progressTrack"', index.data)
        self.assertNotIn(b'class="advanced"', index.data)
        index.close()
        for asset in ("app.js", "space.js", "style.css"):
            response = self.client.get(f"/static/{asset}")
            self.assertEqual(response.status_code, 200, asset)
            self.assertGreater(len(response.data), 1000)
            response.close()

    def test_pixel_font_assets(self) -> None:
        for size in (8, 10, 12):
            name = f"fusion-pixel-{size}px-proportional-zh_hans.otf.woff2"
            response = self.client.get(f"/static/fonts/{name}")
            self.assertEqual(response.status_code, 200, name)
            self.assertGreater(len(response.data), 1000)
            response.close()
        license_file = self.client.get("/static/fonts/OFL.txt")
        self.assertEqual(license_file.status_code, 200)
        self.assertIn(b"SIL OPEN FONT LICENSE", license_file.data)
        license_file.close()

    def test_info_and_source_preview(self) -> None:
        info = self.client.get("/api/info").get_json()
        self.assertEqual(info["token"], self.token)
        self.assertEqual(info["version"], "3.0.0")
        preview = self.client.get("/api/source-preview?bits=12")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.mimetype, "image/png")
        self.assertEqual(self.client.get("/api/source-preview?bits=13").status_code, 400)
        blocked = self.client.get("/api/info", headers={"Host": "evil.example"})
        self.assertEqual(blocked.status_code, 403)

    def test_tiny_job_end_to_end(self) -> None:
        response = self.post_job(tiny_config())
        self.assertEqual(response.status_code, 202, response.get_json())
        job_id = response.get_json()["id"]

        payload = self.wait_for(job_id, {"done", "error"})
        self.assertEqual(payload["status"], "done", payload.get("error"))
        self.assertEqual(payload["progress"]["value"], 1.0)
        for key in ("video", "preview", "final", "comparison", "metrics", "target"):
            self.assertIn(key, payload["result"])

        video = self.client.get(payload["result"]["video"])
        self.assertEqual(video.status_code, 200)
        self.assertEqual(video.headers.get("Accept-Ranges"), "bytes")
        video.close()
        partial = self.client.get(
            payload["result"]["video"], headers={"Range": "bytes=0-99"}
        )
        self.assertEqual(partial.status_code, 206)
        self.assertEqual(len(partial.data), 100)
        self.assertTrue(partial.headers.get("Content-Range"))
        partial.close()

        metrics_response = self.client.get(payload["result"]["metrics"])
        metrics = metrics_response.get_json()
        metrics_response.close()
        self.assertEqual(metrics["frames"], 8)
        self.assertEqual(metrics["solver"], "exact")

        progress = json.loads(
            (Path(self.tmp.name) / "runs" / job_id / "progress.json").read_text()
        )
        self.assertEqual(progress["stage"], "done")

        runs = self.client.get("/api/runs").get_json()["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["id"], job_id)

    def test_still_job_end_to_end(self) -> None:
        response = self.post_job(tiny_config(frames=0, size=8))
        self.assertEqual(response.status_code, 202, response.get_json())
        payload = self.wait_for(response.get_json()["id"], {"done", "error"})
        self.assertEqual(payload["status"], "done", payload.get("error"))
        self.assertEqual(payload["frames_total"], 0)
        result = payload["result"]
        for key in ("final", "comparison", "metrics"):
            self.assertIn(key, result)
        self.assertNotIn("video", result)
        self.assertNotIn("preview", result)
        final = self.client.get(result["final"])
        self.assertEqual(final.status_code, 200)
        final.close()

        runs = self.client.get("/api/runs").get_json()["runs"]
        self.assertEqual(len(runs), 1)
        self.assertNotIn("video", runs[0])

    def test_source_upload(self) -> None:
        response = self.post_job(tiny_config(), source=True)
        self.assertEqual(response.status_code, 202, response.get_json())
        payload = self.wait_for(response.get_json()["id"], {"done", "error"})
        self.assertEqual(payload["status"], "done", payload.get("error"))
        self.assertTrue(payload["has_source"])
        self.assertIn("source", payload["result"])

    def test_rejects_invalid_requests(self) -> None:
        accepted = self.post_job(
            tiny_config(bits=13),
            token_header="X-FoundHidden-Token",
        )
        self.assertEqual(accepted.status_code, 400)
        self.assertEqual(self.post_job(tiny_config(bits=13)).status_code, 400)
        self.assertEqual(self.post_job(tiny_config(size=128)).status_code, 400)
        self.assertEqual(self.post_job(tiny_config(frames=-1)).status_code, 400)
        self.assertEqual(self.post_job(tiny_config(), token=False).status_code, 403)
        self.assertEqual(self.post_job(tiny_config(), target=False).status_code, 400)

        bad_image = self.client.post(
            "/api/jobs",
            data={"target": (io.BytesIO(b"nope"), "x.png"),
                  "config": json.dumps(tiny_config())},
            headers={"X-Jesen-Token": self.token},
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_image.status_code, 400)

    def test_path_safety(self) -> None:
        self.assertEqual(self.client.get("/api/jobs/not-a-job").status_code, 404)
        self.assertEqual(self.client.get(f"/api/jobs/{'a' * 32}").status_code, 404)
        self.assertEqual(self.client.get(f"/runs/{'a' * 32}/video.mp4").status_code, 404)
        self.assertEqual(
            self.client.get(f"/runs/{'a' * 32}/passwd").status_code, 404
        )

    def test_artifact_names_and_legacy_fallback(self) -> None:
        job_dir = Path(self.tmp.name) / "runs" / ("c" * 32)
        out = job_dir / "out"
        out.mkdir(parents=True)
        (out / "obama_phase1.mp4").write_bytes(b"legacy")
        self.assertEqual(artifact_path(job_dir, "video.mp4").name, "obama_phase1.mp4")
        self.assertIsNone(artifact_path(job_dir, "preview.gif"))

        served = self.client.get(
            f"/runs/{'c' * 32}/video.mp4?download=1"
        )
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served.data, b"legacy")
        self.assertIn("foundhidden.mp4", served.headers["Content-Disposition"])
        served.close()

        (out / "foundhidden.mp4").write_bytes(b"new")
        self.assertEqual(artifact_path(job_dir, "video.mp4").name, "foundhidden.mp4")


@unittest.skipUnless(HAVE_WEB, "Flask web extra is not installed")
class WebJobControlTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.token = "control-token"
        self.app = web_server.create_app(
            data_dir=self.tmp.name, token=self.token, command=SLOW_COMMAND
        )
        self.client = self.app.test_client()
        self.manager: JobManager = self.app.config["JESEN_MANAGER"]
        self.addCleanup(self.manager.shutdown)

    def create(self):
        return self.client.post(
            "/api/jobs",
            data={
                "target": (io.BytesIO(make_png()), "target.png"),
                "config": json.dumps(tiny_config()),
            },
            headers={"X-Jesen-Token": self.token},
            content_type="multipart/form-data",
        )

    def test_busy_and_cancel(self) -> None:
        first = self.create()
        self.assertEqual(first.status_code, 202, first.get_json())
        job_id = first.get_json()["id"]
        second = self.create()
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.get_json()["active"], job_id)

        deadline = time.time() + 10
        while time.time() < deadline:
            if self.client.get(f"/api/jobs/{job_id}").get_json()["status"] == "running":
                break
            time.sleep(0.05)
        out = self.manager.runs_dir / job_id / "out"
        frames = out / "frames"
        frames.mkdir(parents=True)
        for i in range(2):
            (frames / f"frame_{i:04d}.png").touch()
        self.assertEqual(self.manager.get(job_id)["frames_done"], 2)
        stale = out / ".frames-tmp-old"
        stale.mkdir()
        os.utime(stale, (1, 1))
        staged = out / ".frames-tmp-x"
        staged.mkdir()
        (staged / "frame_0000.png").touch()
        self.assertEqual(self.manager.get(job_id)["frames_done"], 1)

        cancel = self.client.post(
            f"/api/jobs/{job_id}/cancel", headers={"X-Jesen-Token": self.token}
        )
        self.assertEqual(cancel.status_code, 200)

        deadline = time.time() + 15
        while time.time() < deadline:
            status = self.client.get(f"/api/jobs/{job_id}").get_json()
            if status["status"] in ("cancelled", "error"):
                break
            time.sleep(0.1)
        self.assertEqual(status["status"], "cancelled")
        self.assertEqual(status["result"], {})
        self.assertFalse(frames.exists())
        self.assertEqual(list(out.glob(".frames-tmp-*")), [])

    def test_cancel_requires_token(self) -> None:
        first = self.create()
        job_id = first.get_json()["id"]
        self.assertEqual(
            self.client.post(f"/api/jobs/{job_id}/cancel").status_code, 403
        )
        self.manager.cancel(job_id)


@unittest.skipUnless(HAVE_WEB, "Flask web extra is not installed")
class StaleJobTest(unittest.TestCase):
    def test_running_meta_marked_interrupted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "runs" / ("b" * 32)
            job_dir.mkdir(parents=True)
            (job_dir / "meta.json").write_text(
                json.dumps({"id": job_dir.name, "status": "running"}),
                encoding="utf-8",
            )
            JobManager(Path(tmp))
            meta = json.loads((job_dir / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["status"], "interrupted")


if __name__ == "__main__":
    unittest.main()
