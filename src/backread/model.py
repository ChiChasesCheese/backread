"""Types shared by every module. They mirror changes/001-pick-session/design.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class Role(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True, slots=True)
class Turn:
    role: Role
    text: str
    at: datetime
    line: int  # 1-based line in the session file
    block: int  # position inside that line's content list


@dataclass(frozen=True, slots=True)
class Session:
    id: str
    title: str
    project: str
    started: datetime
    last_active: datetime
    turns: tuple[Turn, ...]
    path: str
    places: tuple[tuple[str, int], ...] = ()  # folders it read, changed or went to, and how often


class Outcome(StrEnum):
    """ADR-002: "nothing there", "not sure" and "broken" are different answers."""

    PICKED = "picked"
    CANDIDATES = "candidates"
    NONE = "none"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Excerpt:
    """Verbatim text from a session, after secrets are masked, and where it is."""

    text: str
    role: Role
    at: datetime
    path: str
    line: int
    block: int
    start: int  # character offset inside the block


@dataclass(frozen=True, slots=True)
class Candidate:
    session_id: str
    title: str
    project: str
    last_active: datetime
    score: float
    excerpts: tuple[Excerpt, ...]
    reason: str
    superseded_by: str | None = None


@dataclass(frozen=True, slots=True)
class PickResult:
    outcome: Outcome
    candidates: tuple[Candidate, ...] = field(default=())
    error: str | None = None
    index_age: datetime | None = None
    near: tuple[Candidate, ...] = field(default=())  # when nothing was picked, because that can be wrong: the closest
    note: str | None = None  # set when the model judge failed and the rules decided

    def __post_init__(self) -> None:
        n = len(self.candidates)
        ok = {
            Outcome.PICKED: n == 1,
            Outcome.CANDIDATES: 1 <= n <= 3,
            Outcome.NONE: n == 0,
            Outcome.FAILED: n == 0,
        }[self.outcome]
        if not ok:
            raise ValueError(f"{self.outcome} cannot carry {n} candidates")
        if self.near and n:
            raise ValueError("near goes with an answer that names no session")
        if (self.error is not None) != (self.outcome is Outcome.FAILED):
            raise ValueError("error is set exactly when the outcome is failed")
