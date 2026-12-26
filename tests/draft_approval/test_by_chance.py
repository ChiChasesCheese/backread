"""Everything at once and in any order: twelve questions, one thread that looks, two that send, one that changes cards,
four that press whatever there is to press, and every part failing or dying now and then.

What must hold afterwards is little. No reply twice, none that its owner did not approve word for word, none reported
wrongly, and no question that vanishes without a word.

The seed decides what goes wrong but not which thread is quicker, so the same seed does not always fail again."""

from __future__ import annotations

import random
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import pytest

from backread import flow
from backread.draft import LeftOut
from backread.flow import Flow, Looked, NotAccepted, NotNow, Press
from backread.investigate import Report, Start
from backread.model import Candidate
from backread.store import Draft, Sending, Stage, Store

QUESTIONS = 12
SECONDS = 1.5
REPORT = Report("q", "c", Start.NOTE)


class Killed(BaseException):
    """The process is gone. Not an Exception, so that nothing in the program can catch it."""


class Luck:
    """How often what goes wrong. Off at the end, to see where it all comes to rest."""

    def __init__(self, seed: int) -> None:
        self.of, self.bad = random.Random(seed), True

    def out(self, share: float) -> bool:
        return self.bad and self.of.random() < share

    def moment(self, most: float) -> None:
        time.sleep(self.of.random() * most)


class Place:
    """Where the owner sees cards and the others see replies. It remembers both."""

    def __init__(self, luck: Luck) -> None:
        self.luck, self.lock = luck, threading.Lock()
        self.thread: list[tuple[str, str]] = []
        self.seen: dict[str, list[tuple[str, object]]] = defaultdict(list)

    def heard(self, destination):
        return []

    def _card(self, event_id: str, *what) -> dict:
        if self.luck.out(0.15):
            raise OSError("the card did not get through")
        self.seen[event_id].append(what)
        return {"for": event_id}

    def show(self, draft):
        return self._card(draft.id, "draft", draft)

    def choose(self, event):
        return self._card(Flow.draft_id(event.id), "choose", event)

    def tell(self, event, text):
        card = self._card(Flow.draft_id(event.id), "tell", text)
        self.luck.moment(0.02)  # and meanwhile the owner presses something
        return card

    def write_on(self, card, text):
        if self.luck.out(0.3):
            raise NotNow("too fast")

    def post(self, destination, text, key):
        if self.luck.out(0.2):
            raise NotNow("too fast")
        if self.luck.out(0.05):
            raise NotAccepted("no such channel")
        if self.luck.out(0.1):
            raise OSError("broken off before it arrived")
        with self.lock:
            self.thread.append((key, text))
        if self.luck.out(0.35):
            raise OSError("broken off after it arrived")
        if self.luck.out(0.03):
            raise Killed
        return "receipt"

    def find(self, destination, key):
        if self.luck.out(0.97):
            raise OSError("nobody can say")
        return "receipt" if any(key == one for one, _ in self.thread) else None


@pytest.mark.parametrize("seed", range(4))
def test_DA_6_by_chance_and_all_at_once(tmp_path, monkeypatch, seed):
    luck = Luck(seed)
    place = Place(luck)

    def step(name: str) -> None:
        if luck.out(0.02):
            raise Killed

    def session(name: str) -> Candidate:
        return Candidate(name, name, "/w", datetime.now(UTC), 0.5, (), "r")

    def look(question: str, chosen: str | None) -> Looked:
        luck.moment(0.004)
        if luck.out(0.25):
            raise RuntimeError(f"offline {luck.of.random()}")
        if luck.out(0.07):
            return Looked(aside="no repository", near=(session("s1"),))
        if chosen is None and luck.out(0.15):
            return Looked(options=(session("s1"), session("s2")))
        return Looked(REPORT, "r", near=(session("s1"), session("s2")) if luck.out(0.3) else ())

    def write_draft(ask, report, *, draft_id, destination, repo, now):
        if luck.out(0.1):
            raise LeftOut(f"left out {luck.of.random()}")
        if luck.out(0.1):
            return None
        return Draft(draft_id, 1, "q", destination, f"text {luck.of.random()}", (), repo, "c")

    monkeypatch.setattr(flow, "step", step)
    monkeypatch.setattr(flow, "gone", lambda draft: ["a.py:1"] if luck.out(0.3) else [])
    monkeypatch.setattr(flow, "LONG_ENOUGH", timedelta(seconds=0.05))
    monkeypatch.setattr(flow, "write_draft", write_draft)

    def start() -> Flow:
        return Flow(Store(tmp_path / "flow.db"), place, "me", look, None, settle=0, per_day=None, patience=0)

    now = [start()]
    approved: dict[str, list[str]] = defaultdict(list)
    for n in range(QUESTIONS):
        now[0].take(f"Ev{n}", f"q{n}", {"channel": "C", "thread": str(n)})

    def press() -> None:
        one, event = now[0], f"Ev{luck.of.randrange(QUESTIONS)}"
        key = one.draft_id(event)
        drafts = [what for kind, what in list(place.seen[key]) if kind == "draft"][-3:]
        button = luck.of.choice(["send", "send", "edit", "drop", "again", "again", "instead", "choose"])
        if button == "again":
            one.again(event, "me")
        elif button == "instead":
            one.instead(event, luck.of.choice(["s1", "s2"]), "me")
        elif button == "choose":
            one.chosen(event, luck.of.choice(["s1", "s2", ""]), "me")
        elif drafts:  # also an older one: its card may still be there
            draft = luck.of.choice(drafts)
            if button == "send" and one.approve(key, draft.digest, "me")[0] is Press.QUEUED:
                approved[key].append(draft.text)
            elif button == "edit":
                one.edit(key, draft.digest, "me", f"mine {luck.of.random()}")
                one.tell_owner()
            elif button == "drop" and luck.out(0.3):
                one.drop(key, draft.digest, "me")

    stop, wrong = threading.Event(), []

    def keep(doing) -> threading.Thread:
        def run() -> None:
            while not stop.is_set():
                try:
                    doing()
                except Killed:
                    now[0] = start()  # the next process, over the same file
                except (OSError, NotNow):
                    pass
                except Exception as why:
                    wrong.append(why)
                    return
                time.sleep(0.001)

        return threading.Thread(target=run)

    parts = [lambda: now[0].work(), *[lambda: now[0].deliver()] * 2, lambda: now[0].write_on_cards(), *[press] * 4]
    threads = [keep(part) for part in parts]
    for thread in threads:
        thread.start()
    time.sleep(SECONDS)
    stop.set()
    for thread in threads:
        thread.join()
    luck.bad = False
    time.sleep(0.1)
    last = start()
    for _ in range(3):
        last.work()
        last.deliver()
        last.write_on_cards()

    assert not wrong
    store = last.store
    events = {event.id: event for stage in Stage for event in store.events(stage)}
    for n in range(QUESTIONS):
        event, key = events[f"Ev{n}"], last.draft_id(f"Ev{n}")
        there = [text for of, text in place.thread if of == key]
        assert len(there) <= 1 and len(approved[key]) <= 1  # never twice
        assert there in ([], approved[key])  # nothing but what was approved, word for word
        became = store.sending(key)
        assert became in (None, Sending.SENT, Sending.REFUSED, Sending.LOST)  # nothing is left halfway
        assert became is not Sending.SENT or there
        assert became is not Sending.REFUSED or not there
        if became in (Sending.REFUSED, Sending.LOST):  # this is told as about the reply, not as about the question
            assert any(kind == "tell" for kind, _ in place.seen[last.draft_id(key)])
        # And the owner knows: a draft or a choice that waits was shown, and what came to nothing was said.
        said = place.seen[key]
        draft = store.draft(key)
        assert event.state is not Stage.NEW
        if event.state is Stage.CHOOSING:
            assert any(kind == "choose" for kind, _ in said)
        elif draft and draft.state == "waiting":
            assert any(kind == "draft" and what.digest == draft.digest for kind, what in said)
        elif became is None and not (draft and draft.state == "dropped"):
            assert any(kind == "tell" and event.message in what for kind, what in said)
    for card in store.open_cards():  # buttons that still show are buttons that still count
        key = card.draft or last.draft_id(card.event or "")
        assert store.sending(key) is None
        if card.draft:
            assert (store.draft(key).state, store.draft(key).version) == ("waiting", card.turn)
        else:
            assert events[card.event].round == card.turn
