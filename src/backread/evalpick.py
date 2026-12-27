"""Score picking on a question set, and write a report anyone can regenerate.

The held-out set is scored in totals only. Showing which held-out questions went
wrong would turn it into a second tuning set.
"""

from __future__ import annotations

import math
import random
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import evalset
from .index import DEFAULT_FIELDS, Field, connect, refresh
from .model import Outcome
from .pick import NEAR, Judge, pick, search


@dataclass(frozen=True, slots=True)
class Rank:
    question: evalset.Question
    place: int | None  # 1 is first, None is not found


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a share. Holds up at small n, where the usual one does not."""
    if n == 0:
        return 0.0, 1.0
    p = hits / n
    middle = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, middle - half), min(1.0, middle + half)


def paired_gain(new: list[bool], old: list[bool], rounds: int = 10_000, seed: int = 7) -> tuple[float, float, float]:
    """Gain of one system over another on the same questions, with a 95% bootstrap interval."""
    pairs = [int(a) - int(b) for a, b in zip(new, old, strict=True)]
    dice = random.Random(seed)
    means = sorted(sum(dice.choices(pairs, k=len(pairs))) / len(pairs) for _ in range(rounds))
    return sum(pairs) / len(pairs), means[int(rounds * 0.025)], means[int(rounds * 0.975)]


def ranks(sessions: list[dict], questions: list[evalset.Question], fields: frozenset[Field]) -> list[Rank]:
    with tempfile.TemporaryDirectory() as folder:
        index = Path(folder) / "index.db"
        refresh(index, evalset.write_files(sessions, Path(folder) / "projects"), fields=fields)
        db = connect(index)
        try:
            return [Rank(q, _place(db, q)) for q in questions if q.gold]
        finally:
            db.close()


def _place(db: sqlite3.Connection, question: evalset.Question) -> int | None:
    found = [h.session_id for h in search(db, question.text, question.asked_at)]
    return next((i for i, s in enumerate(found, start=1) if s in question.gold), None)


@dataclass(frozen=True, slots=True)
class Row:
    question: evalset.Question
    outcome: Outcome
    shown: tuple[str, ...]
    fell_back: bool = False
    said: tuple[tuple[str, str, str], ...] = ()
    place: int | None = None  # of the right one in the search
    near: tuple[str, ...] = ()  # offered with a "none"

    @property
    def right(self) -> bool:
        return bool(self.question.gold & set(self.shown)) if self.question.gold else self.outcome is Outcome.NONE


def decisions(sessions: list[dict], questions: list[evalset.Question], judge: Judge, jobs: int = 1) -> list[Row]:
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs) as pool:
        index = Path(folder) / "index.db"
        refresh(index, evalset.write_files(sessions, Path(folder) / "projects"))

        def answer(q: evalset.Question) -> Row:
            seen: dict = {}

            def watched(db, question, asked_at, hits):
                seen["hits"] = [h.session_id for h in hits]
                decision = judge(db, question, asked_at, hits)
                seen["said"], seen["failed"] = decision.said, decision.failed
                return decision

            result = pick(index, q.text, q.asked_at, watched)
            shown = tuple(c.session_id for c in result.candidates)
            place = next((n for n, one in enumerate(seen.get("hits", ()), start=1) if one in q.gold), None)
            near = tuple(c.session_id for c in result.near)
            return Row(q, result.outcome, shown, seen.get("failed", False), seen.get("said", ()), place, near)

        return list(pool.map(answer, questions))


def _share(hits: int, n: int) -> str:
    if not n:
        return "–"
    low, high = wilson(hits, n)
    return f"{hits}/{n} = {hits / n:.0%} ({low:.0%}–{high:.0%})"


def report(name: str, judge_name: str, title: list[Rank], full: list[Rank], rows: list[Row], sessions: int) -> str:
    def top(found: list[Rank], k: int) -> list[bool]:
        return [r.place is not None and r.place <= k for r in found]

    gain = {k: paired_gain(top(full, k), top(title, k)) for k in (1, 3)}
    picked = [r for r in rows if r.outcome is Outcome.PICKED]
    answerable = [r for r in rows if r.question.gold]
    empty = [r for r in rows if not r.question.gold]
    said_none = [r for r in rows if r.outcome is Outcome.NONE]
    kinds = sorted({r.question.kind for r in full})
    lines = [
        f"# Picking a past session: `{name}` questions",
        "",
        f"{sessions} invented sessions, {len(rows)} invented questions, {len(empty)} of which have no answer. "
        f"Run {datetime.now(UTC):%Y-%m-%d}, judge: `{judge_name}`. Brackets are 95% intervals.",
        "",
        "## Finding the session",
        "",
        "| | Titles only | Titles, asks and answers | Gain |",
        "|---|---|---|---|",
    ]
    for k, label in ((1, "Right one first"), (3, "Right one in the first three")):
        a, b = top(title, k), top(full, k)
        g, low, high = gain[k]
        gained = f"{g * 100:+.0f} points ({low * 100:+.0f} to {high * 100:+.0f})"
        lines.append(f"| {label} | {_share(sum(a), len(a))} | {_share(sum(b), len(b))} | {gained} |")
    near = top(full, NEAR)
    lines += ["", f"Right one in the first {NEAR}: {_share(sum(near), len(near))}."]
    lines += ["", "| Kind | Titles only, first | First | First three |", "|---|---|---|---|"]
    for kind in kinds:
        a = [r for r in title if r.question.kind == kind]
        b = [r for r in full if r.question.kind == kind]
        lines.append(f"| {kind} | {sum(top(a, 1))}/{len(a)} | {sum(top(b, 1))}/{len(b)} | {sum(top(b, 3))}/{len(b)} |")
    lines += [
        "",
        "## Deciding whether to use it",
        "",
        "| | |",
        "|---|---|",
        f"| Used one without asking, and it was right | {_share(sum(r.right for r in picked), len(picked))} |",
        f"| Questions settled that way | {_share(len(picked), len(rows))} |",
        f"| Had an answer, and it was picked or shown | {_share(sum(r.right for r in answerable), len(answerable))} |",
        f"| Had no answer, and it said so | {_share(sum(r.right for r in empty), len(empty))} |",
        f'| Said "none", and that was true | {_share(sum(r.right for r in said_none), len(said_none))} |',
    ]
    wrongly = [r for r in said_none if r.question.gold]
    offered = sum(bool(r.question.gold & set(r.near)) for r in wrongly)
    lines += [f'| Said "none" wrongly, but offered the right one with it | {_share(offered, len(wrongly))} |', ""]
    if fell_back := sum(r.fell_back for r in rows):
        lines += [
            f"**The model failed at some point on {fell_back} of {len(rows)} questions.**",
            "",
        ]
    return "\n".join(lines)


def told(row: Row) -> str:
    """One tuning question in a line, and why, when it went wrong. Never for held-out ones."""
    q = row.question
    line = f"{q.id} {q.kind}: {'ok' if row.right else 'WRONG'}, {row.outcome}"
    if q.gold:
        line += f", the search had it {f'at {row.place}' if row.place else 'nowhere'}"
    if not row.right:
        wanted = [f"{verdict} to the right one ({reason})" for one, verdict, reason in row.said if one in q.gold]
        taken = [f"{verdict} to {one[:8]} ({reason})" for one, verdict, reason in row.said if one in row.shown]
        unseen = ["no verdict on the right one"] if q.gold and row.said and not wanted else []
        line += "".join(f"; {what}" for what in [*unseen, *wanted, *taken])
    return line


def run(path: Path, judge: Judge, judge_name: str, jobs: int = 1) -> tuple[str, list[Row]]:
    sessions, questions = evalset.load(path)
    title = ranks(sessions, questions, frozenset({Field.TITLE}))
    full = ranks(sessions, questions, DEFAULT_FIELDS)
    rows = decisions(sessions, questions, judge, jobs)
    return report(path.stem, judge_name, title, full, rows, len(sessions)), rows
