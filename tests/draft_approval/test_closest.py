"""After "I found no past session", the owner can still use the closest one."""

from __future__ import annotations

import signal
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from approval_tools import THREAD, run_and_kill, says

from backread import flow as flow_module
from backread.flow import Looked, Press
from backread.model import Candidate
from backread.store import DraftState, Option, Sending, Stage


def close(name: str) -> Candidate:
    return Candidate(name, f"about {name}", "/work", datetime(2026, 3, 4, tzinfo=UTC), 0.5, (), "closest by its words")


@pytest.fixture
def none_found(make, report, shop):
    """A flow whose look finds no session but two close ones. `looks` holds the sessions it was asked to use."""
    looks: list[str | None] = []

    def look(question, session):
        looks.append(session)
        return Looked(report, str(shop.root), near=() if session else (close("s1"), close("s2")))

    def one(**options):
        return make(look=look, **options)

    one.looks = looks
    flow = one()
    flow.take("Ev1", "Why?", THREAD)
    flow.work()
    return one


def offered(flow) -> list[str]:
    [event] = [e for e in flow.store.events(Stage.DONE) if e.id == "Ev1"]
    return [one.session for one in event.options]


def test_CL_1_the_closest_can_be_used_instead(none_found):
    flow = none_found()
    assert offered(flow) == ["s1", "s2"]
    assert flow.instead("Ev1", "s2", "chi") is None
    flow.work()
    assert none_found.looks == [None, "s2"]
    assert offered(flow) == ["s1"]


def test_CL_1_also_when_there_is_no_draft(make, report, shop):
    def look(question, session):
        if session:
            return Looked(report, str(shop.root))
        return Looked(near=(close("s1"),), aside="I was not told which repository to look in.")

    flow = make(look=look)
    flow.take("Ev1", "Why?", THREAD)
    flow.work()
    assert flow.store.draft(flow.draft_id("Ev1")) is None
    assert flow.instead("Ev1", "s1", "chi") is None
    flow.work()
    assert flow.store.draft(flow.draft_id("Ev1")).state is DraftState.WAITING


def test_CL_2_the_draft_made_without_it_can_no_longer_be_sent(none_found):
    flow = none_found()
    first = flow.store.draft(flow.draft_id("Ev1"))
    flow.instead("Ev1", "s1", "chi")
    assert flow.approve(first.id, first.digest, "chi")[0] is Press.REPLACED
    flow.ask = says(("With the old session: the index is there.", ["F1"]))
    flow.work()
    second = flow.store.draft(first.id)
    assert (first.version, second.version, second.state) == (1, 2, DraftState.WAITING)
    assert flow.approve(first.id, first.digest, "chi")[0] is Press.CHANGED
    flow.deliver()
    assert flow.channel.sent() == []


def test_CL_3_after_a_yes_it_is_too_late(none_found):
    flow = none_found()
    draft = flow.store.draft(flow.draft_id("Ev1"))
    flow.approve(draft.id, draft.digest, "chi")
    assert flow.instead("Ev1", "s1", "chi") is Press.TOO_LATE
    flow.deliver()
    assert flow.instead("Ev1", "s1", "chi") is Press.TOO_LATE
    flow.work()
    assert len(flow.channel.sent()) == 1
    assert none_found.looks == [None]


def test_CL_4_only_the_owner_and_only_what_was_offered(none_found):
    flow = none_found()
    before = flow.store.draft(flow.draft_id("Ev1"))
    assert flow.instead("Ev1", "s1", "mallory") is Press.NOT_OWNER
    assert flow.instead("Ev1", "s9", "chi") is Press.OVER
    assert flow.instead("Ev9", "s1", "chi") is Press.OVER
    assert flow.store.draft(before.id) == before
    assert not flow.store.events(Stage.NEW)


def test_CL_4_a_second_press_while_it_is_looking_changes_nothing(none_found):
    flow = none_found()
    assert flow.instead("Ev1", "s1", "chi") is None
    assert flow.instead("Ev1", "s2", "chi") is Press.OVER
    flow.work()
    assert none_found.looks == [None, "s1"]


def test_CL_4_what_was_turned_down_in_a_choice_is_not_offered_again(make, report, shop):
    def look(question, session):
        return Looked(options=(close("s1"), close("s2"))) if session is None else Looked(report, str(shop.root))

    flow = make(look=look)
    flow.take("Ev1", "Why?", THREAD)
    flow.work()
    flow.chosen("Ev1", "", "chi")
    flow.work()
    assert offered(flow) == []


def test_CL_2_not_even_when_the_new_draft_says_the_same(none_found):
    flow = none_found()
    first = flow.store.draft(flow.draft_id("Ev1"))
    flow.instead("Ev1", "s1", "chi")
    flow.work()
    second = flow.store.draft(first.id)
    assert (second.text, second.version) == (first.text, 2)
    assert flow.approve(first.id, first.digest, "chi")[0] is Press.CHANGED
    assert flow.approve(second.id, second.digest, "chi")[0] is Press.QUEUED


POINTS = ["before looking", "before the draft is kept", "before the owner is told"]


@pytest.mark.parametrize("point", POINTS)
def test_CL_3_dying_after_the_press_goes_on_with_that_session(none_found, monkeypatch, point):
    def die(name):
        if name == point:
            raise KeyboardInterrupt

    flow = none_found()
    flow.instead("Ev1", "s1", "chi")
    with monkeypatch.context() as dying, pytest.raises(KeyboardInterrupt):
        dying.setattr(flow_module, "step", die)
        flow.work()
    later = none_found()
    later.work()
    later.work()
    assert set(none_found.looks[1:]) == {"s1"}
    [draft] = later.channel.shown
    assert (draft.version, draft.state) == (2, DraftState.WAITING)
    later.approve(draft.id, draft.digest, "chi")
    later.deliver()
    assert len(later.channel.sent()) == 1


def test_CL_3_a_killed_process_does_not_lose_the_press(none_found, tmp_path):
    killed = run_and_kill(tmp_path, "instead", "before looking", "s1")
    assert killed.returncode == -signal.SIGKILL, killed.stderr
    flow = none_found()
    flow.work()
    assert none_found.looks == [None, "s1"]
    assert flow.store.draft(flow.draft_id("Ev1")).version == 2


def test_CL_3_a_send_and_a_switch_at_the_same_moment_cannot_both_win(make, report, shop, monkeypatch):
    def look(question, session):
        return Looked(report, str(shop.root), near=() if session else (close("s1"), close("s2")))

    monkeypatch.setattr(flow_module, "gone", lambda draft: [])  # it takes long enough to lose every time
    one, other = make(look=look, per_day=99), make(look=look)  # two connections, as two processes have
    for n in range(40):
        one.take(f"Ev{n}", "Why?", THREAD)
        one.work()
        draft = one.store.draft(one.draft_id(f"Ev{n}"))
        with ThreadPoolExecutor(3) as pool:
            sent = pool.submit(one.approve, draft.id, draft.digest, "chi")
            switched = [pool.submit(other.instead, f"Ev{n}", s, "chi") for s in ("s1", "s2")]
        wins = [sent.result()[0] is Press.QUEUED, *(s.result() is None for s in switched)]
        assert wins.count(True) == 1, wins
        assert len(one.store.outbox(Sending.PENDING)) == wins[0]
        one.work()
        one.deliver()
        assert not one.store.events(Stage.NEW)


def test_CL_5_an_offer_that_no_longer_holds_is_taken_back(make, report, shop, monkeypatch):
    """The first look found nothing and died. The second one picks a session by itself."""
    looks = iter([(close("s1"),), ()])

    def die(name):
        if name == "before the draft is kept":
            raise KeyboardInterrupt

    flow = make(look=lambda question, session: Looked(report, str(shop.root), near=next(looks)))
    flow.take("Ev1", "Why?", THREAD)
    with monkeypatch.context() as dying, pytest.raises(KeyboardInterrupt):
        dying.setattr(flow_module, "step", die)
        flow.work()
    flow.work()
    assert offered(flow) == []
    assert flow.channel.told == []


@pytest.mark.parametrize("why", ["usage limit reached", "nothing to show"])
def test_CL_2_a_look_that_fails_gives_the_first_draft_back(make, report, shop, why):
    def look(question, session):
        if session is None:
            return Looked(report, str(shop.root), near=(close("s1"), close("s2")))
        if why == "nothing to show":
            return Looked(aside=why)
        raise ConnectionError(why)

    flow = make(look=look)
    flow.take("Ev1", "Why?", THREAD)
    flow.work()
    first = flow.store.draft(flow.draft_id("Ev1"))
    mine = flow.edit(first.id, first.digest, "chi", "In my own words.")[1]
    flow.instead("Ev1", "s1", "chi")
    flow.work()
    assert why in flow.channel.told[-1] and flow.channel.told[-1].endswith("The draft from before is open again.")
    back = flow.channel.shown[-1]
    assert (back.version, back.text, back.evidence) == (3, "In my own words.", first.evidence)
    assert flow.approve(mine.id, mine.digest, "chi")[0] is Press.CHANGED
    assert offered(flow) == ["s1", "s2"]  # it may work the second time
    assert flow.approve(back.id, back.digest, "chi")[0] is Press.QUEUED


def test_CL_3_work_begun_before_the_press_is_not_taken_for_the_new_look(make, report, shop):
    """Two programs work on one store. The slow one started before the owner switched."""
    slow = make(look=lambda question, session: Looked(report, str(shop.root), near=(close("s1"),)))
    slow.take("Ev1", "Why?", THREAD)
    fast = make(look=slow.look)
    [begun] = slow.store.events(Stage.NEW)
    fast.work()
    fast.instead("Ev1", "s1", "chi")
    before = fast.store.draft(fast.draft_id("Ev1"))
    slow.store.offer(begun, [])
    slow.store.add_draft(begun, before)
    slow.store.give_up(begun, before.id, "late")
    [event] = fast.store.events(Stage.NEW)
    assert (event.session, event.message, [one.session for one in event.options]) == ("s1", None, ["s1"])
    assert fast.store.draft(before.id) == before


def test_CL_3_a_terminal_leaves_the_questions_of_another_one_alone(make):
    one, other = make(only="Ev1"), make(only="Ev2")
    one.take("Ev1", "Why?", THREAD)
    other.take("Ev2", "Why not?", THREAD)
    one.work()
    assert [draft.id for draft in one.channel.shown] == [one.draft_id("Ev1")]
    assert [event.id for event in one.store.events(Stage.NEW)] == ["Ev2"]
    other.work()
    assert [draft.id for draft in other.channel.shown] == [other.draft_id("Ev2")]


def test_CL_5_options_kept_by_an_earlier_version_are_not_offers(none_found, tmp_path):
    db = sqlite3.connect(tmp_path / "flow.db")
    store = none_found().store
    store.take("Ev9", "which?", THREAD, None)
    store.ask_which("Ev9", [Option("s1", "", "", "")])
    with db:
        db.execute("UPDATE events SET shown = 0")
        db.execute("PRAGMA user_version = 0")
    db.close()
    later = none_found()
    later.only = "Ev1"
    later.work()
    assert offered(later) == [] and later.channel.told == []
    assert offered(none_found()) == []
    assert len(later.store.event("Ev9").options) == 1  # which of them is meant is still a question
