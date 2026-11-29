"""Keep every test away from the real database.

The repo root has a real ``.env`` and ``config.load_settings()`` loads the nearest one,
so each test runs with an env file that does not exist and without any connection
variables. Inputs that tests themselves need (the integration database URL, a Chrome
binary) are read at import time, before this fixture removes them.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

ENV_PREFIXES = ("PG", "LITELLM_LENS_")
ENV_NAMES = ("DATABASE_URL",)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    for name in list(os.environ):
        if name.startswith(ENV_PREFIXES) or name in ENV_NAMES:
            monkeypatch.delenv(name)
    missing = tmp_path_factory.getbasetemp() / "no-such-dir" / ".env"
    monkeypatch.setenv("LITELLM_LENS_ENV_FILE", str(missing))


@pytest.fixture
def clean_env() -> dict[str, str]:
    """The sanitized environment, for passing explicitly to subprocesses."""
    env = dict(os.environ)
    assert not Path(env["LITELLM_LENS_ENV_FILE"]).exists()
    return env
