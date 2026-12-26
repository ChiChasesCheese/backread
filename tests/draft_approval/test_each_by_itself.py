"""One that goes wrong does not hold up the ones after it, and is not taken for done. In every loop there is.
Found by turning each `continue` into a `break`: changes/018."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta

import pytest
from approval_tools import THREAD, says

from backread import draft as draft_module
from backread.check import Claim, Now, check
from backread.draft import LeftOut, write_draft
from backread.flow import Flow, Looked, NotAccepted, NotNow, Press
from backread.store import DraftState, Option, Sending, Stage

NOW = datetime.now(UTC)
FIRST, SECOND = "the first reply", "the second reply"


@pytest.fixture
def two(make) -> Flow:
    """Two drafts that the owner has approved, and nothing sent yet."""
    flow = make()
    for name, text in (("Ev1", FIRST), ("Ev2", SECOND)):
        flow.take(name, f"question {name}?", THREAD)
        flow.work()
        draft = flow.store.draft(flow.draft_id(name))
        _, draft = flow.edit(draft.id, draft.digest, "chi", text)
        assert flow.approve(draft.id, draft.digest, "chi")[0] is Press.QUEUED
    return flow


def states(flow: Flow) -> list[Sending]:
    return [flow.store.sending(flow.draft_id(name)) for name in ("Ev1", "Ev2")]


def fails_for(flow: Flow, method: str, what: str, why: Exception) -> None:
    """This method of the channel, for the one whose arguments hold `what`."""
    real = getattr(flow.channel, method)

    def one(*given):
        if what in repr(given):
            raise why
        return real(*given)

    setattr(flow.channel, method, one)


@pytest.mark.parametrize(("why", "first"), [
    (NotAccepted("is_archived"), Sending.REFUSED), (TimeoutError("no answer"), Sending.UNKNOWN),
])  # fmt: skip
def test_the_second_reply_goes_out_when_the_first_does_not(two, why, first):
    fails_for(two, "post", FIRST, why)
    two.deliver()
    assert states(two) == [first, Sending.SENT]
    assert [one["text"] for one in two.channel.sent()] == [SECOND]


def test_when_slack_is_busy_the_second_reply_is_not_even_tried(two):
    fails_for(two, "post", FIRST, NotNow("ratelimited"))
    with pytest.raises(NotNow):
        two.deliver()
    assert states(two) == [Sending.PENDING, Sending.PENDING]


def test_the_second_is_looked_for_when_the_first_cannot_be(two):
    post = two.channel.post
    two.channel.post = lambda *given: (post(*given), (_ for _ in ()).throw(TimeoutError("cut " + "x" * 300)))
    two.deliver()  # both arrived, and neither answer did
    [one, _] = two.store.outbox(Sending.UNKNOWN)
    assert one.problem == f"TimeoutError('cut {'x' * 300}"[:200]
    two.channel.post = lambda *_: pytest.fail("it is there already")
    fails_for(two, "find", two.draft_id("Ev1"), OSError("Slack is away"))
    with pytest.raises(OSError, match="away"):
        two.deliver()
    assert states(two) == [Sending.UNKNOWN, Sending.SENT]


def test_the_owner_hears_of_the_second_refusal_when_the_first_cannot_be_told(two):
    two.channel.post = lambda *_: (_ for _ in ()).throw(NotAccepted("is_archived"))
    fails_for(two, "tell", "question Ev1", OSError("Slack is away"))
    with pytest.raises(OSError, match="away"):
        two.deliver()
    assert states(two) == [Sending.UNTOLD, Sending.REFUSED]


def test_another_terminal_s_question_is_passed_over(make):
    flow = make(look=lambda question, session: Looked(aside="Nobody told me."))
    for name in ("theirs", "mine"):
        flow.take(name, f"{name}?", THREAD)
    for name in ("theirs", "mine"):
        flow.store.give_up(flow.store.event(name), flow.draft_id(name), f"nothing on {name}")
    flow.only = "mine"
    flow.tell_owner()
    assert flow.channel.told == ["nothing on mine"]


# Two questions in one store: what happens to one is not written down for the other


def test_what_was_let_go_stays_so_while_another_is_worked_on(make, report, shop):
    flow = make()
    for name in ("Ev1", "Ev2"):
        flow.take(name, f"question {name}?", THREAD)

    def look(question, session):
        event = flow.store.event("Ev1")
        if event.state is Stage.NEW:
            assert flow.store.let_go(event)  # while it is being looked into
            flow.store.ask_which("Ev1", [Option("s1", "", "", "")])  # and this comes too late as well
        return Looked(report, str(shop.root))

    flow.look = look
    flow.work()
    assert flow.store.event("Ev1").state is Stage.DONE and flow.store.draft(flow.draft_id("Ev1")) is None
    assert [draft.id for draft in flow.channel.shown] == [flow.draft_id("Ev2")]


def test_a_session_is_offered_for_the_question_it_fits(make):
    flow = make()
    for name in ("Ev1", "Ev2"):
        flow.take(name, f"question {name}?", THREAD)
    flow.store.offer(flow.store.event("Ev2"), [Option("s1", "", "", "")])
    assert [len(flow.store.event(name).options) for name in ("Ev1", "Ev2")] == [0, 1]


def test_two_that_failed_for_the_same_reason_are_both_told(make):
    flow = make()
    for name in ("Ev1", "Ev2"):
        flow.take(name, f"question {name}?", THREAD)
        flow.store.give_up(flow.store.event(name), flow.draft_id(name), "not signed in")
    fails_for(flow, "tell", "question Ev2", OSError("Slack is away"))
    with pytest.raises(OSError, match="away"):
        flow.tell_owner()
    assert [event.id for event in flow.store.unshown_events()] == ["Ev2"]


def test_what_was_asked_first_is_shown_first(make):
    flow = make()
    show, flow.channel.show = flow.channel.show, lambda draft: (_ for _ in ()).throw(OSError("Slack is away"))
    for name in ("Ev1", "Ev2", "Ev3"):
        flow.take(name, f"question {name}?", THREAD)
    with pytest.raises(OSError, match="away"):
        flow.work()
    flow.channel.show = show
    flow.tell_owner()
    assert [draft.id for draft in flow.channel.shown] == [flow.draft_id(name) for name in ("Ev1", "Ev2", "Ev3")]


def test_an_edit_that_came_while_the_draft_was_shown_is_shown_too(make):
    flow = make()
    flow.take("Ev1", "why?", THREAD)
    show = flow.channel.show

    def showing(draft):
        show(draft)
        if draft.version == 1:
            assert flow.edit(draft.id, draft.digest, "chi", "It is fixed.")[0] is None

    flow.channel.show = showing
    flow.work()
    flow.tell_owner()
    assert [draft.version for draft in flow.channel.shown] == [1, 2]


# Cards that are brought up to date


@pytest.fixture
def carded(make) -> Flow:
    """Two drafts on cards with buttons, both dropped in another way than by their buttons."""
    flow = make()
    flow.channel.show = lambda draft: {"of": draft.id}
    for name in ("Ev1", "Ev2"):
        flow.take(name, f"question {name}?", THREAD)
        flow.work()
        draft = flow.store.draft(flow.draft_id(name))
        flow.drop(draft.id, draft.digest, "chi")
    flow.written = []
    flow.channel.write_on = lambda card, text: flow.written.append((card["of"], text))
    return flow


def test_a_card_that_could_not_be_written_on_is_tried_again(carded):
    first, second = carded.draft_id("Ev1"), carded.draft_id("Ev2")
    real = carded.channel.write_on
    fails_for(carded, "write_on", first, OSError("Slack is away"))
    with pytest.raises(OSError, match="away"):
        carded.write_on_cards()
    assert carded.written == [(second, "You dropped this.")]
    carded.channel.write_on = real
    carded.write_on_cards()
    assert carded.written[1:] == [(first, "You dropped this.")]
    assert carded.store.open_cards() == []


def test_a_card_that_is_gone_is_not_tried_again(carded):
    fails_for(carded, "write_on", carded.draft_id("Ev1"), NotAccepted("message_not_found"))
    carded.write_on_cards()
    assert carded.store.open_cards() == [] and len(carded.written) == 1


def test_a_card_with_nothing_left_to_decide_is_done_with(make):
    flow = make()
    flow.channel.choose = lambda event: {"of": event.id}
    flow.channel.write_on = lambda card, text: None
    flow.take("Ev1", "which?", THREAD)
    flow.store.ask_which("Ev1", [Option("s1", "", "", "")])
    flow.tell_owner()
    [card] = flow.store.open_cards()
    flow.store._db.execute("UPDATE events SET state = ?, options = '[]' WHERE id = 'Ev1'", (Stage.DONE,))
    assert flow._became(card) == ("There is nothing left to decide here.", True)


# What the model says, sentence by sentence


def test_what_has_no_evidence_does_not_take_the_next_with_it(report):
    entries = report.entries
    good, bad = {"entry": "E1", "quote": "owner Sam"}, {"entry": "E1", "quote": "owner Pat"}
    claims = tuple(Claim(f"C{n}", f"claim {n}", "q", "") for n in range(1, 5))
    answer = {
        "findings": [{"text": "It is Sam's.", "evidence": [bad, good]}],
        "claims": [
            {"claim": "C2", "now": "holds", "text": "Still Pat.", "evidence": [bad]},
            {"claim": "C3", "now": "holds", "text": "Still Sam.", "evidence": [good]},
        ],
    }
    found = check(answer, claims, entries, lambda entry: True)
    assert [(one.claim, one.now, one.text, len(one.evidence)) for one in found.claims] == [
        (claims[0], Now.CANNOT_CHECK, "this was not looked at", 0),
        (claims[1], Now.CANNOT_CHECK, "no evidence was found this time", 0),
        (claims[2], Now.HOLDS, "Still Sam.", 1),
        (claims[3], Now.CANNOT_CHECK, "this was not looked at", 0),
    ]
    assert [(one.text, len(one.evidence)) for one in found.findings] == [("It is Sam's.", 1)]
    assert found.guesses == ("Still Pat.",)


def drafted(report, *sentences, **more):
    return write_draft(says(*sentences), report, draft_id="d", destination=THREAD, repo="r", now=NOW, **more)


def test_a_sentence_without_words_or_facts_is_passed_over(report):
    made = drafted(report, (" ", ["F1"]), ("No facts.", []), ("Not a fact.", ["F99"]), ("It is there.", ["F1"]))
    assert made.text.startswith("It is there.\n\nBased on")


def test_what_is_too_long_is_counted_together(report, monkeypatch):
    long, some, more = "x" * 400, "It is there. " * 5, "Sam owns it. " * 5
    whole = drafted(report, (some, ["F1"])).text
    monkeypatch.setattr(draft_module, "MAX_REPLY", len(whole) + 10)
    made = drafted(report, (long, ["F1"]), (some, ["F1"]), (more, ["F1"]), (more, ["F1"]))
    assert made.text == whole and made.note == "Left out of the draft: 3 sentences too long to send."
    monkeypatch.setattr(draft_module, "MAX_REPLY", 70)  # each fits by itself, and none with what it rests on
    with pytest.raises(LeftOut, match=r"no draft: what I wrote was left out, 3 sentences too long to send\."):
        drafted(report, (long, ["F1"]), (some, ["F1"]), (more, ["F1"]))


def test_a_draft_whose_repository_is_gone_is_not_sent(make, shop):
    flow = make()
    flow.take("Ev1", "Why is the locker page slow?", THREAD)
    flow.work()
    draft = flow.store.draft(flow.draft_id("Ev1"))
    shutil.move(shop.root, shop.root.with_name("moved"))
    press, now = flow.approve(draft.id, draft.digest, "chi")
    assert press is Press.STALE and now.state is DraftState.STALE
    assert str(shop.root) in now.note and "No longer there: " in now.note
    flow.deliver()
    assert flow.channel.sent() == []


# What is old is dropped, and only that


def test_only_what_is_old_is_dropped(make):
    """A receipt that goes too early takes with it the knowledge that the reply is already there."""
    flow = make()
    names = ("old", "new")
    for name in names:
        flow.take(name, f"{name}?", THREAD)
        flow.work()
        draft = flow.store.draft(flow.draft_id(name))
        flow.approve(draft.id, draft.digest, "chi")
    flow.take("dropped", "dropped?", THREAD)
    flow.work()
    draft = flow.store.draft(flow.draft_id("dropped"))
    flow.drop(draft.id, draft.digest, "chi")
    flow.deliver()
    db, long_ago = flow.store._db, (NOW - timedelta(days=30)).isoformat()
    for name in names:
        db.execute("INSERT INTO cards (event, turn, card, at, says, over) VALUES (?, 0, '{}', ?, '', 1)",
                   (name, NOW.isoformat()))  # fmt: skip
    db.execute("UPDATE events SET at = ? WHERE id = 'old'", (long_ago,))
    for table, key in (("drafts", "id"), ("outbox", "key")):
        db.execute(f"UPDATE {table} SET at = ? WHERE {key} = ?", (long_ago, flow.draft_id("old")))
    flow.store.expire(NOW - timedelta(days=7))
    left = {
        "events": db.execute("SELECT id FROM events ORDER BY id").fetchall(),
        "drafts": db.execute("SELECT DISTINCT id FROM drafts ORDER BY id").fetchall(),
        "outbox": db.execute("SELECT key FROM outbox").fetchall(),
        "cards": db.execute("SELECT event FROM cards").fetchall(),
    }
    kept = flow.draft_id("new")
    assert left == {
        "events": [("dropped",), ("new",)], "drafts": sorted([(kept,), (draft.id,)]), "outbox": [(kept,)],
        "cards": [("new",)],
    }  # fmt: skip
    db.execute("UPDATE cards SET at = ?", (long_ago,))
    flow.store.expire(NOW - timedelta(days=7))
    assert db.execute("SELECT count(*) FROM cards").fetchone() == (0,)  # its buttons are gone, and it is old
    db.execute("INSERT INTO cards (event, turn, card, at, says, over) VALUES ('new', 0, '{}', ?, '', 0)", (long_ago,))
    flow.store.expire(NOW - timedelta(days=7))
    assert len(flow.store.open_cards()) == 1  # old, but its buttons still count
