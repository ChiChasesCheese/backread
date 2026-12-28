"""From a question to one reply, with a person in between.

    take -> work -> (choose) -> show -> approve -> deliver

Every step ends in a row in the store, so the process may die between any two of them.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Protocol

from . import touches
from .check import SAID
from .draft import MAX_REPLY, Ask, LeftOut, gone, size, write_draft
from .investigate import Report
from .model import Candidate
from .orders import warning
from .redact import redact
from .standing import files
from .store import Card, Draft, DraftState, Event, Option, Out, Sending, Stage, Store, draft_id
from .thread import NotRead, Said, understand

CANNOT = "I could not check this: "
MASKED = "Something in your edit looked like a secret, so it was masked. This is what would go out."


LONG_ENOUGH = timedelta(days=1)  # to look for a reply that may or may not have arrived


class NotAccepted(Exception):
    """The other side said no, so the message is certainly not there."""


class NotNow(Exception):
    """The other side said later, so the message is certainly not there, and may be sent the next time."""


class Channel(Protocol):
    def heard(self, destination: dict) -> list[Said]:
        """The thread up to the mention, oldest first; empty if there is none. Raises NotRead."""

    # What is shown may have buttons that stay after they were used. Then these three give back what `write_on` needs.

    def show(self, draft: Draft) -> dict | None:
        """Show a draft to its owner only, whole, with where it would go."""

    def choose(self, event: Event) -> dict | None:
        """Ask the owner which of the event's options is meant."""

    def tell(self, event: Event, text: str) -> dict | None:
        """Tell the owner, and nobody else, why there is no draft, and which past sessions could be used instead.

        The text is empty when there is a draft and only the sessions are left to say."""

    def write_on(self, card: dict, text: str) -> None:
        """Say on a card what became of it, and take its buttons away. Raises NotAccepted and NotNow, as `post`."""

    def post(self, destination: dict, text: str, key: str) -> str:
        """Send. Raises NotAccepted for a clear no and NotNow for "later"; any other error means nobody knows."""

    def find(self, destination: dict, key: str) -> str | None:
        """The message that carries this key, if it is there."""


@dataclass(frozen=True, slots=True)
class Looked:
    """What came of looking into a question: a report, or a choice the owner has to make."""

    report: Report | None = None
    repo: str = ""
    options: tuple[Candidate, ...] = ()
    near: tuple[Candidate, ...] = ()  # no past session was used, but the owner may want one of these instead
    aside: str = ""  # what the owner should know; without a report, why there is none


class Press(StrEnum):
    QUEUED = "queued"
    NOT_OWNER = "only the owner can do that"
    CHANGED = "the draft has changed since; look at the new one"
    OVER = "this draft is no longer open"
    STALE = "the code has changed since this was written"
    DECIDED = "this was already decided"
    TOO_LATE = "a reply to this is already approved"
    ALREADY = "you approved it already"
    DROPPED = "you dropped this draft"
    REPLACED = "I was asked to look again, so this draft no longer counts"
    EMPTY = "it was empty"
    TOO_LONG = f"it is longer than {MAX_REPLY} characters, and Slack may make two messages of that"


_CLOSED = {
    DraftState.APPROVED: Press.ALREADY,
    DraftState.DROPPED: Press.DROPPED,
    DraftState.REPLACED: Press.REPLACED,
    DraftState.STALE: Press.STALE,
}


BECAME = {
    Sending.PENDING: "It is on its way.",
    Sending.SENDING: "It is on its way.",
    Sending.SENT: "It is in the thread, once.",
    Sending.UNTOLD: "But Slack refused it, so it did not go out.",
    Sending.REFUSED: "But Slack refused it, so it did not go out.",
    Sending.LOST: "But I could not tell whether it arrived, and stopped trying. Please look in the thread.",
    Sending.LOST_UNTOLD: "But I could not tell whether it arrived, and stopped trying. Please look in the thread.",
    Sending.UNKNOWN: "I could not tell whether it arrived. I look for it first, and it goes out once.",
}
_UNDECIDED = (Sending.PENDING, Sending.SENDING, Sending.UNKNOWN)


def _options(found: tuple[Candidate, ...]) -> list[Option]:
    return [Option(c.session_id, c.title, f"{c.last_active:%Y-%m-%d}", c.reason) for c in found]


def step(name: str) -> None:
    """Does nothing. The crash tests replace it to kill the process at this point."""


@dataclass
class Flow:
    store: Store
    channel: Channel
    owner: str
    look: Callable[[str, str | None], Looked]  # (question, chosen session; None: find it, "": start fresh)
    ask: Ask
    settle: float = 5  # seconds before searching for a message that may just have arrived
    per_day: int | None = 20  # anyone who can mention the app spends the owner's plan; None: only the owner can ask
    only: str | None = None  # work on this one event and leave the rest to whoever took them
    patience: float = 3600  # seconds that this process itself has to try before it gives up on finding a reply
    # a reply that cannot be looked for -> since when it was tried without a long pause, and when last
    _stuck: dict[str, tuple[datetime, datetime]] = field(default_factory=dict, repr=False)
    _telling: threading.Lock = field(default_factory=threading.Lock, repr=False)  # so that nothing is shown twice

    def take(self, event_id: str, question: str, destination: dict) -> bool:
        return self.store.take(event_id, redact(question), destination, self.per_day)

    draft_id = staticmethod(draft_id)

    def work(self) -> None:
        """Look into everything that is waiting, and show each as soon as it is ready.

        Looking changes nothing, so doing it again is harmless."""
        problem = self._told()
        for event in self.store.events(Stage.NEW):
            if self.only not in (None, event.id):
                continue
            try:
                self._work(event)
            except Exception as why:  # said once and closed; left open, it would fail again at every start
                helps = not isinstance(why, FileNotFoundError)  # a past session that is not there stays away
                self._give_up(event, f"{CANNOT}{str(why) or type(why).__name__}", again=helps)
            problem = self._told()
        if problem:
            raise problem

    def _told(self) -> Exception | None:
        try:
            self.tell_owner()
        except Exception as why:
            return why
        return None

    def _give_up(self, event: Event, why: str, again: bool = False) -> None:
        self.store.give_up(event, self.draft_id(event.id), why, again)

    def _understood(self, event: Event) -> Event:
        """Work out the question once, and keep it."""
        if event.asked is not None:
            return event
        asked, aside = event.question, ""
        try:
            thread = self.channel.heard(event.destination)
        except NotRead as why:
            if not asked:
                raise NotRead(f"the thread could not be read ({why})") from why
            aside = f"I could not read the thread above the mention ({why}), so this goes by the mention alone."
        else:
            if thread:
                asked = understand(self.ask, event.question, thread)
        self.store.understood(event.id, asked, aside)
        return replace(event, asked=asked, aside=aside)

    def _work(self, event: Event) -> None:
        event = self._understood(event)
        if not event.asked:
            self._give_up(event, "I read the thread, but could not tell what I should look into.")
            return
        step("before looking")
        found = self.look(event.asked, event.session)
        if found.options:
            self.store.ask_which(event.id, _options(found.options), found.aside)
            return
        if event.session is None:  # also when it is nothing: what an earlier try offered may no longer be true
            self.store.offer(event, _options(found.near))
        report = found.report
        if report is None:
            self._give_up(event, found.aside, again=True)  # the owner may know the repository now
            return
        nothing, once = "I looked, and found nothing I can show evidence for. There is no draft.", False
        try:
            draft = write_draft(
                self.ask,
                report,
                draft_id=self.draft_id(event.id),
                destination=event.destination,
                repo=found.repo,
                now=datetime.now().astimezone(),  # the day is for people to read, so it is their day
            )
        except LeftOut as why:
            draft, nothing, once = None, str(why), True  # it may find better words
        became = [f"   {SAID[one.now]}: {one.claim.text}" for one in report.claims]
        old = "\n".join(["What became of its conclusions:", *became]) if became else ""
        still_open = f"Still open: {report.stopped}" if report.stopped else ""
        left_out = draft.note if draft else ""
        which = (
            report.standing.text(files([one.place for one in draft.evidence] if draft else []))
            if report.standing
            else ""
        )
        orders = warning(report.orders)
        touched = touches.warning(draft.text, draft.repo, draft.commit, report.entries) if draft else ""
        parts = (left_out, orders, event.aside, found.aside, which, old, still_open, touched)
        note = "\n".join(filter(None, parts))
        if not draft and report.broke_off:
            parts = (CANNOT + (report.stopped or ""), orders, event.aside, found.aside, which)
            self._give_up(event, "\n".join(filter(None, parts)), again=True)
            return
        if not draft:
            self._give_up(event, f"{nothing}\n{note}".strip(), again=once)
            return
        step("before the draft is kept")
        self.store.add_draft(event, replace(draft, question=event.for_owner, note=note))

    def tell_owner(self) -> None:
        """Show what the owner has not seen yet, including what an earlier process did not get to show."""
        with self._telling:
            self._tell_owner()

    def _tell_owner(self) -> None:
        step("before the owner is told")
        problem: Exception | None = None
        for event in self.store.unshown_events():
            if self.only not in (None, event.id):
                continue
            try:
                if event.state is Stage.CHOOSING:
                    card = self.channel.choose(event)
                else:
                    card = self.channel.tell(event, event.message or "")
            except Exception as why:  # this one is tried again the next time, and does not hold up the others
                problem = why
                continue
            self.store.shown(event, card)
        for draft in self.store.unshown_drafts():
            if self.only and draft.id != self.draft_id(self.only):
                continue
            try:
                card = self.channel.show(draft)
            except Exception as why:
                problem = why
                continue
            self.store.shown(draft, card)
        if problem:
            raise problem

    def write_on_cards(self) -> None:
        """Bring every card up to date. What it should say is worked out from how things are now, not from what
        just happened, so whatever was missed is made up for the next time.

        Nothing else waits for this, and it holds no lock: only one thread may call it."""
        problem: Exception | None = None
        for card in self.store.open_cards():
            became, over = self._became(card)
            if became != card.says:
                try:
                    self.channel.write_on(card.card, became)
                except NotNow as why:
                    problem = why
                    break
                except NotAccepted:  # deleted, or too old to be changed
                    over = True
                except Exception as why:
                    problem = why
                    continue
            if over or became != card.says:
                self.store.wrote(card, became, over)
        if problem:
            raise problem

    def _became(self, card: Card) -> tuple[str, bool]:
        """What a card should say now, if its buttons no longer count, and whether that is the end of it."""
        if card.event is not None:
            event = self.store.event(card.event)
            if event is None or event.round != card.turn:
                return "You have answered this. The result comes in a new message.", True
            if self.store.sending(self.draft_id(card.event)):
                return "A reply is approved, so it is too late to change this.", True
            nothing_left = event.state is Stage.DONE and not event.options and not event.again
            return ("There is nothing left to decide here.", True) if nothing_left else ("", False)
        draft = self.store.draft(card.draft or "")
        if draft is None or draft.version != card.turn:
            return "There is a newer version of this draft, so this one no longer counts.", True
        if draft.state is DraftState.APPROVED:
            out = self.store.sending(draft.id)
            return f"You approved this. {BECAME[out] if out else ''}".strip(), out not in _UNDECIDED
        says = {
            DraftState.WAITING: "",
            DraftState.DROPPED: "You dropped this.",
            DraftState.STALE: f"Not sent: {Press.STALE}.",
            DraftState.REPLACED: "You asked to look again, so this draft no longer counts.",
        }[draft.state]
        return says, bool(says)

    def show_current(self, draft_id: str, by: str) -> None:
        """Once more, because the owner pressed a button of an old one."""
        draft = self.store.draft(draft_id)
        if by == self.owner and draft and draft.state is DraftState.WAITING:
            self.store.shown(draft, self.channel.show(draft))

    def chosen(self, event_id: str, session: str, by: str) -> Press | None:
        if by != self.owner:
            return Press.NOT_OWNER
        return None if self.store.choose(event_id, session) else Press.DECIDED

    def instead(self, event_id: str, session: str, by: str) -> Press | None:
        """Look again, with a past session that was offered. The draft made without it is closed first."""
        if by != self.owner:
            return Press.NOT_OWNER
        done = self.store.instead(event_id, self.draft_id(event_id), session)
        return None if done else Press.TOO_LATE if done is None else Press.OVER

    def again(self, event_id: str, by: str) -> Press | None:
        """Look again at what did not work out, or was written from code that has changed since."""
        if by != self.owner:
            return Press.NOT_OWNER
        done = self.store.again(event_id, self.draft_id(event_id))
        return None if done else Press.TOO_LATE if done is None else Press.OVER

    def event_of(self, draft_id: str) -> Event | None:
        """The question a draft answers."""
        return next((one for one in self.store.events(Stage.DONE) if self.draft_id(one.id) == draft_id), None)

    def open(self, draft_id: str, digest: str, by: str) -> tuple[Draft | None, Press | None]:
        """The draft, and why this press cannot count, if it cannot."""
        draft = self.store.draft(draft_id)
        if by != self.owner:
            return None, Press.NOT_OWNER
        if draft is None or draft.state is not DraftState.WAITING:
            return draft, _CLOSED.get(draft.state, Press.OVER) if draft else Press.OVER
        return draft, Press.CHANGED if draft.digest != digest else None

    def approve(self, draft_id: str, digest: str, by: str) -> tuple[Press, Draft | None]:
        """Accept a press of Send, for exactly the text and place the digest stands for."""
        draft, problem = self.open(draft_id, digest, by)
        if problem is Press.STALE and draft:
            self._stale(draft, draft.note)
        if problem or draft is None:
            return problem or Press.OVER, draft
        if lost := gone(draft):
            note = "No longer there: " + ", ".join(lost)
            if self._stale(draft, note):
                return Press.STALE, replace(draft, state=DraftState.STALE, note=note)
            return self._beaten(draft_id, digest, by)
        step("before the approval is kept")
        if self.store.close(draft, DraftState.APPROVED):
            return Press.QUEUED, draft
        return self._beaten(draft_id, digest, by)

    def _stale(self, draft: Draft, note: str) -> bool:
        """The owner hears of it from the store, with a way to look again, so it is not lost if Slack is away now."""
        event = self.event_of(draft.id)
        return self.store.stale(draft, event.id if event else "", note, f"Not sent: {Press.STALE}. {note}")

    def _beaten(self, draft_id: str, digest: str, by: str) -> tuple[Press, Draft | None]:
        """Another press was quicker. What the draft is now is what the person should hear."""
        now, problem = self.open(draft_id, digest, by)
        return problem or Press.OVER, now

    def edit(self, draft_id: str, digest: str, by: str, text: str) -> tuple[Press | None, Draft | None]:
        draft, problem = self.open(draft_id, digest, by)
        if problem or draft is None:
            return problem, draft
        if not text.strip():
            return Press.EMPTY, draft
        masked = redact(text)
        if size(masked) > MAX_REPLY:
            return Press.TOO_LONG, draft
        before = [one for one in touches.without(draft.note).split("\n") if one != MASKED]
        touched = touches.warning(masked, draft.repo, draft.commit, None)  # it may be about other files now, or gone
        notes = [MASKED if masked != text else "", *before, touched]
        new = self.store.edit(draft, masked, "\n".join(filter(None, notes)))
        return (None, new) if new else self._beaten(draft_id, digest, by)

    def drop(self, draft_id: str, digest: str, by: str) -> Press | None:
        draft, problem = self.open(draft_id, digest, by)
        event = self.event_of(draft_id)
        if problem or draft is None or self.store.close(draft, DraftState.DROPPED, event_id=event.id if event else ""):
            return problem
        return self._beaten(draft_id, digest, by)[0]

    def _about(self, out: Out) -> Event:
        draft = self.store.draft(out.key)
        return Event(out.key, draft.question if draft else "", out.destination, Stage.DONE)

    def _hopeless(self, out: Out) -> bool:
        """It has been a day, and this process has tried for a while. A computer that just woke up has not."""
        now = datetime.now(UTC)
        since, last = self._stuck.get(out.key, (now, now))
        if now - last > timedelta(minutes=10):  # nobody tried meanwhile: it slept
            since = now
        self._stuck[out.key] = since, now
        return now - out.at > LONG_ENOUGH and (now - since).total_seconds() >= self.patience

    def deliver(self) -> None:
        """Send what is approved, once. Anything half sent is looked for first.

        A reply that cannot be settled now is left as it is, and does not hold up the others."""
        problem: Exception | None = None
        with self.store.only_sender():
            for out in self.store.outbox(Sending.SENDING, Sending.UNKNOWN):
                time.sleep(self.settle)
                try:
                    receipt = self.channel.find(out.destination, out.key)
                except Exception as why:
                    problem = why
                    if self._hopeless(out):
                        self.store.mark(out.key, out.state, Sending.LOST_UNTOLD, problem=str(why) or type(why).__name__)
                    continue
                state = Sending.SENT if receipt else Sending.PENDING
                self.store.mark(out.key, out.state, state, receipt=receipt)
            for out in self.store.outbox(Sending.PENDING):
                step("before sending is marked")
                self.store.mark(out.key, Sending.PENDING, Sending.SENDING)
                step("before the message goes out")
                try:
                    receipt = self.channel.post(out.destination, out.text, out.key)
                except NotNow as why:
                    self.store.mark(out.key, Sending.SENDING, Sending.PENDING)
                    problem = why
                    break  # the others would hear the same
                except NotAccepted as why:
                    self.store.mark(out.key, Sending.SENDING, Sending.UNTOLD, problem=str(why))
                    continue
                except Exception as why:  # a timeout or a cut line: it may be there, it may not
                    self.store.mark(out.key, Sending.SENDING, Sending.UNKNOWN, problem=repr(why)[:200])
                    continue
                step("before sent is marked")
                self.store.mark(out.key, Sending.SENDING, Sending.SENT, receipt=receipt)
            for out in self.store.outbox(
                Sending.UNTOLD, Sending.LOST_UNTOLD
            ):  # closed, so what the owner hears stays true
                lost = out.state is Sending.LOST_UNTOLD
                said = (
                    f"I could not tell whether this reply arrived, and stopped trying after a day: {out.problem}. "
                    "Please look in the thread. I will not send it again."
                    if lost
                    else f"The reply did not go out. It was refused: {out.problem}"
                )
                try:
                    self.channel.tell(self._about(out), said)
                except Exception as why:
                    problem = why
                    continue
                self.store.mark(out.key, out.state, Sending.LOST if lost else Sending.REFUSED, problem=out.problem)
        if problem:
            raise problem
