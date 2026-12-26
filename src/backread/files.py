"""The files in our own folder: private from the first byte, whole or not there, and a plain word when one is broken."""

from __future__ import annotations

import errno
import os
import re
import shlex
import sqlite3
import tempfile
import time
from contextlib import suppress
from itertools import count
from pathlib import Path

_CREATE = 0o600
# What each one holds, and what moving it away costs.
_HOLDS = {
    "index.db": (
        "what your past sessions said",
        "Then it is built again from the sessions Claude Code still has. Older ones, which were only kept here, "
        "are not in the new one",
    ),
    "flow.db": (
        "the questions and drafts from the terminal",
        "Then a new one is started. What waited there is not in it",
    ),
    "slack.db": (
        "the questions and drafts from Slack",
        "Then a new one is started. What waited there is not in it, and a reply you had just approved may be in the "
        "thread or not. If backread runs in the background, it notices within minutes and starts again",
    ),
    "ledger.db": ("what was looked up in your code", "Then a new one is started. Nothing else needs the old one"),
}


class SettingsBroken(ValueError):
    """It is not guessed what they said, because a shorter time than the person's own would delete for good."""


def private(path: Path) -> None:
    """Make sure it is there and nobody else can read it, before anything is written.

    A file that is there is never opened here. When a process closes a file, it loses every lock it has on it, also
    those that SQLite took for another thread. Then a second process writes in the middle of the first one's change."""
    try:
        os.close(os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, _CREATE))
    except FileExistsError:
        path.chmod(_CREATE)


def database(path: Path, **options) -> sqlite3.Connection:
    private(path)
    return sqlite3.connect(path, **options)


def put(path: Path, data: bytes) -> None:
    """All of it or nothing. If this fails, what was there before is still there."""
    path = path.resolve()  # a link stays a link
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")  # only the owner can read it
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


_LEFT_BEHIND = re.compile(r"\.(settings\.json|thread\.jsonl|forgotten\.txt|slack\.state|slack-tokens\.json)-\w{8}")


def sweep(home: Path) -> None:
    """Take away what `put` was writing when somebody killed it."""
    for one in home.iterdir():
        with suppress(OSError):  # another process does the same
            if _LEFT_BEHIND.fullmatch(one.name) and time.time() - one.stat().st_mtime > 3600:
                one.unlink()


def _code(why: sqlite3.Error) -> int:
    return getattr(why, "sqlite_errorcode", 0) & 0xFF


def _damaged(path: Path) -> bool:
    try:
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            return db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",)
        finally:
            db.close()
    except sqlite3.Error as why:
        return _code(why) in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT)


def rescue(path: Path) -> str:
    """What to do about a damaged file. Nothing is deleted: whether it is worth keeping is not for us to say."""
    holds, costs = _HOLDS[path.name]
    names = (f"{path}.broken{f'-{n}' if n else ''}" for n in count())
    aside = shlex.join(["mv", str(path), next(one for one in names if not os.path.lexists(one))])
    return f"{path} is damaged. It holds {holds}. Move it out of the way with:\n\n    {aside}\n\n{costs}."


def plain(why: BaseException, home: Path) -> str | None:
    """One thing to know and one thing to do, for what can go wrong with files. None: this is something else."""
    if isinstance(why, SettingsBroken):
        return str(why)
    if isinstance(why, sqlite3.Error):
        code = _code(why)
        if code in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT):  # it does not say which file, so look at each
            bad = [home / name for name in _HOLDS if _damaged(home / name)]
            return "\n\n".join(map(rescue, bad)) or f"One of the files in {home} is damaged: {why}."
        if code == sqlite3.SQLITE_FULL:
            return _full(home)
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return "Another backread is busy with the same file. Run the same again in a moment."
        if code in (sqlite3.SQLITE_READONLY, sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_PERM, sqlite3.SQLITE_IOERR):
            return f"I could not read or write in {home}: {why}."
        return None
    if isinstance(why, OSError):
        if why.errno in (errno.ENOSPC, errno.EDQUOT):
            return _full(home)
        return f"{why.strerror or why}{f': {why.filename}' if why.filename else ''}"
    return None


def _full(home: Path) -> str:
    return (
        f"There is no room left on the disk that holds {home}, so this was not finished. What was there before is "
        "still there. Make some room, then run the same again."
    )
