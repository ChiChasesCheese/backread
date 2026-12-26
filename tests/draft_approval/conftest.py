import os

import pytest
from approval_tools import make, report, terminal  # noqa: F401
from evidence_tools import ledger, play, shop  # noqa: F401
from slack_tools import bot, server  # noqa: F401


@pytest.fixture(autouse=True)
def no_editor(monkeypatch):
    """Whoever runs the tests may have an editor set. It must not open."""
    for name in ("GIT_EDITOR", "VISUAL", "EDITOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "dumb")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
