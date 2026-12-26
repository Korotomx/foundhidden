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
PRESET_FORMAT = "foundhidden-presets"
MAX_NAME_LENGTH = 40

BUILTIN_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "fast",
        "name": "Quick",
        "description": "12-bit · 64×64 · LAP",
        "config": {
            "bits": 12, "size": 64, "solver": "exact", "lam": 0.5,
            "frames": 120, "fps": 30, "render": "voronoi",
            "supersample": 1, "color_space": "srgb", "pix_fmt": "yuv420p",
        },
    },
    {
        "id": "hd",
        "name": "HD",
        "description": "14-bit · 128×128 · Sinkhorn",
        "config": {
            "bits": 14, "size": 128, "solver": "approx", "lam": 0.5,
            "frames": 180, "fps": 30, "render": "voronoi",
            "supersample": 2, "color_space": "srgb", "pix_fmt": "yuv420p",
        },
    },
    {
        "id": "max",
        "name": "Exact",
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
        self.load_error: str | None = None
        self._lock = threading.RLock()
        self._data = self._read()

    @staticmethod
    def _empty() -> dict[str, Any]:
        return {"version": 1, "default": None, "presets": []}

    def _quarantine(self, reason: str) -> None:
        backup = self.path.with_name(f"{self.path.name}.corrupt-{time.time_ns()}")
        try:
            os.replace(self.path, backup)
            self.load_error = f"{reason}; moved to {backup.name}"
        except OSError as exc:
            self.load_error = f"{reason}; could not move the file: {exc}"

    def _read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return self._empty()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self._quarantine(f"cannot read {PRESET_FILE}: {exc}")
            return self._empty()
        if not isinstance(data, dict) or not isinstance(data.get("presets", []), list):
            self._quarantine("preset file has an invalid structure")
            return self._empty()

        cleaned: list[dict[str, Any]] = []
        skipped = 0
        for item in data.get("presets", []):
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("id"), str)
                or not isinstance(item.get("name"), str)
                or not isinstance(item.get("config"), dict)
            ):
                skipped += 1
                continue
            try:
                config = WebConfig.from_payload(item["config"]).to_dict()
            except ConfigError:
                skipped += 1
                continue
            cleaned.append({**item, "config": config})
        if skipped:
            self.load_error = (
                f"ignored {skipped} invalid preset entry(ies) in {PRESET_FILE}"
            )
        return {
            "version": 1,
            "default": data.get("default"),
            "presets": cleaned,
        }

    def _write(self, data: dict[str, Any] | None = None) -> None:
        payload = self._data if data is None else data
        self.data_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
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
            payload: dict[str, Any] = {
                "presets": builtins + users,
                "default": default,
            }
            if self.load_error:
                payload["error"] = self.load_error
            return payload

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

    def export_payload(self) -> dict[str, Any]:
        with self._lock:
            return {
                "format": PRESET_FORMAT,
                "version": 1,
                "exported_at": time.time(),
                "presets": [
                    {
                        "name": item.get("name", ""),
                        "config": copy.deepcopy(item.get("config", {})),
                    }
                    for item in self._user_presets()
                ],
            }

    @staticmethod
    def _unique_name(base: str, names: set[str]) -> str:
        counter = 1
        while True:
            suffix = " (import)" if counter == 1 else f" (import {counter})"
            candidate = base[: max(1, MAX_NAME_LENGTH - len(suffix))] + suffix
            if candidate.casefold() not in names:
                return candidate
            counter += 1
            if counter > 999:
                raise PresetError("cannot find a unique name for the imported preset")

    def import_presets(
        self,
        payload: Any,
        mode: str = "rename",
    ) -> dict[str, Any]:
        if mode not in ("rename", "skip", "overwrite"):
            raise PresetError("import mode must be rename, skip, or overwrite")
        if not isinstance(payload, dict):
            raise PresetError("preset file must be a JSON object")
        if payload.get("format") != PRESET_FORMAT:
            raise PresetError("not a FoundHidden preset file")
        if payload.get("version") != 1:
            raise PresetError("unsupported preset file version")
        raw_presets = payload.get("presets")
        if not isinstance(raw_presets, list):
            raise PresetError("preset file must contain a presets array")

        validated: list[tuple[str, dict[str, Any]]] = []
        for index, item in enumerate(raw_presets):
            if not isinstance(item, dict):
                raise PresetError(f"preset {index + 1} must be an object")
            name = _clean_name(item.get("name"))
            config = self._normalized_config(item.get("config"))
            validated.append((name, config))

        with self._lock:
            working = copy.deepcopy(self._user_presets())
            builtin_names = {item["name"].casefold() for item in BUILTIN_PRESETS}
            names = set(builtin_names)
            names.update(item["name"].casefold() for item in working)
            report = {
                "mode": mode,
                "imported": 0,
                "renamed": 0,
                "skipped": 0,
                "overwritten": 0,
            }
            now = time.time()
            for name, config in validated:
                key = name.casefold()
                existing = next(
                    (item for item in working if item["name"].casefold() == key),
                    None,
                )
                if key in builtin_names:
                    if mode == "skip":
                        report["skipped"] += 1
                        continue
                    new_name = self._unique_name(name, names)
                    names.add(new_name.casefold())
                    working.append({
                        "id": uuid.uuid4().hex,
                        "name": new_name,
                        "config": config,
                        "created_at": now,
                        "updated_at": now,
                    })
                    report["imported"] += 1
                    report["renamed"] += 1
                elif existing is not None:
                    if mode == "skip":
                        report["skipped"] += 1
                    elif mode == "overwrite":
                        existing["config"] = config
                        existing["updated_at"] = now
                        report["overwritten"] += 1
                    else:
                        new_name = self._unique_name(name, names)
                        names.add(new_name.casefold())
                        working.append({
                            "id": uuid.uuid4().hex,
                            "name": new_name,
                            "config": config,
                            "created_at": now,
                            "updated_at": now,
                        })
                        report["imported"] += 1
                        report["renamed"] += 1
                else:
                    names.add(key)
                    working.append({
                        "id": uuid.uuid4().hex,
                        "name": name,
                        "config": config,
                        "created_at": now,
                        "updated_at": now,
                    })
                    report["imported"] += 1

            new_data = {**self._data, "presets": working}
            self._write(new_data)
            self._data = new_data
            return report
