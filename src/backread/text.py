"""Turn text into search terms. Handles English, identifiers and Chinese."""

from __future__ import annotations

import re

_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/#-]*[A-Za-z0-9]|[A-Za-z0-9]")
_CJK = re.compile(r"[\u3400-\u9fff]+")
_PARTS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_STOP = frozenset(  # words that say nothing about the matter
    """
    a about after again all also am an and any anybody anyone anything are as at be because been before being but
    by can cant could couldnt did didnt do does doesnt doing done dont down else ever every for from get got had
    has have having he her here him his how i if im in into is isnt it its ive just know last like look looked
    make many me might more most much my no nobody not nothing now of off on once one only or other our out over
    own please same see seen she should so some somebody someone something still such than that thats the their
    them then there these they thing this those through to today too under until up us very was wasnt we were what
    whats when where which while who why will with wont would yesterday yet you your
    """.split()  # noqa: SIM905
)


def is_identifier(token: str) -> bool:
    """A ticket, error code, function, file or setting name: rarely used by accident."""
    if re.fullmatch(r"\d{1,2}[:.]\d{2}|\d{4}-\d{2}-\d{2}|[\d.:,/-]+", token):
        return False
    if re.fullmatch(r"\d+[a-z]{1,2}", token.lower()):  # 30s, 5xx, 2nd
        return False
    has_digit, has_alpha = any(c.isdigit() for c in token), any(c.isalpha() for c in token)
    return (
        "_" in token
        or (has_digit and has_alpha and len(token) >= 4)
        or bool(re.search(r"[a-z][A-Z]", token))
        or bool(re.fullmatch(r"[A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+)+", token))
        or bool(re.search(r"\w\.\w{1,5}$", token) and "/" in token)
    )


def width(text: str) -> int:
    """Its length, but a Chinese character says as much as two letters, or more."""
    return len(text) + sum(len(run) for run in _CJK.findall(text))


def is_telling(quote: str) -> bool:
    """Long enough to have been copied from one place."""
    return width(quote.strip()) >= 12


def tickets(text: str) -> set[str]:
    """Ticket numbers such as BK-655."""
    return set(re.findall(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,6}\b", text))


def identifiers(text: str) -> set[str]:
    return {t for t in _WORD.findall(text) if is_identifier(t)}


def terms(text: str) -> list[str]:
    """Search terms in order, identifiers both whole and split into their parts."""
    out: list[str] = []
    for token in _WORD.findall(text):
        parts = [p.lower() for p in _PARTS.findall(token)]
        if len(parts) > 1:
            out.append(re.sub(r"[^a-z0-9]", "x", token.lower()))  # one FTS5 word: BK-655 -> bkx655
        out.extend(p for p in parts if p not in _STOP and (len(p) > 1 or p.isdigit()))
    for run in _CJK.findall(text):
        out.extend(run[i : i + 2] for i in range(max(1, len(run) - 1)))
    return out
