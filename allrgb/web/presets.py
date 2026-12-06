"""Server-side preset library for the FoundHidden web UI.

Built-in presets are code constants and cannot be edited. User presets live in
one atomically written JSON file under the data directory.
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .jobs import ConfigError, WebConfig

PRESET_FILE = "presets.json"
MAX_NAME_LENGTH = 40

BUILTIN_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "fast",
        "name": "速览",
        "description": "12-bit · 64×64 · LAP",
        "config": {
            "bits": 12, "size": 64, "solver": "exact", "lam": 0.5,
            "frames": 120, "fps": 30, "render": "voronoi",
            "supersample": 1, "color_space": "srgb", "pix_fmt": "yuv420p",
        },
    },
    {
        "id": "hd",
        "name": "成片",
        "description": "14-bit · 128×128 · Sinkhorn",
        "config": {
            "bits": 14, "size": 128, "solver": "approx", "lam": 0.5,
            "frames": 180, "fps": 30, "render": "voronoi",
            "supersample": 2, "color_space": "srgb", "pix_fmt": "yuv420p",
        },
    },
    {
        "id": "max",
        "name": "精算",
        "description": "14-bit · 128×128 · LAP",
        "config": {
            "bits": 14, "size": 128, "solver": "exact", "lam": 0.5,
            "frames": 180, "fps": 30, "render": "voronoi",
            "supersample": 2, "color_space": "srgb", "pix_fmt": "yuv420p",
        },
    },
)


class PresetError(ValueError):
    """Base error for the preset library."""


class PresetNotFound(PresetError):
    """The requested preset does not exist."""


class PresetReadOnly(PresetError):
    """A built-in preset was modified or deleted."""


class PresetConflict(PresetError):
    """A preset name is already in use."""


def _public_user(item: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(item)
    result["builtin"] = False
    return result


def _public_builtin(item: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(item)
    result["builtin"] = True
    return result


def _clean_name(name: Any) -> str:
    if not isinstance(name, str):
        raise PresetError("preset name must be a string")
    cleaned = name.strip()
    if not cleaned:
        raise PresetError("preset name must not be empty")
    if len(cleaned) > MAX_NAME_LENGTH:
        raise PresetError(f"preset name must be at most {MAX_NAME_LENGTH} characters")
    return cleaned


class PresetStore:
    def __init__(self, data_dir: Path | str) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.path = self.data_dir / PRESET_FILE
        self._lock = threading.RLock()
        self._data = self._read()

    def _read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"version": 1, "default": None, "presets": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"version": 1, "default": None, "presets": []}
        if not isinstance(data, dict):
            return {"version": 1, "default": None, "presets": []}
        presets = data.get("presets")
        if not isinstance(presets, list):
            presets = []
        return {
            "version": 1,
            "default": data.get("default"),
            "presets": [item for item in presets if isinstance(item, dict)],
        }

    def _write(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, self.path)

    def _user_presets(self) -> list[dict[str, Any]]:
        return self._data["presets"]

    def _find_user(self, preset_id: str) -> dict[str, Any] | None:
        return next(
            (item for item in self._user_presets() if item.get("id") == preset_id),
            None,
        )

    def _names(self, exclude_id: str | None = None) -> set[str]:
        names = {
            str(item.get("name", "")).casefold()
            for item in BUILTIN_PRESETS
            if item["id"] != exclude_id
        }
        names.update(
            str(item.get("name", "")).casefold()
            for item in self._user_presets()
            if item.get("id") != exclude_id
        )
        return names

    def _ensure_unique(self, name: str, exclude_id: str | None = None) -> None:
        if name.casefold() in self._names(exclude_id):
            raise PresetConflict(f'preset name "{name}" is already in use')

    def _normalized_config(self, config: Any) -> dict[str, Any]:
        if not isinstance(config, dict):
            raise ConfigError("preset config must be a JSON object")
        return WebConfig.from_payload(config).to_dict()

    def list_all(self) -> dict[str, Any]:
        with self._lock:
            default = self._data.get("default")
            builtins = []
            for item in BUILTIN_PRESETS:
                entry = copy.deepcopy(item)
                entry["builtin"] = True
                entry["default"] = item["id"] == default
                builtins.append(entry)
            users = []
            for item in self._user_presets():
                entry = copy.deepcopy(item)
                entry["builtin"] = False
                entry["default"] = item.get("id") == default
                users.append(entry)
            return {"presets": builtins + users, "default": default}

    def create(self, name: Any, config: Any) -> dict[str, Any]:
        cleaned = _clean_name(name)
        normalized = self._normalized_config(config)
        with self._lock:
            self._ensure_unique(cleaned)
            now = time.time()
            item = {
                "id": uuid.uuid4().hex,
                "name": cleaned,
                "config": normalized,
                "created_at": now,
                "updated_at": now,
            }
            self._user_presets().append(item)
            self._write()
            return _public_user(item)

    def update(
        self,
        preset_id: str,
        name: Any | None = None,
        config: Any | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if any(item["id"] == preset_id for item in BUILTIN_PRESETS):
                raise PresetReadOnly("built-in presets cannot be edited")
            item = self._find_user(preset_id)
            if item is None:
                raise PresetNotFound("preset not found")
            if name is not None:
                cleaned = _clean_name(name)
                self._ensure_unique(cleaned, exclude_id=preset_id)
                item["name"] = cleaned
            if config is not None:
                item["config"] = self._normalized_config(config)
            item["updated_at"] = time.time()
            self._write()
            return _public_user(item)

    def delete(self, preset_id: str) -> None:
        with self._lock:
            if any(item["id"] == preset_id for item in BUILTIN_PRESETS):
                raise PresetReadOnly("built-in presets cannot be deleted")
            item = self._find_user(preset_id)
            if item is None:
                raise PresetNotFound("preset not found")
            self._data["presets"] = [
                candidate for candidate in self._user_presets()
                if candidate.get("id") != preset_id
            ]
            if self._data.get("default") == preset_id:
                self._data["default"] = None
            self._write()

    def set_default(self, preset_id: str) -> dict[str, Any]:
        with self._lock:
            builtin = next(
                (item for item in BUILTIN_PRESETS if item["id"] == preset_id),
                None,
            )
            if builtin is not None:
                self._data["default"] = preset_id
                self._write()
                return _public_builtin(builtin)
            item = self._find_user(preset_id)
            if item is None:
                raise PresetNotFound("preset not found")
            self._data["default"] = preset_id
            self._write()
            return _public_user(item)
