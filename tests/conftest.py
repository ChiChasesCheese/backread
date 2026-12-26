"""Small invented sessions, written in Claude Code's file format."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from days import day

from backread.index import connect, refresh
from backread.pick import pick


class Desk:
    """A folder of sessions and the index over it."""

    def __init__(self, folder: Path) -> None:
        self.root = folder / "projects"
        self.index = folder / "index.db"

    def session(self, name: str, at: datetime, *turns: tuple[str, str], cwd: str = "/work/shop") -> Path:
        path = self.root / "p" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as out:
            for n, (role, text) in enumerate(turns):
                if role == "tool":
                    kind, content = "user", [{"type": "tool_result", "tool_use_id": f"t{n}", "content": text}]
                elif role == "user":
                    kind, content = "user", text
                else:
                    kind, content = (
                        "assistant",
                        [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": text}],
                    )
                out.write(json.dumps({
                    "type": kind, "sessionId": name, "cwd": cwd, "timestamp": (at + timedelta(minutes=n)).isoformat(),
                    "message": {"role": kind, "content": content},
                }) + "\n")  # fmt: skip
        return path

    def build(self, **options):
        return refresh(self.index, sorted(self.root.glob("*/*.jsonl")), **options)

    def ask(self, question: str, at: datetime | None = None, **options):
        return pick(self.index, question, at or day(12, 1), **options)

    def db(self):
        return connect(self.index)


@pytest.fixture(scope="session")
def no_claude(tmp_path_factory) -> Path:
    """Found before the real one by a test that forgot to bring its own."""
    program = tmp_path_factory.mktemp("no-claude") / "claude"
    program.write_text(f"#!/bin/sh\ntouch '{program.parent}/called'\necho no test may reach the real one >&2\nexit 1\n")
    program.chmod(0o755)
    return program.parent


@pytest.fixture(autouse=True)
def nobody(tmp_path: Path, monkeypatch, no_claude) -> Iterator[None]:
    """No test reads, or writes to, the home of whoever runs it, and none spends their plan."""
    monkeypatch.setenv("PATH", f"{no_claude}{os.pathsep}{os.environ['PATH']}")
    (tmp_path / "person").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    for name in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    called = no_claude / "called"
    called.unlink(missing_ok=True)
    yield
    assert not called.exists(), "this test reached for the real Claude Code"


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


@pytest.fixture
def shop(desk: Desk) -> Desk:
    """Two look-alikes, a corrected pair on one ticket, and something unrelated."""
    desk.session(
        "photos-north",
        day(9, 1),
        ("user", "photo import times out for the north museum, PIC-101"),
        ("assistant", "Looking at the job."),
        ("tool", "timeout after 30s in import_batch"),
        ("assistant", "The import timed out because the north catalog table had no index on photo_id. Added it."),
    )
    desk.session(
        "photos-south",
        day(9, 20),
        ("user", "photo import times out for the south museum, PIC-140"),
        ("assistant", "The import timed out because the south camera endpoint was throttled. Lowered the batch size."),
    )
    desk.session(
        "login-old",
        day(10, 1),
        ("user", "login page is slow, WEB-7"),
        ("assistant", "Login was slow because of the password hash cost. Lowered it."),
    )
    desk.session(
        "login-new",
        day(11, 1),
        ("user", "WEB-7 is back, login page still slow"),
        ("assistant", "The hash cost was not it. An audit query scanned the whole table on every login."),
    )
    desk.session(
        "css", day(10, 5), ("user", "make the footer sticky on mobile"), ("assistant", "Done with position: sticky.")
    )
    desk.build()
    return desk
