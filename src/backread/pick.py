"""Pick the past session that answers a question, or say why none was picked.

Two steps, kept apart so each can be measured on its own:
`search` finds likely sessions, `decide` says whether any of them is safe to use.
"""

from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .index import Field, IndexBroken, Unread, connect, stamp, unread
from .model import Candidate, Excerpt, Outcome, PickResult, Role
from .text import identifiers, terms, tickets

# How much one matching passage counts, and how fast repeats stop adding.
WEIGHT = {Field.TITLE: 2.0, Field.ASK: 1.0, Field.ANSWER: 1.5, Field.WORK: 0.5, Field.TOOL: 0.5}
SATURATION = 0.8
SHOWN = 3
NEAR = 2  # offered with a "none"; `backread eval` says how often the right one is among them
EXCERPT = 280

# Below this share of the question's information, a session is not worth showing.
# Set on evals/tune.json, never on the held-out questions.
WORTH_SHOWING = 0.10


@dataclass(slots=True)
class Hit:
    session_id: str
    title: str
    project: str
    path: str
    last_active: datetime
    score: float  # share of the question's information found in the session, 0 to 1
    names: frozenset[str]  # identifiers from the question that this session contains
    passages: tuple[int, ...]  # best match first
    superseded_by: str | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    outcome: Outcome
    chosen: tuple[tuple[Hit, str], ...] = ()  # with the reason for each
    note: str | None = None
    said: tuple[tuple[str, str, str], ...] = ()  # session, verdict and reason, as the judge gave them, for the eval
    near: tuple[Hit, ...] = ()  # to offer with a "none", when it knows better than the search
    failed: bool = False  # the model did, at some point, and the note says how


Judge = Callable[[sqlite3.Connection, str, datetime, Sequence[Hit]], Decision]


def _hit(db: sqlite3.Connection, session_id: str, before: str) -> Hit | None:
    """None when it has just been forgotten, while the model was thinking."""
    row = db.execute(
        "SELECT title, project, path, "
        "(SELECT max(at) FROM passages WHERE session_id = s.id AND at < ?) FROM sessions s WHERE id = ?",
        (before, session_id),
    ).fetchone()
    if row is None or row[3] is None:
        return None
    title, project, path, last = row
    return Hit(session_id, title, project, path, datetime.fromisoformat(last), 0.0, frozenset(), ())


def search(db: sqlite3.Connection, question: str, asked_at: datetime, limit: int = 8) -> list[Hit]:
    """Rank sessions by how much of the question they cover, using only text older than it."""
    before = stamp(asked_at)
    total = db.execute("SELECT count(DISTINCT session_id) FROM passages WHERE at < ?", (before,)).fetchone()[0]
    found: dict[str, dict[str, float]] = {}  # term -> session -> amount
    matched: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))  # session -> passage -> amount
    rarity: dict[str, float] = {}
    for term in dict.fromkeys(terms(question)):
        rows = db.execute(
            "SELECT p.id, p.session_id, p.field FROM words JOIN passages p ON p.id = words.rowid "
            "WHERE words MATCH ? AND p.at < ?",
            (f'"{term}"', before),
        ).fetchall()
        if not rows and not term.isascii():
            continue  # a pair of characters that straddles two Chinese words, not a missing word
        amounts: dict[str, float] = defaultdict(float)
        for _, session_id, field in rows:
            amounts[session_id] += WEIGHT[Field(field)]
        rarity[term] = math.log(1 + (total - len(amounts) + 0.5) / (len(amounts) + 0.5))
        found[term] = amounts
        for passage, session_id, field in rows:
            matched[session_id][passage] += rarity[term] * WEIGHT[Field(field)]
    whole = sum(rarity.values())
    score: dict[str, float] = defaultdict(float)
    for term, amounts in found.items():
        for session_id, amount in amounts.items():
            score[session_id] += rarity[term] * amount / (amount + SATURATION) / whole
    asked = identifiers(question)
    hits = []
    for session_id in sorted(score, key=lambda s: (-score[s], s))[:limit]:
        if not (hit := _hit(db, session_id, before)):
            continue
        hit.score = score[session_id]
        hit.names = frozenset(n for n in asked if all(session_id in found[t] for t in terms(n)))
        hit.passages = tuple(sorted(matched[session_id], key=lambda p: (-matched[session_id][p], p)))
        hits.append(hit)
    return _follow_tickets(db, hits, before)


def hits_for(db: sqlite3.Connection, sessions: Sequence[str], before: str, known: set[str]) -> list[Hit]:
    """Sessions that were found in another way than by words, for a judge that takes hits."""
    hits = _follow_tickets(db, [hit for one in sessions if (hit := _hit(db, one, before))], before)
    return [hit for hit in hits if hit.session_id not in known]


def _follow_tickets(db: sqlite3.Connection, hits: list[Hit], before: str) -> list[Hit]:
    """Put a reopened ticket's newest session ahead of the older ones.

    Same ticket in what the person asked, later date: the later session had the
    earlier conclusion in front of it. Corrections without a shared ticket need a judge.
    """
    asks = defaultdict(set)
    for session_id, text in db.execute(
        "SELECT session_id, text FROM passages WHERE field IN ('title', 'ask') AND at < ?", (before,)
    ):
        for ticket in tickets(text):
            asks[ticket].add(session_id)
    known = {h.session_id: h for h in hits}
    out: list[Hit] = []
    for hit in hits:
        same = {s for ids in asks.values() if hit.session_id in ids for s in ids}
        others = [other for s in same if (other := known.get(s) or _hit(db, s, before))]
        latest = max(others, key=lambda h: h.last_active, default=hit)
        if latest.session_id != hit.session_id and latest.last_active > hit.last_active:
            hit.superseded_by = latest.session_id
            known[latest.session_id] = latest  # or a second old one of this ticket would bring it once more
            if latest not in out:
                latest.score = max(latest.score, hit.score)
                latest.names = latest.names | hit.names
                latest.passages = latest.passages or _closing(db, latest.session_id, before)
                out.append(latest)
        if hit not in out:
            out.append(hit)
    return out


def _opening(db: sqlite3.Connection, session_id: str, before: str) -> list[int]:
    said = "SELECT id FROM passages WHERE session_id = ? AND field = 'ask' AND at < ? ORDER BY line, block LIMIT 1"
    return [passage for (passage,) in db.execute(said, (session_id, before))]


def _closing(db: sqlite3.Connection, session_id: str, before: str) -> tuple[int, ...]:
    return tuple(
        i
        for (i,) in db.execute(
            "SELECT id FROM passages WHERE session_id = ? AND field = 'answer' AND at < ? ORDER BY id DESC LIMIT 1",
            (session_id, before),
        )
    )


def by_rules(db: sqlite3.Connection, question: str, asked_at: datetime, hits: Sequence[Hit]) -> Decision:
    """Use a session unasked only on hard evidence: it alone has every name the question gives.

    Similar wording is never enough, because on wording a session about the wrong
    thing scores as high as the right one.
    """
    asked = identifiers(question)
    current = [h for h in hits if h.superseded_by is None]
    exact = [h for h in current if asked and h.names == asked]
    if len(exact) == 1:
        return Decision(Outcome.PICKED, ((exact[0], f"the only session about {', '.join(sorted(asked))}"),))
    shown = [h for h in hits if h.score >= WORTH_SHOWING][:SHOWN]
    if not shown:
        return Decision(Outcome.NONE)
    return Decision(Outcome.CANDIDATES, tuple((h, _why(h)) for h in shown))


def _why(hit: Hit) -> str:
    if hit.superseded_by:
        return "same ticket, but a later session came back to it"
    if hit.names:
        return f"mentions {', '.join(sorted(hit.names))}"
    return f"covers {hit.score:.0%} of the question's wording"


def pick(index: Path, question: str, asked_at: datetime, judge: Judge = by_rules) -> PickResult:
    """The whole step. Never raises for a bad index: that is an answer of its own."""
    try:
        db = connect(index)
    except IndexBroken as problem:
        return PickResult(Outcome.FAILED, error=str(problem))
    try:
        built = datetime.fromisoformat(db.execute("SELECT value FROM meta WHERE key = 'built_at'").fetchone()[0])
        hits = search(db, question, asked_at)
        decision = judge(db, question, asked_at, hits)
        broken = unread(db)
        chosen = tuple(_candidate(db, hit, reason, stamp(asked_at)) for hit, reason in decision.chosen)
        near = ()
        if decision.outcome is Outcome.NONE:
            near = tuple(
                _candidate(db, hit, _why(hit) if hit.superseded_by else _closest(hit), stamp(asked_at))
                for hit in (decision.near or hits)[:NEAR]
            )
        if decision.outcome is Outcome.NONE and broken:
            return PickResult(
                Outcome.FAILED,
                index_age=built,
                near=near,
                error=_not_a_no(broken),
                note=decision.note,
            )
        return PickResult(decision.outcome, chosen, index_age=built, near=near, note=decision.note)
    except sqlite3.Error as problem:
        return PickResult(Outcome.FAILED, error=f"index at {index} cannot be searched: {problem}")
    finally:
        db.close()


def _closest(hit: Hit) -> str:
    return "closest by its words" if hit.score else "closest by what it is about"


def _not_a_no(broken: tuple[Unread, ...]) -> str:
    named = ", ".join(Path(one.path).stem for one in broken[:3])
    named += f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    some = "1 session file" if len(broken) == 1 else f"{len(broken)} session files"
    return f"none fits, but {some} could not be read, so this is not a no: {named}. {broken[0].advice}"


def _candidate(db: sqlite3.Connection, hit: Hit, reason: str, before: str) -> Candidate:
    found = _excerpt(db, *hit.passages[:1], *_closing(db, hit.session_id, before), path=hit.path)
    # Without a matching word and without an answer, what was asked is all there is.
    excerpts = found or _excerpt(db, *_opening(db, hit.session_id, before), path=hit.path)
    return Candidate(
        hit.session_id,
        hit.title,
        hit.project,
        hit.last_active,
        round(hit.score, 3),
        excerpts,
        reason,
        hit.superseded_by,
    )


def _excerpt(db: sqlite3.Connection, *passages: int, path: str) -> tuple[Excerpt, ...]:
    """Without those that are gone, because the session was read again while the model was thinking."""
    found = []
    for passage in dict.fromkeys(passages):
        row = db.execute("SELECT field, role, at, line, block, text FROM passages WHERE id = ?", (passage,)).fetchone()
        if row:
            field, role, at, line, block, text = row
            start = len(text) - len(text.lstrip()) if field != Field.TITLE else 0
            said = text[start : start + EXCERPT].rstrip()
            found.append(Excerpt(said, Role(role), datetime.fromisoformat(at), path, line, block, start))
    return tuple(found)
