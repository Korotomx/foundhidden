#!/usr/bin/env python3
"""End-to-end browser smoke test for the local FoundHidden web UI.

Requires the optional e2e extra and a Chromium install:

    pip install -e '.[web,e2e]'
    playwright install chromium
    python scripts/e2e_smoke.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

PROJECT = Path(__file__).resolve().parents[1]
PORT = 8877

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - optional dependency
    print("Playwright is not installed; install '.[web,e2e]' first.", file=sys.stderr)
    raise SystemExit(2)


def wait_for_server(url: str, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.25)
    raise RuntimeError(f"server did not start at {url}")


def wait_for_text(page, selector: str, accepted: tuple[str, ...], timeout: float = 20.0) -> str:
    deadline = time.time() + timeout
    text = ""
    while time.time() < deadline:
        text = page.locator(selector).inner_text()
        if any(value in text for value in accepted):
            return text
        page.wait_for_timeout(200)
    raise RuntimeError(f"{selector} did not reach {accepted}: {text!r}")


def make_target(path: Path) -> None:
    image = Image.new("RGB", (192, 192))
    pixels = image.load()
    for y in range(192):
        for x in range(192):
            pixels[x, y] = (x * 255 // 191, y * 255 // 191, (x + y) % 256)
    image.save(path)


def run(page) -> None:
    console_errors: list[str] = []
    page.on(
        "console",
        lambda message: console_errors.append(message.text)
        if message.type == "error" else None,
    )
    page.on("pageerror", lambda error: console_errors.append(str(error)))
    page.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
    page.evaluate("() => document.fonts.ready")
    page.wait_for_timeout(300)

    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "target.png"
        make_target(target)
        page.set_input_files("#targetInput", str(target))
        page.wait_for_selector("#cropDialog[open]")
        page.wait_for_timeout(300)
        page.locator("#cropConfirm").click()

        page.wait_for_selector("#previewImage:not([hidden])", timeout=20000)
        wait_for_text(page, "#previewStatus", ("Done", "Cached"))
        wait_for_text(page, "#tradeoffStatus", ("points", "Cached"))

        page.locator("#savePresetBtn").click()
        page.wait_for_selector("#presetDialog[open]")
        page.locator("#presetNameInput").fill("E2E preset")
        page.locator("#presetDialogConfirm").click()
        page.wait_for_selector(".saved-item")
        assert page.locator(".saved-item strong").inner_text() == "E2E preset"

        page.select_option("#solverSelect", "approx")
        page.locator("#framesInput").fill("1")
        page.wait_for_timeout(200)
        page.locator("#startBtn").click()
        page.wait_for_selector("#resultPanel:not([hidden])", timeout=90000)
        page.wait_for_selector("#compareBlock:not([hidden])")
        page.locator("#compareSourceBtn").click()
        page.locator("#compareRange").evaluate(
            "(el) => { el.value = '80'; el.dispatchEvent(new Event('input', {bubbles: true})); }"
        )
        page.wait_for_timeout(100)
        assert "80%" in page.locator("#compareAfter").evaluate("(el) => el.style.clipPath")
        page.wait_for_selector(".history-card", timeout=10000)
        assert page.locator(".history-card").count() >= 1
        assert not console_errors, console_errors


def main() -> int:
    with tempfile.TemporaryDirectory() as data_dir:
        process = subprocess.Popen(
            [
                sys.executable, "-m", "allrgb.web",
                "--port", str(PORT), "--data-dir", data_dir,
            ],
            cwd=str(PROJECT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            wait_for_server(f"http://127.0.0.1:{PORT}/api/info")
            with sync_playwright() as playwright:
                try:
                    browser = playwright.chromium.launch(headless=True)
                except PlaywrightError:
                    browser = playwright.chromium.launch(
                        headless=True,
                        executable_path=playwright.chromium.executable_path,
                    )
                page = browser.new_page(viewport={"width": 1440, "height": 1000})
                page.set_default_timeout(20000)
                try:
                    run(page)
                finally:
                    browser.close()
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
    print("e2e smoke OK: upload, crop, preview, preset, run, compare, history")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
