"""What was looked up, and what came back. Rows are added, never changed, and go only when they are old."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .files import database
from .names import is_head

_COUNTED = re.compile(r": \d+( more)?$")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
  run TEXT NOT NULL, n INTEGER NOT NULL, probe TEXT NOT NULL, args TEXT NOT NULL, commit_id TEXT NOT NULL,
  at TEXT NOT NULL, output TEXT NOT NULL, digest TEXT NOT NULL, refused INTEGER NOT NULL,
  PRIMARY KEY (run, n)
) STRICT;
CREATE TRIGGER IF NOT EXISTS entries_keep BEFORE UPDATE ON entries
  BEGIN SELECT RAISE(ABORT, 'the ledger only grows'); END;
CREATE TRIGGER IF NOT EXISTS entries_stay BEFORE DELETE ON entries
  WHEN old.at > strftime('%Y-%m-%dT%H:%M:%S', 'now', '-30 days')
  BEGIN SELECT RAISE(ABORT, 'the ledger only grows'); END;
"""


@dataclass(frozen=True, slots=True)
class Entry:
    id: str  # "E1", unique inside one run
    probe: str
    args: dict
    commit: str
    at: datetime
    output: str
    digest: str
    refused: bool


def place(entry: Entry, quote: str) -> str:
    """Where a person can look: a file and line, or a commit."""
    said = [line.strip() for line in quote.strip().split("\n")]
    first = next((line for line in said if not is_head(line)), said[0])
    if entry.probe == "show_commit":
        lines = entry.output.split("\n")
        return f"commit {lines[1][:10]} ({lines[2]})"
    lines = entry.output.split("\n")
    if entry.probe == "search_code":
        begin = next((n for n, line in enumerate(lines, 1) if is_head(line)), len(lines))
        if name := _name(first, lines[:begin], lines[begin:]):
            return name
        lines = lines[:begin]
    for line in lines:
        if first in line:
            if entry.probe == "file_history":
                return f"commit {line[:10]} ({line[13:23]})"
            head = line.split("|", 1)[0]
            if entry.probe == "read_file" and head.isdigit():
                return f"{entry.args['path']}:{head}"
            if entry.probe == "search_code" and "|" in line:
                return head
    return str(entry.args.get("path") or f"a search for {entry.args.get('pattern')}")


def _name(said: str, rows: list[str], names: list[str]) -> str:
    """The file that was quoted by its name. Those stand below the rows, some only counted by folder."""
    single = [name for name in names if not _COUNTED.search(name)]
    if said in single:
        return said
    return "" if any(said in row for row in rows) else next((name for name in single if said in name), "")


def _open(path: Path) -> sqlite3.Connection:
    """Private, because it holds parts of the person's code."""
    db = database(path, isolation_level=None, timeout=10)
    try:
        db.executescript(_SCHEMA)
    except BaseException:
        db.close()
        raise
    return db


def expire(path: Path, before: datetime) -> None:
    """Drop old rows for good. The table itself refuses this for anything younger than 30 days."""
    if not path.is_file():
        return
    db = _open(path)
    try:
        if db.execute("DELETE FROM entries WHERE at < ?", (before.isoformat(),)).rowcount:
            db.execute("VACUUM")
    finally:
        db.close()


def digest(output: str) -> str:
    return hashlib.sha256(output.encode()).hexdigest()


class Ledger:
    """One run's rows. The caller has already masked secrets in the output."""

    def __init__(self, path: Path, run: str) -> None:
        self.run = run
        self._db = _open(path)

    def add(self, probe: str, args: dict, commit: str, output: str, *, refused: bool = False) -> Entry:
        at = datetime.now(UTC)
        [n] = self._db.execute(
            "INSERT INTO entries SELECT ?, COALESCE(MAX(n), 0) + 1, ?, ?, ?, ?, ?, ?, ? FROM entries WHERE run = ? "
            "RETURNING n",
            (
                self.run, probe, json.dumps(args, sort_keys=True, ensure_ascii=False), commit, at.isoformat(), output,
                digest(output), refused, self.run,
            ),
        ).fetchall()[0]  # fmt: skip
        return Entry(f"E{n}", probe, args, commit, at, output, digest(output), refused)

    def entries(self) -> dict[str, Entry]:
        rows = self._db.execute(
            "SELECT n, probe, args, commit_id, at, output, digest, refused FROM entries WHERE run = ? ORDER BY n",
            (self.run,),
        )
        return {
            f"E{n}": Entry(
                f"E{n}", probe, json.loads(args), commit, datetime.fromisoformat(at), out, dig, bool(refused)
            )
            for n, probe, args, commit, at, out, dig, refused in rows
        }

    def close(self) -> None:
        self._db.close()
