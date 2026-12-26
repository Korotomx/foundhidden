#!/usr/bin/env bash
# One-step launcher for FoundHidden: installs uv on first run, starts the
# local web UI with the web + bundled-ffmpeg extras, and opens the browser.
# Extra arguments are passed through to foundhidden-web (e.g. --port 9000).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

find_uv() {
  if command -v uv >/dev/null 2>&1; then
    command -v uv
    return 0
  fi
  local candidate
  for candidate in "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" "$ROOT/.venv/bin/uv"; do
    if [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

UV="$(find_uv || true)"
if [ -z "$UV" ]; then
  echo "FoundHidden needs uv to manage Python automatically."
  echo "Installing uv (first run only)..."
  if command -v curl >/dev/null 2>&1; then
    if ! curl -LsSf https://astral.sh/uv/install.sh | sh; then
      echo "error: uv installation failed. Install uv from https://docs.astral.sh/uv/ and run this script again." >&2
      exit 1
    fi
  elif command -v wget >/dev/null 2>&1; then
    if ! wget -qO- https://astral.sh/uv/install.sh | sh; then
      echo "error: uv installation failed. Install uv from https://docs.astral.sh/uv/ and run this script again." >&2
      exit 1
    fi
  else
    echo "error: neither curl nor wget is available to install uv. Install uv from https://docs.astral.sh/uv/ and rerun." >&2
    exit 1
  fi
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  UV="$(find_uv || true)"
fi

if [ -z "$UV" ]; then
  echo "error: uv was installed but could not be found. Open a new terminal or add ~/.local/bin to PATH." >&2
  exit 1
fi

set +e
"$UV" run --isolated --extra web --extra ffmpeg python -m allrgb.web --open "$@"
status=$?
set -e
if [ "$status" -ne 0 ]; then
  echo "error: FoundHidden failed to start (exit $status). Check network access and the output above, then rerun this script." >&2
fi
exit "$status"
