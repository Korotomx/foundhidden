"""Tests for the 32x32 preview API and service."""
from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest

from PIL import Image

from allrgb.web.server import create_app

CONFIG = {
    "bits": 12,
    "size": 64,
    "solver": "exact",
    "lam": 0.5,
    "frames": 120,
    "fps": 30,
    "render": "voronoi",
    "supersample": 1,
    "color_space": "srgb",
    "pix_fmt": "yuv420p",
}


def make_png(size: int = 64, phase: int = 0) -> bytes:
    image = Image.new("RGB", (size, size))
    pixels = image.load()
    last = max(size - 1, 1)
    for y in range(size):
        for x in range(size):
            pixels[x, y] = (
                (x * 255 // last + phase) % 256,
                y * 255 // last,
                (x + y) * 255 // (2 * last),
            )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class PreviewApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.token = "preview-token"
        self.app = create_app(data_dir=self.tmp.name, token=self.token)
        self.client = self.app.test_client()
        self.manager = self.app.config["JESEN_MANAGER"]
        self.addCleanup(self.manager.shutdown)

    def post(self, config: dict | None = None, target: bool = True,
             source: bool = False, token: bool = True):
        data: dict = {"config": json.dumps(config or CONFIG)}
        if target:
            data["target"] = (io.BytesIO(make_png()), "target.png")
        if source:
            data["source"] = (io.BytesIO(make_png(48, 30)), "source.png")
        headers = {"X-Jesen-Token": self.token} if token else {}
        return self.client.post(
            "/api/preview", data=data, headers=headers,
            content_type="multipart/form-data",
        )

    def test_preview_shape_and_cache(self) -> None:
        first = self.post()
        self.assertEqual(first.status_code, 200, first.get_json())
        payload = first.get_json()
        self.assertTrue(payload["preview"])
        self.assertEqual(payload["width"], 32)
        self.assertEqual(payload["height"], 32)
        self.assertTrue(payload["image"].startswith("data:image/png;base64,"))
        self.assertGreater(payload["mse"], 0)
        self.assertGreater(payload["movement"], 0)
        self.assertEqual(len(payload["source_positions"]), 1024)
        self.assertEqual(len(payload["goal_positions"]), 1024)
        self.assertEqual(len(payload["colors"]), 1024)
        self.assertFalse(payload["cached"])

        second = self.post().get_json()
        self.assertTrue(second["cached"])
        self.assertEqual(second["mse"], payload["mse"])
        self.assertEqual(second["elapsed_ms"], 0.0)
        self.assertGreater(second["compute_ms"], 0)
        self.assertEqual(self.manager.list_runs(), [])

    def test_source_upload_and_auto_lambda(self) -> None:
        config = dict(CONFIG, lam="auto")
        response = self.post(config=config, source=True)
        self.assertEqual(response.status_code, 200, response.get_json())
        payload = response.get_json()
        self.assertEqual(payload["lambda_mode"], "auto")
        self.assertTrue(5e-5 <= payload["lambda"] <= 20)
        self.assertEqual(len(payload["colors"]), 1024)

    def test_rejects_missing_token_and_bad_config(self) -> None:
        self.assertEqual(self.post(token=False).status_code, 403)
        self.assertEqual(self.post(target=False).status_code, 400)
        self.assertEqual(self.post(config=dict(CONFIG, bits=13)).status_code, 400)

    def test_different_config_is_not_a_cache_hit(self) -> None:
        first = self.post().get_json()
        second = self.post(config=dict(CONFIG, lam=1.5)).get_json()
        self.assertFalse(second["cached"])
        self.assertNotEqual(first["lambda"], second["lambda"])

    def post_tradeoff(self, config: dict | None = None, token: bool = True):
        data = {
            "target": (io.BytesIO(make_png()), "target.png"),
            "config": json.dumps(config or CONFIG),
        }
        headers = {"X-Jesen-Token": self.token} if token else {}
        return self.client.post(
            "/api/preview/tradeoff", data=data, headers=headers,
            content_type="multipart/form-data",
        )

    def test_tradeoff_points_and_cache(self) -> None:
        first = self.post_tradeoff()
        self.assertEqual(first.status_code, 200, first.get_json())
        payload = first.get_json()
        self.assertGreaterEqual(len(payload["points"]), 5)
        self.assertLessEqual(len(payload["points"]), 6)
        self.assertEqual(payload["current_mode"], "manual")
        self.assertIn(payload["sampled_with"], ("approx", "exact"))
        for point in payload["points"]:
            self.assertIn("lambda", point)
            self.assertFalse(point["failed"])
            self.assertIn("movement", point)
            self.assertIn("rmse", point)
            self.assertTrue(point["thumbnail"].startswith("data:image/png;base64,"))
        encoded = payload["points"][0]["thumbnail"].split(",", 1)[1]
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as thumbnail:
            thumbnail.load()
            self.assertEqual(thumbnail.size, (32, 32))
        self.assertFalse(payload["cached"])

        second = self.post_tradeoff().get_json()
        self.assertTrue(second["cached"])
        self.assertEqual(second["points"], payload["points"])
        self.assertEqual(second["elapsed_ms"], 0.0)
        self.assertGreater(second["compute_ms"], 0)

    def test_tradeoff_rejects_tokenless_request(self) -> None:
        self.assertEqual(self.post_tradeoff(token=False).status_code, 403)


if __name__ == "__main__":
    unittest.main()
