import os

import pytest

from dhruv.config import Settings


@pytest.fixture(autouse=True)
def without_the_users_own_settings(monkeypatch):
    """A key in the shell must not reach a test."""
    for name in list(os.environ):
        if name.lower() in Settings.model_fields:
            monkeypatch.delenv(name)
