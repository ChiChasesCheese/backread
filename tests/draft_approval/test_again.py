"""What did not work out can be tried again, and nothing hangs for ever: changes/015, specs/again."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("slack_sdk")

from approval_tools import GOOD, THREAD, says
from slack_tools import mention, press

from backread import flow as flow_module
from backread.claude import ClaudeCode, ModelFailed, Unavailable
from backread.cli import show
from backread.flow import Looked, Press
from backread.look import Look
from backread.model import Candidate
from backread.store import DraftState, Sending
from backread.thread import Said

NOW = datetime.now(UTC)
SAID = "It fails because retries = 1."


def blocks(message: dict) -> list[dict]:
    found = message.get("blocks") or []
    return json.loads(found) if isinstance(found, str) else found


def button(message: dict, action="again") -> str | None:
    """The value of that button, if the card has one."""
    found = [e for b in blocks(message) if b["type"] == "actions" for e in b["elements"] if e["action_id"] == action]
    return found[0]["value"] if found else None


def answers(server) -> list[str]:
    return [given["text"] for method, given in server.calls if method == "chat.postEphemeral"]


@pytest.fixture
def fails(monkeypatch):
    """The nth call to Claude does not work, once."""

    def at(nth: int, problem: Exception) -> list[int]:
        real, count = ClaudeCode.run, [0]

        def run(self, *args):
            count[0] += 1
            if count[0] == nth:
                raise problem
            return real(self, *args)

        monkeypatch.setattr(ClaudeCode, "run", run)
        return count

    return at


@pytest.fixture
def chain(make, play, shop, desk, tmp_path):
    """The real thing from a thread to a draft, with a played Claude: five calls."""
    shop.commit("start", app_py="retries = 5\n")
    desk.session("old", NOW - timedelta(days=2), ("user", "kiosk QX-77 fails"), ("assistant", SAID), cwd=str(shop.root))
    proof = [{"entry": "E1", "quote": "retries = 5"}]
    play.will(
        ("read_file", {"path": "app.py"}),
        question="Why does kiosk QX-77 fail?",
        verdicts=[{"candidate": "A", "answers": "yes", "quote": SAID, "reason": "same"}],
        claims=[{"text": "retries is 1", "quote": SAID, "recheck": "app.py", "claim": "C1", "now": "changed",
                 "evidence": proof}],
        sentences=[{"text": "It retries five times now.", "facts": ["F1"]}],
    )  # fmt: skip
    (tmp_path / "home").mkdir()
    look = Look(tmp_path / "home", desk.root, play.claude, play.claude, show)
    flow = make(play.claude, look=look)
    flow.channel.heard = lambda _: [Said("person 1", "kiosk QX-77 fails")]
    flow.take("Ev1", "any idea?", {"channel": "C1", "thread": "1", "mention": "2"})
    return flow


@pytest.mark.parametrize("nth", [1, 2, 3, 4, 5])
def test_AG_1_whichever_call_fails_one_press_is_enough(chain, fails, nth):
    count = fails(nth, Unavailable("Claude Code says: not signed in"))
    chain.work()
    [said] = chain.channel.told
    assert "not signed in" in said and not chain.channel.shown
    assert chain.again("Ev1", "chi") is None
    chain.work()
    [draft] = chain.channel.shown
    assert draft.text.startswith("It retries five times now.")
    assert count[0] == nth + (5 if nth == 1 else 4)  # the thread is not read again
    chain.work()
    assert len(chain.channel.shown) == len(chain.channel.told) == 1


@pytest.mark.parametrize("nth", [1, 3, 4, 5])
def test_AG_1_also_when_it_only_answered_badly_once(chain, fails, nth):
    fails(nth, ModelFailed("no answer within 120 seconds"))
    chain.work()
    assert chain.again("Ev1", "chi") is None
    chain.work()
    assert len(chain.channel.shown) == 1


def test_AG_1_a_chosen_session_stays_chosen(make, report, shop):
    looks, broken = [], [True]

    def look(question, session):
        looks.append(session)
        if broken.pop() if broken else False:
            raise Unavailable("over the limit")
        return Looked(report, str(shop.root))

    flow = make(look=look)
    flow.take("Ev1", "why?", {"channel": "C1", "thread": "1"})
    flow.store._db.execute("UPDATE events SET session = 's7'")
    flow.work()
    assert flow.again("Ev1", "chi") is None
    flow.work()
    assert looks == ["s7", "s7"] and len(flow.channel.shown) == 1


@pytest.mark.parametrize(
    "why, look, ask, closed, offered",
    [
        ("no repository", lambda *_: Looked(aside="I was not told which repository."), GOOD, "", True),
        ("the code has nothing", None, says(), "", False),
        ("only bad sentences", None, says(("See https://evil.example/x.", ["F1"])), "", True),
        ("the thread is closed", None, GOOD, "not_in_channel", True),
    ],
)
def test_AG_1_the_button_is_there_when_it_can_help(bot, server, why, look, ask, closed, offered):
    one = bot(ask)
    one.flow.look = look or one.flow.look
    server.closed = closed
    one.handle("events_api", mention("<@B1>", ts="17.9", thread_ts="17.1") if closed else mention())
    one.flow.work()
    assert (button(server.to_owner()[-1]) is not None) == offered


def test_AG_1_not_when_the_question_is_not_clear(bot, server):
    one = bot(lambda system, prompt, schema: {"question": ""})
    one.handle("events_api", mention("<@B1> hm", ts="17.9", thread_ts="17.1"))
    one.flow.work()
    assert "could not tell what" in str(server.to_owner()[-1]) and button(server.to_owner()[-1]) is None


@pytest.fixture
def stale(bot, server, shop):
    """A draft whose code changed before Send was pressed."""
    one = bot()
    one.handle("events_api", mention())
    one.flow.work()
    shop.commit("gone", db__schema_ini="table lockers\nowner Sam\n")
    card = server.to_owner()[-1]
    one.handle("interactive", press("send", button(card, "send")))
    return one


def test_AG_2_a_draft_from_old_code_is_looked_at_again(stale, server, report, shop):
    told = server.to_owner()[-1]
    said = "".join(b["text"]["text"] for b in blocks(told) if b["type"] == "section")
    assert "Not sent: the code has changed since this was written." in said and "db/schema.ini:2" in said
    looks = []
    stale.flow.look = lambda q, s: looks.append(q) or Looked(report, str(shop.root))
    stale.handle("interactive", press("again", button(told)))
    assert answers(server)[-1] == "Looking again." and stale.wake.is_set()
    stale.flow.work()
    assert looks == ["why is the locker page slow?"]
    draft = stale.flow.store.draft(stale.flow.draft_id("Ev1"))
    assert (draft.version, draft.state) == (2, DraftState.WAITING)
    assert "Draft reply, version 2" in str(blocks(server.to_owner()[-1])[0])


@pytest.mark.parametrize("gives", [None, "s1"])
def test_AG_2_it_looks_the_way_the_draft_was_written(make, report, shop, gives):
    """First without a past session, then with one. Only one of the two gives a draft. Then the code changes."""
    from dataclasses import replace

    looks, nothing = [], replace(report, claims=(), findings=())

    def look(question, session):
        looks.append(session)
        return Looked(report if session == gives else nothing, str(shop.root))

    flow = make(look=look)
    flow.take("Ev1", "why?", {"channel": "C1", "thread": "1"})
    flow.work()
    flow.store._db.execute("""UPDATE events SET options = '[{"session":"s1","title":"","day":"","reason":""}]'""")
    assert flow.instead("Ev1", "s1", "chi") is None
    flow.work()
    draft = flow.channel.shown[-1]
    [_, draft] = [flow.edit(draft.id, draft.digest, "chi", "My words."), flow.store.draft(draft.id)]
    shop.commit("gone", db__schema_ini="table lockers\nowner Sam\n")
    assert flow.approve(draft.id, draft.digest, "chi")[0] is Press.STALE
    assert flow.again("Ev1", "chi") is None
    flow.work()
    assert looks == [None, "s1", gives]
    assert flow.store.draft(draft.id).state is DraftState.WAITING


def test_AG_2_it_is_said_later_when_slack_is_away(bot, server, shop):
    one = bot()
    one.handle("events_api", mention())
    one.flow.work()
    shop.commit("gone", db__schema_ini="table lockers\nowner Sam\n")
    value = button(server.to_owner()[-1], "send")
    server.refused["chat.postMessage"] = "service_unavailable"
    with pytest.raises(Exception, match="service_unavailable"):
        one.handle("interactive", press("send", value))
    server.refused.clear()
    bot().flow.work()  # also after a restart
    assert "Not sent: the code has changed" in str(blocks(server.to_owner()[-1])) and button(server.to_owner()[-1])


def test_AG_2_after_a_look_that_found_nothing_there_is_no_button(stale, server, report, shop):
    from dataclasses import replace

    stale.flow.look = lambda q, s: Looked(replace(report, claims=(), findings=()), str(shop.root))
    stale.handle("interactive", press("again", button(server.to_owner()[-1])))
    stale.handle("interactive", press("send", button(server.to_owner()[-2], "send")))
    assert "Not sent: the code has changed since this was written." in answers(server)[-1]  # it is looking already
    stale.flow.work()
    assert "found nothing" in str(server.to_owner()[-1]) and button(server.to_owner()[-1]) is None
    assert sum("Not sent: the code has changed" in str(one) for one in server.to_owner()) == 1
    assert stale.flow.again("Ev1", "U1") is Press.OVER


def test_AG_2_send_on_the_old_card_does_not_count_against_the_new_draft(stale, server, report, shop):
    old, again = button(server.to_owner()[-2], "send"), button(server.to_owner()[-1])
    stale.flow.look = lambda q, s: Looked(report, str(shop.root))
    stale.handle("interactive", press("again", again))
    stale.handle("interactive", press("send", old))  # while it is looking
    stale.flow.work()
    stale.handle("interactive", press("again", again))
    assert answers(server)[-1].startswith("Nothing changed")
    assert stale.flow.store.draft(stale.flow.draft_id("Ev1")).state is DraftState.WAITING


def test_AG_2_send_on_the_old_card_does_not_undo_a_choice(stale, server, report, shop):
    looks, flow = [], stale.flow
    flow.store._db.execute("""UPDATE events SET options = '[{"session":"s1","title":"","day":"","reason":""}]'""")
    flow.look = lambda q, s: looks.append(s) or Looked(report, str(shop.root))
    assert flow.instead("Ev1", "s1", "U1") is None
    stale.handle("interactive", press("send", button(server.to_owner()[-2], "send")))
    assert flow.store.stale(flow.store.draft(flow.draft_id("Ev1")), "Ev1", "", "")  # both presses at the same moment
    flow.work()
    assert looks == ["s1"]


def test_AG_2_a_draft_that_waited_for_a_year(bot, server, shop):
    one = bot()
    one.handle("events_api", mention())
    one.flow.work()
    one.flow.store.expire(NOW + timedelta(days=400))
    shop.commit("gone", db__schema_ini="table lockers\nowner Sam\n")
    one.handle("interactive", press("send", button(server.to_owner()[-1], "send")))
    value = button(server.to_owner()[-1])
    one.handle("interactive", press("again", value))
    one.flow.store.expire(NOW + timedelta(days=400))  # every look does this first
    assert [e.id for e in one.flow.store.events("new")] == ["Ev1"]


def test_AG_2_pressing_send_again_offers_it_again(stale, server):
    before = len(server.to_owner())
    stale.handle("interactive", press("send", button(server.to_owner()[-2], "send")))
    assert len(server.to_owner()) == before + 1 and button(server.to_owner()[-1])
    assert not stale.flow.store.outbox(*Sending)


def test_AG_3_only_the_owner_and_only_once(stale, server):
    value = button(server.to_owner()[-1])
    stale.handle("interactive", press("again", value, user="U7"))
    assert answers(server)[-1] == "Nothing changed: only the owner can do that."
    stale.handle("interactive", press("again", value))
    stale.handle("interactive", press("again", value))
    assert answers(server)[-1] == "Nothing changed: I am looking already, or there is nothing to look at again."
    assert stale.flow.again("Ev9", "U1") is Press.OVER


def test_AG_3_a_draft_that_waits_is_not_looked_at_again(make, report, shop):
    flow, broken = make(), [True]
    flow.look = lambda q, s: (
        (_ for _ in ()).throw(Unavailable("offline")) if broken and broken.pop() else Looked(report, str(shop.root))
    )
    flow.take("Ev1", "why?", {"channel": "C1", "thread": "1"})
    flow.work()
    assert flow.again("Ev1", "chi") is None
    flow.work()
    assert flow.again("Ev1", "chi") is Press.OVER  # the reason is gone with the second try
    assert flow.store.draft(flow.draft_id("Ev1")).state is DraftState.WAITING


def test_AG_3_after_an_approval_it_is_too_late(make, report, shop):
    """The first try gave a draft, a second one failed, the first draft came back and was approved."""
    flow = make(look=lambda q, s: Looked(report, str(shop.root)))
    flow.take("Ev1", "why?", {"channel": "C1", "thread": "1"})
    flow.work()
    flow.store._db.execute("""UPDATE events SET options = '[{"session":"s2","title":"","day":"","reason":""}]'""")
    flow.look = lambda q, s: (_ for _ in ()).throw(Unavailable("over the limit"))
    assert flow.instead("Ev1", "s2", "chi") is None
    flow.work()
    draft = flow.channel.shown[-1]
    assert draft.version == 2 and "open again" in flow.channel.told[-1]
    assert flow.again("Ev1", "chi") is None  # this closes the one that came back, until it is known what comes
    assert flow.approve(draft.id, draft.digest, "chi")[0] is Press.REPLACED
    flow.work()
    draft = flow.channel.shown[-1]
    assert draft.version == 3
    assert flow.approve(draft.id, draft.digest, "chi")[0] is Press.QUEUED
    assert flow.again("Ev1", "chi") is Press.TOO_LATE
    flow.deliver()
    assert flow.again("Ev1", "chi") is Press.TOO_LATE


def test_AG_4_each_is_shown_when_it_is_ready(make, report, shop):
    order = []

    def look(question, session):
        order.append(f"looked at {question}")
        return Looked(report, str(shop.root))

    flow = make(look=look)
    show = flow.channel.show
    flow.channel.show = lambda draft: order.append(f"showed {draft.question}") or show(draft)
    for n in "12":
        flow.take(f"Ev{n}", f"q{n}", {"channel": "C1", "thread": n})
    flow.work()
    assert order == ["looked at q1", "showed q1", "looked at q2", "showed q2"]


def test_AG_4_what_is_approved_does_not_wait_for_a_long_look(bot, server, report, shop):
    one, long, out = bot(), threading.Event(), threading.Event()
    one.handle("events_api", mention())
    one.flow.work()

    def look(question, session):
        one.handle("interactive", press("send", button(server.to_owner()[-1], "send")))
        assert long.wait(20)  # until the reply is out
        return Looked(report, str(shop.root))

    one.flow.look = look
    real = one.flow.channel.post
    one.flow.channel.post = lambda *a: [real(*a), long.set()][0]
    one.handle("events_api", mention("<@B1> another?", "Ev2"))
    stop = threading.Event()
    one.wake.wait = lambda _: stop.set()
    one.work_forever(stop)
    assert long.is_set() and len(server.messages) == 1 and not out.is_set()


def test_AG_4_what_was_left_is_shown_before_a_long_look(make, report, shop):
    order, flow = [], make(says())
    flow.take("Ev1", "q1", {"channel": "C1", "thread": "1"})
    flow.channel.tell = lambda *a: (_ for _ in ()).throw(OSError("away"))
    with pytest.raises(OSError):
        flow.work()
    flow.channel.tell = lambda event, text: order.append(f"told {event.question}")
    flow.look = lambda q, s: order.append(f"looked at {q}") or Looked(report, str(shop.root))
    flow.take("Ev2", "q2", {"channel": "C1", "thread": "2"})
    flow.work()
    assert order == ["told q1", "looked at q2", "told q2"]


def test_AG_4_nothing_is_shown_twice(make):
    flow, slow, count = make(), threading.Event(), []
    flow.take("Ev1", "q1", {"channel": "C1", "thread": "1"})

    def show(draft):
        count.append(draft.id)
        slow.wait(0.5)

    flow.channel.show = show
    flow.work_thread = threading.Thread(target=flow.work)
    flow.work_thread.start()
    while not count:
        slow.wait(0.01)
    flow.tell_owner()  # as after an edit, which comes on a thread of its own
    flow.work_thread.join()
    assert len(count) == 1


@pytest.fixture
def approved(bot, server):
    """A listener with one draft, and a way to approve it."""
    one = bot()
    one.handle("events_api", mention())
    one.flow.work()
    one.press_send = lambda: one.handle("interactive", press("send", button(server.to_owner()[-1], "send")))
    return one


def test_AG_4_nothing_to_do_is_nothing_done(approved):
    """It waits for the next press. Going round and round would keep the machine warm all day."""
    stop, first, rounds = threading.Event(), threading.Event(), []
    given = (lambda: (rounds.append(1), first.set()), approved.changed, stop)
    again = threading.Thread(target=approved._again_and_again, args=given, daemon=True)
    again.start()
    try:
        assert first.wait(10)
        stop.wait(0.3)
        assert len(rounds) == 1
    finally:
        stop.set()
        approved.changed.set()
        again.join(10)
    assert len(rounds) == 2 and not again.is_alive()


def test_AG_4_a_press_wakes_the_sender(approved, server):
    stop, first = threading.Event(), threading.Event()
    real = approved.flow.deliver
    approved.flow.deliver = lambda: (real(), first.set())
    sender = threading.Thread(target=approved._again_and_again, args=(approved._send, approved.approved, stop))
    sender.start()
    assert first.wait(10)
    stop.wait(0.2)  # it sleeps now
    approved.press_send()
    for _ in range(100):
        if server.messages:
            break
        stop.wait(0.05)
    assert len(server.messages) == 1
    stop.set()
    approved.approved.set()
    sender.join(10)
    assert not sender.is_alive()


def test_AG_4_stopping_sends_what_was_just_approved(approved, server):
    stop, real, rounds = threading.Event(), approved.flow.deliver, []

    def deliver():
        real()
        rounds.append(1)
        if len(rounds) == 1:  # the press comes when this round has looked already
            approved.press_send()
            stop.set()

    approved.flow.deliver = deliver
    approved._again_and_again(approved._send, approved.approved, stop)
    assert len(server.messages) == 1 and len(rounds) == 2


def test_AG_4_it_waits_for_the_sender_when_it_stops(approved, server):
    stop, real = threading.Event(), approved.flow.deliver
    approved.flow.deliver = lambda: (stop.wait(0.3), real())
    approved.press_send()
    approved.wake.wait = lambda _: stop.set()
    begun = datetime.now()
    approved.work_forever(stop)
    assert len(server.messages) == 1 and datetime.now() - begun < timedelta(seconds=15)


def test_AG_4_one_later_is_enough_for_a_round(bot, server):
    one = bot()
    for n in "12":
        one.handle("events_api", mention(event_id=f"Ev{n}"))
        one.flow.work()
        one.handle("interactive", press("send", button(server.to_owner()[-1], "send")))
    answer, asked = server.answer, []

    def busy(method, given):
        if method == "chat.postMessage" and given["channel"] == "C1":
            asked.append(1)
            return 200, {"ok": False, "error": "rate_limited"}  # Slack's pages have this one too
        return answer(method, given)

    server.answer = busy
    with pytest.raises(Exception, match="rate_limited"):
        one.flow.deliver()
    assert len(asked) == 1 and len(one.flow.store.outbox(Sending.PENDING)) == 2


def test_AG_4_too_often_is_later_and_not_no(bot, server):
    one = bot()
    one.handle("events_api", mention())
    one.flow.work()
    one.handle("interactive", press("send", button(server.to_owner()[-1], "send")))
    answer, busy = server.answer, [True] * 3
    server.answer = lambda method, given: (
        (429, {"ok": False, "error": "ratelimited"})
        if method == "chat.postMessage" and given["channel"] == "C1" and busy and busy.pop()
        else answer(method, given)
    )
    with pytest.raises(Exception, match="ratelimited"):
        one.flow.deliver()
    assert not server.messages and one.flow.store.outbox(Sending.PENDING)
    one.flow.deliver()
    one.flow.deliver()
    assert len(server.messages) == 1 and "did not go out" not in str(server.calls)


@pytest.fixture
def lost(bot, server):
    """A reply that Slack took without an answer, in a thread that cannot be read since."""
    one = bot()
    one.handle("events_api", mention())
    one.flow.work()
    one.handle("interactive", press("send", button(server.to_owner()[-1], "send")))
    server.mode, server.closed = "cut", "not_in_channel"
    one.flow.deliver()
    server.mode = "ok"
    return one


def tries(flow) -> None:
    try:
        flow.deliver()
    except Exception as why:
        assert "not_in_channel" in str(why)


def test_AG_5_after_a_day_the_owner_is_told_once(lost, server):
    flow, before = lost.flow, len(server.to_owner())
    tries(flow)
    assert len(server.to_owner()) == before
    flow.store._db.execute("UPDATE outbox SET at = ?", ((NOW - timedelta(days=1, minutes=1)).isoformat(),))
    tries(flow)
    assert len(server.to_owner()) == before  # the computer may have slept all that time, so it has to try a while
    flow.patience = 0
    tries(flow)
    tries(flow)
    [told] = server.to_owner()[before:]
    said = "".join(b["text"]["text"] for b in blocks(told) if b["type"] == "section")
    assert "I could not tell whether this reply arrived" in said and "not_in_channel" in said
    server.closed = ""
    tries(flow)
    assert len(server.messages) == 1  # it had arrived, and nothing was sent again
    lost.handle("interactive", press("send", button(server.to_owner()[before - 1], "send")))
    assert "stopped trying" in answers(server)[-1]
    flow.store.expire(NOW + timedelta(days=400))
    assert not flow.store.outbox(*Sending)


def test_AG_5_an_hour_before_a_weekend_asleep_does_not_count(lost, server, monkeypatch):
    clock = [NOW]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    monkeypatch.setattr("backread.flow.datetime", Clock)
    for _ in range(62):
        clock[0] += timedelta(minutes=1)
        tries(lost.flow)
    clock[0] += timedelta(days=2.5)
    tries(lost.flow)
    assert lost.flow.store.outbox(Sending.UNKNOWN)
    for _ in range(61):
        clock[0] += timedelta(minutes=1)
        tries(lost.flow)
    assert lost.flow.store.outbox(Sending.LOST)


def test_AG_5_not_before_a_day(lost, server):
    lost.flow.patience, before = 0, len(server.to_owner())
    tries(lost.flow)
    tries(lost.flow)
    assert len(server.to_owner()) == before
    server.closed = ""
    lost.flow.deliver()
    assert lost.flow.store.outbox(Sending.SENT) and len(server.messages) == 1


def test_AG_1_in_the_terminal_too(terminal, fails, capsys):
    fails(1, Unavailable("Claude Code says: not signed in"))
    assert terminal("l", "s") == 0
    said = capsys.readouterr().out
    assert "not signed in" in said and "[l]ook again" in said and "Saved in" in said
    fails(1, Unavailable("Claude Code says: not signed in"))
    assert terminal("") == 1


def test_AG_1_a_whole_word_will_do(terminal, fails, monkeypatch):
    fails(1, Unavailable("Claude Code says: not signed in"))
    assert terminal("Look", "edit", "My words.", "SAVE") == 0
    assert json.loads(terminal.file.read_text())["text"] == "My words."
    assert terminal("drop") == 0


def test_AG_2_in_the_terminal_too(terminal, shop, capsys):
    def then(retries: int, answer: str):
        return lambda: shop.commit("meanwhile", app_py=f"retries = {retries}\n") and answer

    assert terminal(then(7, "s"), then(5, "l"), "s") == 0
    said = capsys.readouterr().out
    assert "Not sent: the code has changed" in said and "[l]ook again" in said and "Saved in" in said
    assert len(terminal.file.read_text().splitlines()) == 1
    assert terminal(then(7, "s"), "") == 1


def test_AG_1_the_choice_may_come_after_it(terminal, fails, desk, shop, play, capsys):
    proof = [{"entry": "E1", "quote": "retries = 5"}]
    for name in ("one", "two"):
        desk.session(name, NOW - timedelta(days=2), ("user", "retry QX-77"), ("assistant", SAID), cwd=str(shop.root))
    play.will(
        ("read_file", {"path": "app.py"}), findings=[{"text": "It tries five times", "evidence": proof}],
        verdicts=[{"candidate": c, "answers": "partly", "quote": "", "reason": "maybe"} for c in "AB"],
        sentences=[{"text": "It retries five times.", "facts": ["F1"]}],
    )  # fmt: skip
    fails(1, Unavailable("Claude Code says: not signed in"))
    assert terminal("l", "1", "s", question="retry QX-77") == 0
    assert "Saved in" in capsys.readouterr().out


def test_AG_1_a_session_that_is_not_there_stays_away(terminal, capsys):
    assert terminal(session="nosuch") == 1
    said = capsys.readouterr().out
    assert "there is no session nosuch" in said and "[l]ook again" not in said


def test_AG_1_enough_for_now(terminal, fails):
    def ctrl_d():
        raise EOFError

    fails(1, Unavailable("Claude Code says: not signed in"))
    assert terminal(ctrl_d) == 1
    assert terminal(ctrl_d) == 1


def test_AG_5_in_the_terminal_it_is_said_once(terminal, capsys, monkeypatch):
    from backread import terminal as module
    from backread.store import Store

    def dies(*_):
        raise TimeoutError("the disk did not answer")

    with monkeypatch.context() as slow:
        slow.setattr(module.Terminal, "post", dies)
        assert terminal("s") == 1
        slow.setattr(module.Terminal, "find", dies)
        store = Store(terminal.file.with_name("flow.db"))
        store._db.execute("UPDATE outbox SET at = ?", ((NOW - timedelta(days=2)).isoformat(),))
        capsys.readouterr()
        assert terminal("d") == 0
        assert "I could not tell whether this reply arrived" in capsys.readouterr().out
        assert terminal("d") == 0
        assert "whether" not in "".join(capsys.readouterr())


def test_AG_1_a_store_from_before_this_opens(tmp_path, make):
    import sqlite3

    flow = make()
    flow.take("Ev1", "why?", {"channel": "C1", "thread": "1"})
    db = sqlite3.connect(tmp_path / "flow.db")
    db.execute("ALTER TABLE events DROP COLUMN again")
    db.execute("ALTER TABLE drafts DROP COLUMN session")
    db.commit()
    db.close()
    flow = make()
    flow.work()
    assert len(flow.channel.shown) == 1


@pytest.mark.parametrize("reads, types, somebody", [(True, True, True), (False, True, False), (True, False, False)])
def test_AG_1_a_question_needs_somebody_who_reads_it_and_can_answer(monkeypatch, reads, types, somebody):
    """`backread draft … > file` has a keyboard and nobody who sees the question."""
    from types import SimpleNamespace

    from backread import cli

    screen, keyboard = SimpleNamespace(isatty=lambda: reads), SimpleNamespace(isatty=lambda: types)
    monkeypatch.setattr(cli, "sys", SimpleNamespace(stdout=screen, stdin=keyboard))
    assert cli._somebody() is somebody


# While one message is on its way to the owner, something else happens to the same question. Both are told.


def test_AG_2_the_code_changed_while_the_owner_was_told_of_other_sessions(make, report, shop, monkeypatch):
    near = (Candidate("s1", "s1", "/w", NOW, 0.5, (), "same words"),)
    flow = make(look=lambda question, session: Looked(report, str(shop.root), near=near))
    monkeypatch.setattr(flow_module, "gone", lambda draft: ["app.py:1"])
    tell = flow.channel.tell

    def told(event, text):
        tell(event, text)
        if draft := flow.store.draft(flow.draft_id("Ev1")):
            assert flow.approve(draft.id, draft.digest, "chi")[0] in (Press.STALE, Press.ALREADY)

    flow.channel.tell = told
    flow.take("Ev1", "Why?", THREAD)
    flow.work()
    flow.tell_owner()
    [other, stale] = flow.channel.told
    assert "Not sent" not in other and stale.startswith("Not sent: ")


@pytest.mark.parametrize("reasons", [["not signed in", "no money left"], ["not signed in", "not signed in"]])
def test_AG_1_failing_again_while_the_first_failure_was_told(make, reasons):
    """The owner is quicker than Slack's answer: the card is there, and pressed, before we know that it is."""
    tries = iter(reasons)

    def look(question, session):
        raise RuntimeError(next(tries))

    def away(event, text):
        raise OSError("Slack is away")

    flow, other = make(look=look), make(look=look)  # two connections, as two processes have
    other.channel.tell, tell = away, flow.channel.tell

    def told(event, text):
        tell(event, text)
        if len(flow.channel.told) == 1:
            assert flow.again("Ev1", "chi") is None
            with pytest.raises(OSError, match="away"):
                other.work()

    flow.channel.tell = told
    flow.take("Ev1", "Why?", THREAD)
    flow.work()
    flow.tell_owner()
    assert [text.rpartition(": ")[2] for text in flow.channel.told] == reasons
