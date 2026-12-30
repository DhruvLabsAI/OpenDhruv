import sys

import pytest

from apps import start
from dhruv.config import REPO_ROOT, Settings


def test_other_devices_need_a_token(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["dhruv", "--host", "0.0.0.0", "--no-browser"])
    monkeypatch.setattr(start, "get_settings", lambda: Settings(_env_file=None, dhruv_access_token=""))
    with pytest.raises(SystemExit, match="DHRUV_ACCESS_TOKEN"):
        start.main()


def test_kiosk_finds_an_installed_browser():
    # GitHub's Linux, macOS and Windows machines all have Chrome.
    browser = start.find_browser()
    if browser is None:
        pytest.skip("no Chromium-based browser here")
    assert start.kiosk_command(browser, "http://localhost:1")[0] == browser


def test_relative_paths_start_at_the_project():
    settings = Settings(_env_file=None, db_path="data/database/dhruv.db")
    assert settings.db_path == str(REPO_ROOT / "data/database/dhruv.db")
