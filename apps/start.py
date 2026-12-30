"""Start Dhruv and open it in the browser. Works the same on Linux, macOS and Windows.

    uv run dhruv              # server + browser tab
    uv run dhruv --kiosk      # full screen, for a dedicated display
    uv run dhruv --no-browser # server only
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import httpx
import uvicorn

from dhruv.config import REPO_ROOT, get_settings

LOOPBACK = ("127.0.0.1", "localhost", "::1")


def find_browser() -> str | None:
    """A Chromium-based browser, which kiosk mode needs."""
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "chrome", "msedge"):
        if path := shutil.which(name):
            return path
    candidates = [
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ]
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if folder := os.environ.get(variable):
            candidates.append(Path(folder) / "Google/Chrome/Application/chrome.exe")
            candidates.append(Path(folder) / "Microsoft/Edge/Application/msedge.exe")
    return next((str(path) for path in candidates if path.exists()), None)


def kiosk_command(browser: str, url: str) -> list[str]:
    return [
        browser,
        "--kiosk",
        "--no-first-run",
        "--autoplay-policy=no-user-gesture-required",  # lets Dhruv speak before the first click
        f"--user-data-dir={REPO_ROOT / 'data' / 'kiosk'}",  # its own window, even if the browser is open
        url,
    ]


def open_when_ready(url: str, browser: str | None) -> None:
    for _ in range(120):
        try:
            if httpx.get(f"{url}/healthz", timeout=2).is_success:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    else:
        return
    if browser:
        subprocess.Popen(kiosk_command(browser, url))
    else:
        webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(prog="dhruv", description="Start Dhruv")
    parser.add_argument("--host", help="0.0.0.0 lets other devices connect (also in Settings)")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--kiosk", action="store_true", help="open full screen in Chrome, Chromium or Edge")
    parser.add_argument("--no-browser", action="store_true", help="only run the server")
    args = parser.parse_args()
    settings = get_settings()
    args.host = args.host or ("0.0.0.0" if settings.allow_devices else "127.0.0.1")

    if args.host not in LOOPBACK and not settings.dhruv_access_token:
        sys.exit("Set an access token in Settings (or DHRUV_ACCESS_TOKEN) before letting other devices connect.")
    browser = find_browser() if args.kiosk else None
    if args.kiosk and not browser:
        sys.exit("Kiosk mode needs Chrome, Chromium or Edge.")
    if not args.no_browser:
        url = f"http://localhost:{args.port}"
        threading.Thread(target=open_when_ready, args=(url, browser), daemon=True).start()
    uvicorn.run("apps.api.main:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
