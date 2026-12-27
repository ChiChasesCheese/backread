"""The search index: one SQLite file, rebuilt from session files.

What goes in: titles, what the person said, and the answer that closes each exchange.
What stays out: tool output, thinking, and the agent's step-by-step narration.
Secrets are masked before anything is written.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

from .files import database, put, rescue
from .model import Role, Session, Turn
from .redact import RULES, redact
from .sessions import UnreadableSession, read_session
from .text import terms

Say = Callable[[str], None]  # tell whoever is waiting what takes so long

SCHEMA = 1
_WAIT = 30  # seconds for another process to finish with the file
SOON, AT_MOST = 2, 600  # the same for someone who wants to write, who is told after the first that it is waiting
LONG = 30_000_000  # bytes; reading more than this takes long enough to say so


class IndexBroken(Exception):
    """The index is missing, damaged, or from another version."""


class Field(StrEnum):
    TITLE = "title"
    ASK = "ask"  # what the person said
    ANSWER = "answer"  # the assistant text that closes an exchange
    WORK = "work"  # assistant narration in between
    TOOL = "tool"  # tool output


DEFAULT_FIELDS = frozenset({Field.TITLE, Field.ASK, Field.ANSWER})

_TABLES = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, stamp TEXT NOT NULL, problem TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, path TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,
  title TEXT NOT NULL, project TEXT NOT NULL, started TEXT NOT NULL, last_active TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS passages (
  id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  field TEXT NOT NULL, role TEXT NOT NULL, at TEXT NOT NULL,
  line INTEGER NOT NULL, block INTEGER NOT NULL, text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS passages_session ON passages(session_id);
CREATE TABLE IF NOT EXISTS places (
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, folder TEXT NOT NULL, times INTEGER NOT NULL,
  PRIMARY KEY (session_id, folder));
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(terms, tokenize='porter unicode61');
CREATE TRIGGER IF NOT EXISTS passages_gone AFTER DELETE ON passages BEGIN DELETE FROM words WHERE rowid = old.id; END;
INSERT OR IGNORE INTO meta VALUES ('schema', '%d');
COMMIT;
"""

# Read by a version that did not count what a session opened, maybe one that is still running beside this one.
_NOT_COUNTED = "SELECT path FROM sessions WHERE NOT EXISTS (SELECT 1 FROM places WHERE session_id = sessions.id)"


@dataclass(frozen=True, slots=True)
class Unread:
    """A file that cannot be read now. What was read from it before is still in the index."""

    path: str
    known: bool

    @property
    def advice(self) -> str:
        too = ", with what was read from it before" if self.known else ""
        return f"`backread forget {Path(self.path).stem}` puts it aside for good{too}"


def unread(db: sqlite3.Connection) -> tuple[Unread, ...]:
    return tuple(
        Unread(path, bool(known))
        for path, known in db.execute(
            "SELECT path, EXISTS (SELECT 1 FROM sessions WHERE path = files.path) FROM files "
            "WHERE problem IS NOT NULL ORDER BY path"
        )
    )


@dataclass(frozen=True, slots=True)
class Refresh:
    read: int
    unchanged: int
    skipped: int
    unreadable: tuple[Unread, ...]


def stamp(at: datetime) -> str:
    """Fixed-width UTC, so that comparing text compares time."""
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def connect(path: Path) -> sqlite3.Connection:
    """Open an existing index for reading. Anything wrong raises IndexBroken."""
    if not path.is_file():
        raise IndexBroken(f"no index at {path}")
    try:
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=_WAIT)
        found = dict(db.execute("SELECT key, value FROM meta"))
    except sqlite3.Error as problem:
        damaged = problem.sqlite_errorcode & 0xFF in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT)
        said = rescue(path) if damaged else f"index at {path} cannot be read: {problem}"
        raise IndexBroken(said) from problem
    if found.get("schema") != str(SCHEMA):
        raise IndexBroken(f"index at {path} is from another version, rebuild it")
    if "built_at" not in found:
        raise IndexBroken(f"index at {path} was never finished")
    return db


def built_at(path: Path) -> datetime:
    db = connect(path)
    try:
        return datetime.fromisoformat(db.execute("SELECT value FROM meta WHERE key = 'built_at'").fetchone()[0])
    finally:
        db.close()


def _create(path: Path, say: Say = lambda text: None) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = database(path, timeout=SOON)  # private, because it holds the person's own conversations
    try:
        _tables(db, say)
    except BaseException:
        db.close()  # or it keeps the file locked, and the next try waits for it
        raise
    return db


def _tables(db: sqlite3.Connection, say: Say) -> None:
    db.execute("PRAGMA foreign_keys = ON")
    began, told = time.monotonic(), False
    while True:  # not one long wait inside SQLite, because nobody could stop that with Ctrl-C
        try:
            db.executescript(_TABLES % SCHEMA)
            break
        except sqlite3.OperationalError as busy:
            if busy.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY or time.monotonic() - began > AT_MOST:
                raise
        if not told:
            say("Another Backread is reading your past sessions. Waiting for it.")
            told = True
    db.execute(f"PRAGMA busy_timeout = {_WAIT * 1000}")


def _forgotten(path: Path) -> Path:
    """Session ids to keep out. A file of its own, so that rebuilding the index does not bring them back."""
    return path.with_name("forgotten.txt")


def _kept_out(path: Path) -> set[str]:
    listed = _forgotten(path)
    return set(listed.read_text(encoding="utf-8", errors="replace").splitlines()) if listed.exists() else set()


def _scrub(db: sqlite3.Connection) -> None:
    """Deleting a row only marks its place as free. This writes the file anew without it."""
    db.execute("INSERT INTO words (words) VALUES ('optimize')")
    db.commit()
    db.execute("VACUUM")


def _masked_by(db: sqlite3.Connection) -> bool:
    """Whether today's rules have been over everything. An older program that is still running reads new files with its
    own rules, so the mark also names the update it was made in: that program changes `built_at` and not the mark."""
    meta = dict(db.execute("SELECT key, value FROM meta WHERE key IN ('masked_by', 'built_at')"))
    return meta.get("masked_by") == f"{RULES} {meta.get('built_at')}"


def _mask_again(db: sqlite3.Connection) -> None:
    """Apply today's rules to what earlier ones let through. Reading the files again is no way out:
    Claude Code has deleted some of them."""
    for session_id, title in db.execute("SELECT id, title FROM sessions").fetchall():
        if (masked := redact(title)) != title:
            db.execute("UPDATE sessions SET title = ? WHERE id = ?", (masked, session_id))
    for passage, text in db.execute("SELECT id, text FROM passages").fetchall():
        if (masked := redact(text)) != text:
            db.execute("UPDATE passages SET text = ? WHERE id = ?", (masked, passage))
            db.execute("UPDATE words SET terms = ? WHERE rowid = ?", (" ".join(terms(masked)), passage))


def forget(path: Path, session_id: str, say: Say = lambda text: None) -> bool:
    """Remove a session and never read it again. False if it was not known, but it is still kept out.

    Also for a file that cannot be read, by its name, so that it no longer keeps a no from being a no."""
    db = _create(path, say)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")  # also for the list, or two at once would each write their own
            # If another process has just written the file anew, SQLite does not see the tables when a deletion is the
            # first thing it is asked for: "no such table: sessions". After any reading it does.
            db.execute("SELECT 1 FROM sessions LIMIT 1").fetchone()
            if session_id not in (out := _kept_out(path)):
                put(_forgotten(path), "".join(f"{one}\n" for one in sorted(out | {session_id})).encode())
            known = db.execute("DELETE FROM sessions WHERE id = ?", (session_id,)).rowcount > 0
            for (file,) in db.execute("SELECT path FROM files WHERE problem IS NOT NULL").fetchall():
                if Path(file).stem == session_id:
                    db.execute("UPDATE files SET problem = NULL WHERE path = ?", (file,))
                    known = True
        _scrub(db)
        return known
    finally:
        db.close()


def stored(path: Path, session_id: str) -> Session | None:
    """A session as the index remembers it, for when its own file is gone."""
    db = connect(path)
    try:
        row = db.execute(
            "SELECT title, project, started, last_active, path FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return None
        title, project, started, last, file = row
        turns = tuple(
            Turn(Role(role), text, datetime.fromisoformat(at), line, block)
            for role, text, at, line, block in db.execute(
                "SELECT role, text, at, line, block FROM passages WHERE session_id = ? AND field != ? "
                "ORDER BY line, block",
                (session_id, Field.TITLE),
            )
        )
        began, ended = datetime.fromisoformat(started), datetime.fromisoformat(last)
        places: list[tuple[str, int]] = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'places'").fetchone():  # an older index has none
            places = db.execute(
                "SELECT folder, times FROM places WHERE session_id = ? AND times > 0", (session_id,)
            ).fetchall()
        return Session(session_id, title, project, began, ended, turns, file, tuple(places))
    finally:
        db.close()


def _fields(turns: tuple[Turn, ...]) -> Iterable[tuple[Field, Turn]]:
    """Name each turn. The last assistant text before the person speaks again is the answer."""
    closing = None
    marked: list[tuple[Field, Turn]] = []
    for turn in turns:
        if turn.role is Role.USER:
            closing = None
            marked.append((Field.ASK, turn))
        elif turn.role is Role.TOOL:
            marked.append((Field.TOOL, turn))
        else:
            if closing is not None:
                marked[closing] = (Field.WORK, marked[closing][1])
            closing = len(marked)
            marked.append((Field.ANSWER, turn))
    return marked


def _write(db: sqlite3.Connection, session: Session, fields: frozenset[Field]) -> None:
    db.execute(
        "INSERT INTO sessions VALUES (?,?,?,?,?,?)",
        (
            session.id,
            session.path,
            redact(session.title),
            session.project,
            stamp(session.started),
            stamp(session.last_active),
        ),
    )

    counted = ("", 0)  # so that a session that opened nothing differs from one that an older version read
    db.executemany("INSERT INTO places VALUES (?,?,?)", [(session.id, *one) for one in (counted, *session.places)])

    def add(field: Field, role: Role, at: datetime, line: int, block: int, text: str, words: str) -> None:
        row = db.execute(
            "INSERT INTO passages (session_id, field, role, at, line, block, text) VALUES (?,?,?,?,?,?,?)",
            (session.id, field, role, stamp(at), line, block, text),
        )
        db.execute("INSERT INTO words (rowid, terms) VALUES (?, ?)", (row.lastrowid, words))

    first = session.turns[0]
    if Field.TITLE in fields:
        title = redact(session.title)
        add(Field.TITLE, Role.USER, first.at, first.line, first.block, title, " ".join(terms(title)))
    for field, turn in _fields(session.turns):
        if field in fields:  # first, because most of a session is tool output, which is not kept
            text = redact(turn.text)
            add(field, turn.role, turn.at, turn.line, turn.block, text, " ".join(terms(text)))


def refresh(
    path: Path,
    files: Iterable[Path],
    *,
    is_own: Callable[[Session], bool] = lambda session: False,
    fields: frozenset[Field] = DEFAULT_FIELDS,
    now: datetime | None = None,
    keep: timedelta | None = None,
    say: Say = lambda text: None,
) -> Refresh:
    """Bring the index up to date in one transaction. Unchanged files are not read again.

    A session whose file is gone stays in the index: Claude Code deletes old files,
    and the answers in them are what this tool is for. `keep` is how long it stays.
    """
    db = _create(path, say)
    read = unchanged = skipped = 0
    now = now or datetime.now(UTC)
    oldest = stamp(now - keep) if keep else ""
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")  # so that `forget` comes wholly before this or wholly after
            if again := not _masked_by(db):
                _mask_again(db)
            seen = dict(db.execute("SELECT path, stamp FROM files WHERE problem IS NULL"))
            for (once_more,) in db.execute(_NOT_COUNTED).fetchall():
                seen.pop(once_more, None)
            forgotten = _kept_out(path)
            new, size = [], 0
            for file in files:
                try:
                    info = file.stat()
                except FileNotFoundError:
                    continue  # Claude Code removed it a moment ago
                mark = f"{info.st_size}:{info.st_mtime_ns}"
                if seen.get(str(file)) == mark:
                    unchanged += 1
                    continue
                new.append((file, mark))
                size += info.st_size
            if size > LONG:
                say(
                    f"Reading {len(new)} past sessions that are new to me ({size // 1_000_000} MB). Next time is quick."
                )
            for file, mark in new:
                problem, session = None, None
                try:
                    session = read_session(file)
                except (UnreadableSession, OSError) as error:
                    problem = None if file.stem in forgotten else str(error)
                db.execute(
                    "INSERT INTO files VALUES (?,?,?)"
                    " ON CONFLICT(path) DO UPDATE SET stamp = excluded.stamp, problem = excluded.problem",
                    (str(file), mark, problem),
                )
                if problem:
                    continue  # what was read from it earlier is still good
                db.execute("DELETE FROM sessions WHERE path = ?", (str(file),))
                out = session is None or is_own(session) or bool({session.id, file.stem} & forgotten)
                if out or stamp(session.last_active) < oldest:
                    skipped += 1
                    continue
                other = db.execute("SELECT last_active FROM sessions WHERE id = ?", (session.id,)).fetchone()
                if other and other[0] > stamp(session.last_active):
                    skipped += 1  # two files with one session: the one that goes on longer has it all
                    continue
                db.execute("DELETE FROM sessions WHERE id = ?", (session.id,))
                _write(db, session, fields)
                read += 1
            expired = db.execute("DELETE FROM sessions WHERE last_active < ?", (oldest,)).rowcount
            db.execute("INSERT OR REPLACE INTO meta VALUES ('built_at', ?)", (stamp(now),))
            done = "INSERT OR REPLACE INTO meta VALUES ('masked_by', ?)", (f"{RULES} {stamp(now)}",)
            if not again:
                db.execute(*done)
            for (gone,) in db.execute("SELECT path FROM files WHERE problem IS NOT NULL").fetchall():
                if not Path(gone).exists():  # it can never be read again, so it no longer keeps a no from being a no
                    # Not deleted: what was read from it earlier would go with it.
                    db.execute("UPDATE files SET problem = NULL WHERE path = ?", (gone,))
            broken = unread(db)
        if expired or again:
            _scrub(db)
        if again:  # only now, so that whoever is stopped before this does it all again
            with db:
                db.execute(*done)
    finally:
        db.close()
    return Refresh(read, unchanged, skipped, broken)
