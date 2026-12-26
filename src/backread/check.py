"""Decide what may be called a finding. The model proposes; this module looks at the ledger.

It can tell that a quote is really there. It cannot tell that the quote supports the
sentence. A person has to see that, so the quote always travels with the sentence.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from .ledger import Entry

_NUMBER = re.compile(r"^(?:[^\s|]+:)?\d+\| ?")
_SHORTEST = 8


class Now(StrEnum):
    HOLDS = "holds"
    CHANGED = "changed"
    CANNOT_CHECK = "cannot_check"


SAID = {Now.HOLDS: "still true", Now.CHANGED: "changed since", Now.CANNOT_CHECK: "could not be checked"}


@dataclass(frozen=True, slots=True)
class Claim:
    """One thing the old session concluded, with the words it used."""

    id: str
    text: str
    quote: str
    recheck: str


@dataclass(frozen=True, slots=True)
class Evidence:
    entry: str
    quote: str


@dataclass(frozen=True, slots=True)
class Finding:
    text: str
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True, slots=True)
class ClaimNow:
    claim: Claim
    now: Now
    text: str
    evidence: tuple[Evidence, ...] = ()


@dataclass(frozen=True, slots=True)
class Checked:
    claims: tuple[ClaimNow, ...]
    findings: tuple[Finding, ...]
    guesses: tuple[str, ...]


def _bare(text: str) -> str:
    """Without the line numbers a probe adds, so several quoted lines still match."""
    return "\n".join(_NUMBER.sub("", line.strip()).strip() for line in text.strip().split("\n"))


def proven(quote: str, entry: Entry | None) -> bool:
    if entry is None or entry.refused or len(re.sub(r"\s", "", quote)) < _SHORTEST:
        return False
    return _bare(quote) in _bare(entry.output)


def check(
    answer: dict, claims: tuple[Claim, ...], entries: dict[str, Entry], again: Callable[[Entry], bool]
) -> Checked:
    """`again` runs a look-up once more and says whether it still gives the same output."""
    same: dict[str, bool] = {}

    def good(raw: list[dict]) -> tuple[Evidence, ...]:
        kept = []
        for item in raw:
            entry = entries.get(item["entry"])
            if entry is None or not proven(item["quote"], entry):
                continue
            if entry.id not in same:
                same[entry.id] = again(entry)
            if same[entry.id]:
                kept.append(Evidence(entry.id, item["quote"].strip()))
        return tuple(kept)

    findings, guesses = [], []
    for raw in answer["findings"]:
        if evidence := good(raw["evidence"]):
            findings.append(Finding(raw["text"], evidence))
        else:
            guesses.append(raw["text"])

    said = {raw["claim"]: raw for raw in answer["claims"]}
    now = []
    for claim in claims:
        raw = said.get(claim.id)
        if raw is None:
            now.append(ClaimNow(claim, Now.CANNOT_CHECK, "this was not looked at"))
            continue
        status, evidence = Now(raw["now"]), good(raw["evidence"])
        if status is not Now.CANNOT_CHECK and not evidence:
            now.append(ClaimNow(claim, Now.CANNOT_CHECK, "no evidence was found this time"))
            guesses.append(raw["text"])
        else:
            now.append(ClaimNow(claim, status, raw["text"], evidence))
    return Checked(tuple(now), tuple(findings), tuple(guesses))
