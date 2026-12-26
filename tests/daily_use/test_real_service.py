"""The same promises, with the real launchd and keychain, or the real systemd.

They install something for a minute, so they run only where BACKREAD_REAL_SERVICE is set: on a machine that
GitHub lends out and throws away. A small program stands in for the Slack side. It reads the tokens the way
`backread slack` does, and writes down that it could.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from backread import service

pytestmark = pytest.mark.skipif(not os.environ.get("BACKREAD_REAL_SERVICE"), reason="changes this machine")
TOKENS = {"bot": "xoxb-1111-invented", "app": "xapp-1-A0-invented"}
PROGRAM = """
import json, os, sys, time
from pathlib import Path
from backread import service
home = Path(sys.argv[1])
found = service.system(home)[1].load()
line = {"pid": os.getpid(), "tokens": found == json.loads(sys.argv[2][::-1]), "path": os.environ["PATH"]}
with (home / "starts").open("a") as out:
    out.write(json.dumps(line) + "\\n")
print("said to the log", flush=True)
time.sleep(600)
"""


@pytest.fixture
def nobody() -> None:
    """In place of the one in tests/conftest.py: launchd, systemd and the keychain need the real home."""


@pytest.fixture
def home(tmp_path):
    made = tmp_path / "home with a space"
    made.mkdir(mode=0o700)
    yield made
    service.remove(made)


def starts(home: Path) -> list[dict]:
    path = home / "starts"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def until(what, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.5)
    return False


def running() -> str:
    """Every command on this machine with its arguments, as any account can list them."""
    return subprocess.run(["ps", "-axww", "-o", "command"], capture_output=True, text=True, check=True).stdout


def test_real_install_crash_and_remove(home):
    # Reversed, so that the check of what others can see does not find the tokens in this test's own argument.
    hidden = json.dumps(TOKENS)[::-1]
    service.install(home, [sys.executable, "-P", "-c", PROGRAM, str(home), hidden], TOKENS)
    keeper, tokens = service.system(home)
    assert until(lambda: starts(home), 30), service.log_file(home).read_text()
    [first] = starts(home)
    assert first["tokens"], "the program in the background could not read the tokens"
    assert first["path"] == os.environ["PATH"]
    assert keeper.state() == "running"
    assert "said to the log" in service.log_file(home).read_text()
    assert service.log_file(home).stat().st_mode & 0o077 == 0
    assert keeper.path.stat().st_mode & 0o077 == 0

    seen = running() + keeper.path.read_text()
    assert str(home) in seen
    assert not [token for token in TOKENS.values() if token in seen]

    os.kill(first["pid"], signal.SIGKILL)
    assert until(lambda: len(starts(home)) == 2, 90), "it did not come back"
    assert starts(home)[1]["tokens"] and starts(home)[1]["pid"] != first["pid"]

    service.install(home, [sys.executable, "-P", "-c", PROGRAM, str(home), hidden], TOKENS)  # again, over itself
    assert until(lambda: len(starts(home)) == 3, 30)

    service.remove(home)
    assert keeper.state() == "" and not keeper.path.exists() and tokens.load() == {}
    assert until(lambda: str(home) not in running(), 10)
    assert (home / "starts").exists()  # what the person has stays


def test_real_refusal_leaves_nothing(home, monkeypatch):
    broken = type(service.system(home)[0])
    monkeypatch.setattr(broken, "describe", lambda *_: b"not a description of anything")
    with pytest.raises(service.NotDone) as said:
        service.install(home, ["/bin/true"], TOKENS)
    print(said.value)
    keeper, tokens = service.system(home)
    assert not keeper.path.exists() and tokens.load() == {} and keeper.state() == ""
