"""Run the local web UI with ``python -m allrgb.web``."""
from __future__ import annotations

try:
    from .server import entry
except ModuleNotFoundError as exc:  # pragma: no cover - depends on install extras
    if exc.name == "flask":
        raise SystemExit(
            "Flask is not installed. Run: pip install 'allrgb-foundhidden[web]'"
        ) from exc
    raise

if __name__ == "__main__":
    entry()
