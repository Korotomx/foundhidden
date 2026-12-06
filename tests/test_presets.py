"""Tests for the server-side preset library and its HTTP API."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from allrgb.web.jobs import ConfigError
from allrgb.web.presets import (
    PresetConflict,
    PresetNotFound,
    PresetReadOnly,
    PresetStore,
)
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


class PresetStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = PresetStore(self.tmp.name)

    def test_builtins_are_listed_and_read_only(self) -> None:
        payload = self.store.list_all()
        self.assertEqual(
            [item["id"] for item in payload["presets"]],
            ["fast", "hd", "max"],
        )
        self.assertTrue(all(item["builtin"] for item in payload["presets"]))
        with self.assertRaises(PresetReadOnly):
            self.store.update("fast", name="changed")
        with self.assertRaises(PresetReadOnly):
            self.store.delete("fast")

    def test_create_update_delete_and_reload(self) -> None:
        created = self.store.create("我的方案", CONFIG)
        self.assertFalse(created["builtin"])
        self.assertEqual(len(self.store.list_all()["presets"]), 4)

        reloaded = PresetStore(self.tmp.name)
        self.assertEqual(
            [item["name"] for item in reloaded.list_all()["presets"]],
            ["速览", "成片", "精算", "我的方案"],
        )

        new_config = dict(CONFIG, frames=240)
        updated = reloaded.update(created["id"], name="夜间方案", config=new_config)
        self.assertEqual(updated["name"], "夜间方案")
        self.assertEqual(updated["config"]["frames"], 240)

        reloaded.set_default(created["id"])
        self.assertEqual(PresetStore(self.tmp.name).list_all()["default"], created["id"])

        reloaded.delete(created["id"])
        payload = PresetStore(self.tmp.name).list_all()
        self.assertEqual(len(payload["presets"]), 3)
        self.assertIsNone(payload["default"])

    def test_duplicate_names_are_rejected(self) -> None:
        self.store.create("我的方案", CONFIG)
        with self.assertRaises(PresetConflict):
            self.store.create("我的方案", CONFIG)
        with self.assertRaises(PresetConflict):
            self.store.create("速览", CONFIG)
        with self.assertRaises(PresetConflict):
            self.store.create("  我的方案  ", CONFIG)

    def test_invalid_config_is_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            self.store.create("bad", dict(CONFIG, bits=13))

    def test_store_file_is_valid_json(self) -> None:
        self.store.create("我的方案", CONFIG)
        path = Path(self.tmp.name) / "presets.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertEqual(len(data["presets"]), 1)
        self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_missing_preset_raises(self) -> None:
        with self.assertRaises(PresetNotFound):
            self.store.update("missing", name="x")
        with self.assertRaises(PresetNotFound):
            self.store.delete("missing")
        with self.assertRaises(PresetNotFound):
            self.store.set_default("missing")


class PresetApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.token = "preset-token"
        self.app = create_app(data_dir=self.tmp.name, token=self.token)
        self.client = self.app.test_client()
        self.manager = self.app.config["JESEN_MANAGER"]
        self.addCleanup(self.manager.shutdown)

    def headers(self) -> dict[str, str]:
        return {"X-Jesen-Token": self.token}

    def test_list_is_public_but_mutations_need_token(self) -> None:
        listed = self.client.get("/api/presets")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.get_json()["presets"]), 3)
        no_token = self.client.post(
            "/api/presets", json={"name": "x", "config": CONFIG}
        )
        self.assertEqual(no_token.status_code, 403)

    def test_create_update_default_delete(self) -> None:
        created = self.client.post(
            "/api/presets",
            json={"name": "我的方案", "config": CONFIG},
            headers=self.headers(),
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        preset_id = created.get_json()["preset"]["id"]

        duplicate = self.client.post(
            "/api/presets",
            json={"name": "我的方案", "config": CONFIG},
            headers=self.headers(),
        )
        self.assertEqual(duplicate.status_code, 409)

        updated = self.client.put(
            f"/api/presets/{preset_id}",
            json={"name": "夜间方案", "config": dict(CONFIG, frames=300)},
            headers=self.headers(),
        )
        self.assertEqual(updated.status_code, 200, updated.get_json())
        self.assertEqual(updated.get_json()["preset"]["config"]["frames"], 300)

        default = self.client.post(
            f"/api/presets/{preset_id}/default", headers=self.headers()
        )
        self.assertEqual(default.status_code, 200)
        self.assertEqual(self.client.get("/api/presets").get_json()["default"], preset_id)

        deleted = self.client.delete(
            f"/api/presets/{preset_id}", headers=self.headers()
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(len(self.client.get("/api/presets").get_json()["presets"]), 3)

    def test_builtin_mutation_is_forbidden(self) -> None:
        response = self.client.put(
            "/api/presets/fast", json={"name": "x"}, headers=self.headers()
        )
        self.assertEqual(response.status_code, 403)
        response = self.client.delete(
            "/api/presets/fast", headers=self.headers()
        )
        self.assertEqual(response.status_code, 403)

    def test_invalid_payloads_are_rejected(self) -> None:
        bad_config = self.client.post(
            "/api/presets",
            json={"name": "bad", "config": dict(CONFIG, size=128)},
            headers=self.headers(),
        )
        self.assertEqual(bad_config.status_code, 400)
        self.assertIn("size", bad_config.get_json()["error"])

        missing_config = self.client.post(
            "/api/presets",
            json={"name": "bad"},
            headers=self.headers(),
        )
        self.assertEqual(missing_config.status_code, 400)


if __name__ == "__main__":
    unittest.main()
