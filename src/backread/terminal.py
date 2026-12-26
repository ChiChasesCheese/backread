"""The whole chain in a terminal, with a file in place of a chat thread."""

from __future__ import annotations

import json
import os
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from .files import put
from .flow import NotAccepted
from .store import Draft, Event
from .thread import Said


def full_view(draft: Draft) -> str:
    """Everything the owner should see before saying yes."""
    lines = [draft.text, "", "What each part rests on:"]
    lines += [f"   {s.place}: {' '.join(s.quote.split())}" for s in draft.evidence]
    if draft.note:
        lines += ["", draft.note]
    return "\n".join(lines)


def unsure(event: Event) -> str:
    several = len(event.options) > 1
    which = (
        "More than one past session could be meant:"
        if several
        else ("This past session may be the one, but it is not certain:")
    )
    return "\n".join(filter(None, [event.message, which]))


def offered(event: Event) -> str:
    """The line above the sessions that can be used instead. They were not picked, and that has to be plain."""
    if event.session and event.message:
        return "The closest past sessions by their words, if you want to try again:"
    if event.session:
        return "In case that was the wrong past session, this one was also close by its words:"
    return "I think no past session answers this. The closest by their words, in case I am wrong:"


def _lines(thread: Path) -> list[str]:
    """Not `splitlines`: that also ends a line at characters that a reply may hold."""
    return [one for one in thread.read_text(encoding="utf-8", errors="replace").split("\n") if one]


def tidy(thread: Path, before: datetime) -> None:
    """Drop the replies that were saved before then. A line without a date, from before 017, gets today's."""
    old = _lines(thread)
    kept = []
    for line in old:
        try:
            one = dict(json.loads(line))
        except (ValueError, TypeError):
            one = {"cut short": line}
        if not isinstance(one.get("at"), str):
            one["at"] = datetime.now(UTC).isoformat()
        if one["at"] >= before.isoformat():
            kept.append(json.dumps(one, ensure_ascii=False))
    if kept != old:
        put(thread, "".join(f"{line}\n" for line in kept).encode())


class Terminal:
    def __init__(self, thread: Path) -> None:
        self.thread = thread
        self.on_screen = ""  # the digest of the draft that was shown last

    def heard(self, destination: dict) -> list[Said]:
        return []

    def show(self, draft: Draft) -> None:
        print(f"\n--- draft {draft.version}, goes to {self.thread} ---\n{full_view(draft)}\n---")
        self.on_screen = draft.digest

    def choose(self, event: Event) -> None:
        print(f"\n{unsure(event)}")
        self._numbered(event)

    def tell(self, event: Event, text: str) -> None:
        if text:
            print(text)
        if event.options:  # with the question, because one left by an earlier run may be shown here as well
            print(f"\n{event.for_owner}\n{offered(event)}")
            self._numbered(event)

    def _numbered(self, event: Event) -> None:
        for n, one in enumerate(event.options, start=1):
            print(f"   {n}. {one.day}  {one.title}\n      {one.reason}")

    def post(self, destination: dict, text: str, key: str) -> str:
        try:
            self.thread.touch(mode=0o600)
            out = self.thread.open("a+", encoding="utf-8", errors="replace")
        except OSError as why:  # nothing was written yet, so this is a clear no
            raise NotAccepted(f"{self.thread} cannot be written: {why.strerror}") from why
        with out:
            out.seek(0)
            whole = out.read()
            half = "\n" if whole and not whole.endswith("\n") else ""  # an earlier write was cut short; leave it be
            line = {"key": key, "at": datetime.now(UTC).isoformat(), "to": destination, "text": text}
            out.write(half + json.dumps(line, ensure_ascii=False) + "\n")
            out.flush()
            os.fsync(out.fileno())
        return key

    def find(self, destination: dict, key: str) -> str | None:
        if not self.thread.exists():
            return None
        for line in _lines(self.thread):
            with suppress(ValueError, TypeError, KeyError):  # a line that was cut short is not a reply
                if json.loads(line)["key"] == key:
                    return key
        return None
