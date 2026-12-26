"""Everything that must survive a restart: what came in, what waits for a person, what goes out.

Waiting is a row here, not a running process.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

from .files import database

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY, question TEXT NOT NULL, destination TEXT NOT NULL, at TEXT NOT NULL,
  state TEXT NOT NULL, options TEXT NOT NULL DEFAULT '[]', session TEXT, message TEXT,
  shown INTEGER NOT NULL DEFAULT 0, asked TEXT, aside TEXT NOT NULL DEFAULT '', again INTEGER NOT NULL DEFAULT 0,
  round INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE IF NOT EXISTS drafts (
  id TEXT NOT NULL, version INTEGER NOT NULL, question TEXT NOT NULL, destination TEXT NOT NULL, text TEXT NOT NULL,
  evidence TEXT NOT NULL, repo TEXT NOT NULL, commit_id TEXT NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL,
  at TEXT NOT NULL, shown INTEGER NOT NULL DEFAULT 0, session TEXT, PRIMARY KEY (id, version)
) STRICT;
CREATE TABLE IF NOT EXISTS outbox (
  key TEXT PRIMARY KEY, destination TEXT NOT NULL, text TEXT NOT NULL, state TEXT NOT NULL, receipt TEXT,
  problem TEXT, at TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS cards (
  id INTEGER PRIMARY KEY, event TEXT, draft TEXT, turn INTEGER NOT NULL, card TEXT NOT NULL,
  says TEXT NOT NULL DEFAULT '', over INTEGER NOT NULL DEFAULT 0, at TEXT NOT NULL
) STRICT;
"""


class Stage(StrEnum):
    NEW = "new"
    CHOOSING = "choosing"  # the person has to say which past session is meant
    DONE = "done"
    OVER_LIMIT = "over_limit"


class DraftState(StrEnum):
    WAITING = "waiting"
    APPROVED = "approved"
    DROPPED = "dropped"
    STALE = "stale"
    REPLACED = "replaced"  # the owner chose another past session; it comes back if that look fails


class Sending(StrEnum):
    PENDING = "pending"
    SENDING = "sending"  # if a process dies here, nobody knows whether it went out
    UNKNOWN = "unknown"  # the other side did not answer
    SENT = "sent"
    UNTOLD = "refused, and the owner has not heard of it"
    REFUSED = "refused"
    LOST_UNTOLD = "nobody can say, and the owner has not heard of it"
    LOST = "nobody can say"  # whether it arrived. It is never sent again


@dataclass(frozen=True, slots=True)
class Source:
    """One look-up a sentence rests on, kept so that it can be repeated before sending."""

    probe: str
    args: dict
    quote: str
    place: str  # for people: "db/schema.sql:4"


@dataclass(frozen=True, slots=True)
class Option:
    """A past session the person can choose."""

    session: str
    title: str
    day: str
    reason: str


@dataclass(frozen=True, slots=True)
class Event:
    id: str
    question: str
    destination: dict
    state: Stage
    options: tuple[Option, ...] = ()  # while choosing: which one is meant. After that: what can be used instead
    session: str | None = None  # what the person chose; "" means none of them
    message: str | None = None  # why there is no draft, or while choosing, what the owner should know first
    asked: str | None = None  # the question as it was understood from the thread; None: not worked out yet
    aside: str = ""  # what the owner should know about how that went
    again: bool = False  # it did not work out, for a reason that may pass
    round: int = 0  # goes up when the owner sends it back to work, so a card from before can be told apart
    at: datetime | None = None

    @property
    def for_owner(self) -> str:
        """What was written, and what it was taken to mean, so that a misreading can be seen."""
        if not self.asked or self.asked == self.question:
            return self.question
        return f"{self.question or '(only a mention)'}\nI read the thread as: {self.asked}"


@dataclass(frozen=True, slots=True)
class Draft:
    id: str
    version: int
    question: str
    destination: dict
    text: str
    evidence: tuple[Source, ...]
    repo: str
    commit: str
    state: DraftState = DraftState.WAITING
    note: str = ""
    session: str | None = None  # the past session that was asked for when this was written, as in Event

    @property
    def digest(self) -> str:
        """What a person approves: this version, this exact text, to this exact place."""
        parts = [self.version, self.destination, self.text]
        if len(self.text) > 2900:  # cards made before 013 cut these short, so a press on one of those must not count
            parts.append("shown whole")
        whole = json.dumps(parts, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(whole.encode()).hexdigest()[:32]


@dataclass(frozen=True, slots=True)
class Out:
    key: str
    destination: dict
    text: str
    state: Sending
    receipt: str | None = field(default=None)
    problem: str | None = field(default=None)
    at: datetime = field(default_factory=lambda: datetime.now(UTC))  # when it got into this state


@dataclass(frozen=True, slots=True)
class Card:
    """Something with buttons that was shown to the owner: a draft, or a question to them."""

    id: int
    event: str | None  # the question this was about; None for a draft
    draft: str | None
    turn: int  # the draft's version, or the question's round
    card: dict  # whatever the channel needs to change it
    says: str  # what was written on it since


def draft_id(event_id: str) -> str:
    """Always the same for one event, so working on it twice cannot make two drafts."""
    return hashlib.sha256(event_id.encode()).hexdigest()[:16]


@contextmanager
def only_sender(path: Path) -> Iterator[None]:
    """One process sends at a time, so a recovery never races a send that is still running. `path`: of the store."""
    lock = path.with_suffix(".sending")
    lock.touch(mode=0o600)
    with lock.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path: Path) -> None:
        self._lock = threading.RLock()
        self._path = path
        self._db = database(path, isolation_level=None, timeout=10, check_same_thread=False)
        try:
            self._tables()
        except BaseException:
            self._db.close()  # or it keeps the file locked, and the next try waits for it
            raise
        self._file = path.stat().st_ino

    def _tables(self) -> None:
        self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript(_SCHEMA)
        self._since("events", "asked", "TEXT")  # 006
        self._since("events", "aside", "TEXT NOT NULL DEFAULT ''")
        self._since("events", "again", "INTEGER NOT NULL DEFAULT 0")  # 015
        self._since("drafts", "session", "TEXT")
        self._since("events", "round", "INTEGER NOT NULL DEFAULT 0")  # 016
        if self._db.execute("PRAGMA user_version").fetchone() == (0,):  # made before 008: options stayed when used
            self._db.execute("UPDATE events SET options = '[]' WHERE state = ?", (Stage.DONE,))
            self._db.execute("PRAGMA user_version = 8")

    def moved(self) -> bool:
        """Whether the file was taken away, as a person does with a damaged one. What is written here is lost then."""
        try:
            return self._path.stat().st_ino != self._file
        except FileNotFoundError:
            return True

    def _since(self, table: str, column: str, kind: str) -> None:
        """A column that older files do not have."""
        if column not in {name for _, name, *_ in self._db.execute(f"PRAGMA table_info({table})")}:
            try:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            except sqlite3.OperationalError as problem:
                if "duplicate column" not in str(problem):  # another process was quicker
                    raise

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                if self._db.in_transaction:  # on a full disk, SQLite has done this itself
                    self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _read(self, sql: str, *args: object) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def expire(self, before: datetime) -> None:
        """Drop what is old, but not what still waits for a person or for the network."""
        old, changes = before.isoformat(), self._db.total_changes
        with self._write() as db:
            db.execute(
                "DELETE FROM outbox WHERE at < ? AND state IN (?, ?, ?)",
                (old, Sending.SENT, Sending.REFUSED, Sending.LOST),
            )
            db.execute(
                "DELETE FROM drafts WHERE at < ? AND id NOT IN (SELECT id FROM drafts WHERE state = ?) "
                "AND id NOT IN (SELECT key FROM outbox)",
                (old, DraftState.WAITING),
            )
            waiting = {one for [one] in db.execute("SELECT id FROM drafts WHERE state = ?", (DraftState.WAITING,))}
            over = db.execute(
                "SELECT id FROM events WHERE at < ? AND state NOT IN (?, ?)", (old, Stage.CHOOSING, Stage.NEW)
            ).fetchall()
            for [event_id] in over:
                if draft_id(event_id) not in waiting:  # with its question gone, it could not be looked at again
                    db.execute("DELETE FROM events WHERE id = ?", (event_id,))
            db.execute(
                "DELETE FROM cards WHERE (over = 1 AND at < ?) "
                "OR (event IS NOT NULL AND event NOT IN (SELECT id FROM events)) "
                "OR (draft IS NOT NULL AND draft NOT IN (SELECT id FROM drafts))",
                (old,),
            )
        if self._db.total_changes > changes:  # so that nothing of it is left in the file
            with self._lock:
                self._db.execute("VACUUM")

    @contextmanager
    def only_sender(self) -> Iterator[None]:
        with only_sender(self._path):
            yield

    # What came in

    def take(self, event_id: str, question: str, destination: dict, per_day: int | None) -> bool:
        """Keep an event. False if it was already here. Over the day's limit it is kept but not worked on."""
        now = datetime.now(UTC)
        since = (now - timedelta(days=1)).isoformat()
        with self._write() as db:
            [taken] = db.execute(
                "SELECT count(*) FROM events WHERE at > ? AND state != ?", (since, Stage.OVER_LIMIT)
            ).fetchone()
            over = per_day is not None and taken >= per_day
            said = db.execute(
                "SELECT 1 FROM events WHERE at > ? AND state = ? AND message IS NOT NULL", (since, Stage.OVER_LIMIT)
            ).fetchone()
            message = (
                f"More than {per_day} questions in a day. I am leaving the rest alone." if over and not said else None
            )
            done = db.execute(
                "INSERT OR IGNORE INTO events (id, question, destination, at, state, message) VALUES (?,?,?,?,?,?)",
                (
                    event_id, question, json.dumps(destination, sort_keys=True), now.isoformat(),
                    Stage.OVER_LIMIT if over else Stage.NEW, message,
                ),
            )  # fmt: skip
            return done.rowcount == 1

    _EVENT = (
        "SELECT id, question, destination, state, options, session, message, asked, aside, again, round, at "
        "FROM events "
    )

    @staticmethod
    def _event(row: tuple) -> Event:
        i, question, where, state, options, session, message, asked, aside, again, turn, at = row
        chosen = tuple(Option(**one) for one in json.loads(options))
        return Event(
            i, question, json.loads(where), Stage(state), chosen, session, message, asked, aside, bool(again), turn,
            datetime.fromisoformat(at),
        )  # fmt: skip

    def event(self, event_id: str) -> Event | None:
        return next((self._event(row) for row in self._read(self._EVENT + "WHERE id = ?", event_id)), None)

    def events(self, state: Stage) -> list[Event]:
        return [self._event(row) for row in self._read(self._EVENT + "WHERE state = ? ORDER BY at", state)]

    def understood(self, event_id: str, asked: str, aside: str) -> None:
        """Kept, so that going on later, after a choice or a crash, is about the same question."""
        with self._write() as db:
            db.execute("UPDATE events SET asked = ?, aside = ? WHERE id = ?", (asked, aside, event_id))

    @staticmethod
    def _kept(options: Iterable[Option]) -> str:
        return json.dumps([asdict(one) for one in options], ensure_ascii=False)

    def ask_which(self, event_id: str, options: list[Option], why: str = "") -> None:
        with self._write() as db:
            db.execute(
                "UPDATE events SET state = ?, options = ?, message = ?, shown = 0 WHERE id = ? AND state = ?",
                (Stage.CHOOSING, self._kept(options), why or None, event_id, Stage.NEW),
            )

    @staticmethod
    def _still(db: sqlite3.Connection, event: Event) -> bool:
        """Whether this is still the work that was started: not finished, and not sent back with another session."""
        found = db.execute(
            "SELECT 1 FROM events WHERE id = ? AND state = ? AND session IS ?", (event.id, Stage.NEW, event.session)
        )
        return found.fetchone() is not None

    def offer(self, event: Event, options: list[Option]) -> None:
        """Keep what the person can use instead. It is shown once the question is finished."""
        with self._write() as db:
            if self._still(db, event):
                db.execute("UPDATE events SET options = ? WHERE id = ?", (self._kept(options), event.id))

    def instead(self, event_id: str, draft_id: str, session: str) -> bool | None:
        """Back to work with a session that was offered, without the draft made so far.

        None: too late, a reply is approved. False: this was not offered, or it is being worked on already.
        """
        with self._write() as db:
            row = db.execute(self._EVENT + "WHERE id = ? AND state = ?", (event_id, Stage.DONE)).fetchone()
            if row is None or session not in [one.session for one in self._event(row).options]:
                return False
            return self._restart(db, event_id, draft_id, session)

    def again(self, event_id: str, draft_id: str) -> bool | None:
        """Back to work on what could not be looked into, or was written from code that has changed since.

        None and False as for `instead`."""
        with self._write() as db:
            row = db.execute(self._EVENT + "WHERE id = ? AND state = ?", (event_id, Stage.DONE)).fetchone()
            if row is None or not (event := self._event(row)).again:
                return False
            return self._restart(db, event_id, draft_id, event.session)

    def stale(self, seen: Draft, event_id: str, note: str, why: str) -> bool:
        """Close a draft whose code has changed, and offer to look again the way it was written. All or nothing.

        False if the draft has moved on. One that is stale already is only offered again."""
        with self._write() as db:
            now = self.draft(seen.id)
            if now is None or now.version != seen.version or now.state not in (DraftState.WAITING, DraftState.STALE):
                return False
            db.execute(
                "UPDATE drafts SET state = ?, note = ? WHERE id = ? AND version = ?",
                (DraftState.STALE, note, now.id, now.version),
            )
            db.execute(
                "UPDATE events SET message = ?, again = 1, shown = 0, session = ? WHERE id = ? AND state = ?",
                (why, now.session, event_id, Stage.DONE),
            )
            return True

    @staticmethod
    def _restart(db: sqlite3.Connection, event_id: str, draft_id: str, session: str | None) -> bool | None:
        if db.execute("SELECT 1 FROM outbox WHERE key = ?", (draft_id,)).fetchone():
            return None
        db.execute(
            "UPDATE drafts SET state = ? WHERE id = ? AND state = ?",
            (DraftState.REPLACED, draft_id, DraftState.WAITING),
        )
        db.execute(
            "UPDATE events SET state = ?, session = ?, message = NULL, shown = 0, again = 0, round = round + 1 "
            "WHERE id = ?",
            (Stage.NEW, session, event_id),
        )
        return True

    def let_go(self, seen: Event) -> bool:
        """The owner does not want to know any more. False if it has moved on since they looked.

        A look that is still running finds nothing to add to."""
        with self._write() as db:
            done = db.execute(
                "UPDATE events SET state = ?, options = '[]', message = NULL, again = 0, round = round + 1 "
                "WHERE id = ? AND state = ? AND round = ?",
                (Stage.DONE, seen.id, seen.state, seen.round),
            )
            return done.rowcount == 1

    def choose(self, event_id: str, session: str) -> bool:
        """Back to work with this session. Only something that was offered can be chosen."""
        with self._write() as db:
            row = db.execute(self._EVENT + "WHERE id = ? AND state = ?", (event_id, Stage.CHOOSING)).fetchone()
            if row is None or (session and session not in [one.session for one in self._event(row).options]):
                return False
            db.execute(
                "UPDATE events SET state = ?, session = ?, options = '[]', message = NULL, round = round + 1 "
                "WHERE id = ?",
                (Stage.NEW, session, event_id),
            )
            return True

    def give_up(self, event: Event, draft_id: str, why: str, again: bool = False) -> None:
        """Finish without a new draft. One that was closed for this look is open again, as a new version.

        `again`: it did not work out for a reason that may pass, so the owner is offered another try."""
        with self._write() as db:
            if not self._still(db, event):
                return
            before = self.draft(draft_id)
            if before and before.state is DraftState.REPLACED:
                self._insert(db, replace(before, version=before.version + 1, state=DraftState.WAITING))
                why += "\nThe draft from before is open again."
            db.execute(
                "UPDATE events SET state = ?, message = ?, shown = 0, again = ? WHERE id = ?",
                (Stage.DONE, why, again, event.id),
            )

    def waiting(self) -> list[tuple[Event, Draft | None]]:
        """What will not go on without the person, or was cut short: with the draft, if there is one to decide on."""
        found = []
        for event in sorted((e for state in Stage for e in self.events(state)), key=lambda e: str(e.at)):
            draft = self.draft(draft_id(event.id))
            if draft and draft.state is DraftState.WAITING:
                found.append((event, draft))
            elif event.state in (Stage.NEW, Stage.CHOOSING) or (
                event.again and self.sending(draft_id(event.id)) is None
            ):
                found.append((event, None))
        return found

    # What the person has not been shown yet. A row counts as shown only after the channel took it,
    # so a crash in between shows it twice rather than never.

    def unshown_events(self) -> list[Event]:
        rows = self._read(
            self._EVENT + "WHERE shown = 0 AND "
            "(state = ? OR message IS NOT NULL OR (state = ? AND options != '[]')) ORDER BY at",
            Stage.CHOOSING, Stage.DONE,
        )  # fmt: skip
        return [self._event(row) for row in rows]

    def unshown_drafts(self) -> list[Draft]:
        ids = self._read("SELECT DISTINCT id FROM drafts WHERE shown = 0 AND state = ? ORDER BY at", DraftState.WAITING)
        return [draft for [one] in ids if (draft := self.draft(one)) and draft.state is DraftState.WAITING]

    def shown(self, what: Event | Draft, card: dict | None = None) -> None:
        """`card`: what the channel gave back, if there are buttons on it that will have to go one day."""
        with self._write() as db:
            if isinstance(what, Draft):
                db.execute("UPDATE drafts SET shown = 1 WHERE id = ? AND version <= ?", (what.id, what.version))
                about = (None, what.id, what.version)
            else:
                told = (what.id, what.state, what.round, what.message)  # and not what came up meanwhile
                db.execute(
                    "UPDATE events SET shown = 1 WHERE id = ? AND state = ? AND round = ? AND message IS ?", told
                )
                about = (what.id, None, what.round)
            if card:
                db.execute(
                    "INSERT INTO cards (event, draft, turn, card, at) VALUES (?,?,?,?,?)",
                    (*about, json.dumps(card, ensure_ascii=False), _now()),
                )

    def show_again(self, event_id: str) -> None:
        """For whoever shows things next: what waits here should come up once more."""
        with self._write() as db:
            draft = self.draft(draft_id(event_id))
            if draft and draft.state is DraftState.WAITING:
                db.execute("UPDATE drafts SET shown = 0 WHERE id = ? AND version = ?", (draft.id, draft.version))
            else:
                db.execute("UPDATE events SET shown = 0 WHERE id = ?", (event_id,))

    def open_cards(self) -> list[Card]:
        """Those on which something may still have to be written."""
        rows = self._read("SELECT id, event, draft, turn, card, says FROM cards WHERE over = 0 ORDER BY id")
        return [Card(i, event, draft, turn, json.loads(card), says) for i, event, draft, turn, card, says in rows]

    def wrote(self, card: Card, says: str, over: bool) -> None:
        with self._write() as db:
            db.execute("UPDATE cards SET says = ?, over = ? WHERE id = ?", (says, over, card.id))

    # What waits for a person

    def add_draft(self, event: Event, draft: Draft) -> None:
        """Finish an event with its draft, in one step. It comes after whatever was drafted before it."""
        with self._write() as db:
            if not self._still(db, event):
                return
            [row] = db.execute(self._EVENT + "WHERE id = ?", (event.id,))
            left = self._kept(one for one in self._event(row).options if one.session != event.session)
            [latest] = db.execute("SELECT coalesce(max(version), 0) FROM drafts WHERE id = ?", (draft.id,)).fetchone()
            self._insert(db, replace(draft, version=latest + 1, session=event.session))
            db.execute("UPDATE events SET state = ?, options = ? WHERE id = ?", (Stage.DONE, left, event.id))

    @staticmethod
    def _insert(db: sqlite3.Connection, d: Draft) -> None:
        evidence = [asdict(source) for source in d.evidence]
        db.execute(
            "INSERT INTO drafts (id, version, question, destination, text, evidence, repo, commit_id, state, note, at, "
            "session) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                d.id, d.version, d.question, json.dumps(d.destination, sort_keys=True), d.text,
                json.dumps(evidence, ensure_ascii=False), d.repo, d.commit, d.state, d.note, _now(), d.session,
            ),
        )  # fmt: skip

    def draft(self, draft_id: str) -> Draft | None:
        """The newest version."""
        rows = self._read(
            "SELECT id, version, question, destination, text, evidence, repo, commit_id, state, note, session "
            "FROM drafts WHERE id = ? ORDER BY version DESC LIMIT 1",
            draft_id,
        )
        for i, v, q, where, text, evidence, repo, commit, state, note, session in rows:
            sources = tuple(Source(**one) for one in json.loads(evidence))
            return Draft(i, v, q, json.loads(where), text, sources, repo, commit, DraftState(state), note, session)
        return None

    def edit(self, seen: Draft, text: str, note: str) -> Draft | None:
        """A new version. None if the draft has moved on since the person looked."""
        with self._write() as db:
            now = self.draft(seen.id)
            if now is None or now.version != seen.version or now.state is not DraftState.WAITING:
                return None
            new = replace(now, version=now.version + 1, text=text, note=note)
            self._insert(db, new)
            return new

    def close(self, seen: Draft, state: DraftState, note: str = "", event_id: str = "") -> bool:
        """`event_id`: the question of a dropped draft. It does not wait for another look any more."""
        with self._write() as db:
            done = db.execute(
                "UPDATE drafts SET state = ?, note = ? WHERE id = ? AND version = ? AND state = ? "
                "AND version = (SELECT max(version) FROM drafts WHERE id = ?)",
                (state, note, seen.id, seen.version, DraftState.WAITING, seen.id),
            )
            if done.rowcount == 1 and state is DraftState.APPROVED:
                db.execute(
                    "INSERT INTO outbox (key, destination, text, state, at) VALUES (?,?,?,?,?)",
                    (seen.id, json.dumps(seen.destination, sort_keys=True), seen.text, Sending.PENDING, _now()),
                )
            if done.rowcount == 1 and state is DraftState.DROPPED:
                db.execute("UPDATE events SET again = 0 WHERE id = ? AND state = ?", (event_id, Stage.DONE))
            return done.rowcount == 1

    # What goes out

    def outbox(self, *states: Sending) -> list[Out]:
        rows = self._read(
            f"SELECT key, destination, text, state, receipt, problem, at FROM outbox "
            f"WHERE state IN ({','.join('?' * len(states))}) ORDER BY at",
            *states,
        )
        return [Out(k, json.loads(d), t, Sending(s), r, p, datetime.fromisoformat(at)) for k, d, t, s, r, p, at in rows]

    def sending(self, key: str) -> Sending | None:
        rows = self._read("SELECT state FROM outbox WHERE key = ?", key)
        return Sending(rows[0][0]) if rows else None

    def mark(self, key: str, old: Sending, new: Sending, *, receipt: str | None = None, problem: str | None = None):
        """Unless another process has settled it meanwhile."""
        with self._write() as db:
            db.execute(
                "UPDATE outbox SET state = ?, receipt = ?, problem = ?, at = ? WHERE key = ? AND state = ?",
                (new, receipt, problem, _now(), key, old),
            )
