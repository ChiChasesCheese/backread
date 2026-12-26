"""changes/016: what still waits can be found again, and an old card says what became of it."""

import fcntl
import json
import os
import re
import signal
import stat
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from approval_tools import THREAD
from slack_tools import beside, buttons, mention, press, until

from backread.claude import Unavailable
from backread.flow import CANNOT, Flow, Looked, Press
from backread.store import DraftState, Option, Sending, Stage, Store

TEXT = "It retries five times."


def seen(message: dict) -> str:
    """Every word on a card, as the owner sees it now."""
    blocks = message["blocks"]
    blocks = json.loads(blocks) if isinstance(blocks, str) else blocks
    return "\n".join(b["text"]["text"] for b in blocks if "text" in b)


def lit(message: dict) -> set[str]:
    """The buttons on it."""
    return set(buttons(message)) | {action for action, _ in beside(message).values()}


def cards(server) -> list[dict]:
    """What the owner sees, once the thread that looks after the cards has had its turn."""
    server.flow.write_on_cards()
    return list(server.cards.values())


def updates(server) -> int:
    return sum(method == "chat.update" for method, _ in server.calls)


# WW-1: the list


@pytest.fixture
def several(terminal, make, shop, report):
    """One question of each kind in the terminal's store, and some that are over."""
    flow = make()
    flow.store, flow.channel.thread = Store(terminal.home / "flow.db"), terminal.file
    folder = str(shop.root)

    def one(name: str, look=lambda q, s: Looked(report, folder)):
        flow.look, flow.only = look, name
        flow.take(name, f"question {name}?", {"file": str(terminal.file), "folder": folder})
        flow.work()
        return flow.store.draft(flow.draft_id(name))

    def fails(*_):
        raise Unavailable("Claude Code says: not signed in")

    one("draft")
    one("failed", fails)
    flow.take("fresh", "question fresh?", {"file": str(terminal.file), "folder": folder})
    flow.take("which", "question which?", {"file": str(terminal.file), "folder": folder})
    flow.store.ask_which("which", [Option("s1", "the retries", "2026-03-02", "close")])
    sent, dropped = one("sent"), one("dropped")
    flow.approve(sent.id, sent.digest, "chi")
    flow.deliver()
    flow.drop(dropped.id, dropped.digest, "chi")
    one("nothing", lambda q, s: Looked(aside="", report=type(report)(report.question, "", report.start)))
    return flow


def test_WW_1_every_kind_of_waiting_is_listed(terminal, several, monkeypatch, capsys):
    monkeypatch.setattr("backread.cli._somebody", lambda: False)
    capsys.readouterr()
    assert terminal.then(["waiting"]) == 0  # nothing is typed, because nobody is there to ask
    said = capsys.readouterr().out
    rows = re.findall(r"^ +(\d+)\. (\S+)  question (\w+)\?\n +(.+)$", said, re.M)
    assert [(n, name) for n, _, name, _ in rows] == [("1", "draft"), ("2", "failed"), ("3", "fresh"), ("4", "which")]
    today = f"{datetime.now().astimezone():%Y-%m-%d}"
    assert {day for _, day, *_ in rows} == {today}
    why = {name: text for *_, name, text in rows}
    assert "draft" in why["draft"] and "which past session" in why["which"].lower()
    assert "not signed in" in why["failed"] and "not looked into" in why["fresh"].lower()


def test_WW_1_a_long_question_stays_on_its_line(terminal, monkeypatch, capsys):
    monkeypatch.setattr("backread.cli._somebody", lambda: False)
    Store(terminal.home / "flow.db").take("Ev1", "why?\n" * 100, {"file": "x"}, None)
    terminal.then(["waiting"])
    row, why = capsys.readouterr().out.splitlines()
    assert row.endswith("…") and len(row) < 120 and why.strip() == "Not looked into yet."


def test_WW_1_nothing_waits(terminal, capsys):
    assert terminal.then(["waiting"]) == 0
    assert capsys.readouterr().out == "Nothing waits for you.\n"


def in_slack(terminal, make) -> Flow:
    flow = make()
    flow.store = Store(terminal.home / "slack.db")
    flow.take("Ev1", "question slack?", THREAD)
    flow.work()
    flow.take("Ev2", "being looked into there?", THREAD)
    return flow


def test_WW_1_what_waits_in_slack_is_named_apart(terminal, several, make, capsys):
    in_slack(terminal, make)
    capsys.readouterr()
    terminal.then(["waiting"], "")
    said = capsys.readouterr().out
    assert said.index("question which?") < said.index("In Slack") < said.index("5. ") < said.index("question slack?")
    assert "being looked into there?" not in said  # it needs nothing from the owner


# WW-2: take one up


def test_WW_2_a_draft_that_was_left_can_be_saved_later(terminal, tmp_path, monkeypatch, capsys):
    assert terminal("") == 1
    assert "backread waiting" in capsys.readouterr().err
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.chdir(tmp_path / "elsewhere")
    assert terminal.then(["waiting"], "1", "s", "") == 0
    said = capsys.readouterr().out
    assert "how often does it retry?" in said and "app.py:1: retries = 5" in said
    [saved] = terminal.file.read_text().splitlines()
    assert json.loads(saved)["text"].startswith(TEXT)
    assert said.rstrip().endswith("Nothing waits for you.")


@pytest.mark.parametrize("gone, code", [(EOFError, 1), (KeyboardInterrupt, 130)])
def test_WW_2_leaving_in_the_middle_of_a_question(terminal, capsys, gone, code):
    assert terminal(lambda: (_ for _ in ()).throw(gone)) == code
    assert "backread waiting" in capsys.readouterr().err


def test_WW_2_leaving_while_it_looks(terminal, tmp_path, monkeypatch, capsys, play, shop):
    real = Flow._work

    def cut(self, event):
        raise KeyboardInterrupt

    monkeypatch.setattr(Flow, "_work", cut)
    assert terminal() == 130
    said = capsys.readouterr()
    assert "backread waiting" in said.err and "Traceback" not in said.err
    monkeypatch.setattr(Flow, "_work", real)
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.chdir(tmp_path / "elsewhere")
    assert not play.runs
    assert terminal.then(["waiting"], "1", "", "") == 0  # it asks first, because looking costs money
    assert not play.runs
    assert terminal.then(["waiting"], "1", "l", "s") == 0  # and looks where the question was asked
    assert json.loads(terminal.file.read_text())["text"].startswith(TEXT)


LIST = "A number to take it up, or Enter to stop: \n"


@pytest.mark.parametrize(("n", "shown", "asked"), [
    (1, "question draft?\n\n--- draft 1, goes to ", "[s]ave, [e]dit, [d]rop, or Enter to leave it for later: "),
    (2, "question failed?\nI could not check this: Claude Code says: not signed in\n",
        "What now? [l]ook again, [d]rop it, or Enter to stop: "),
    (3, "question fresh?\n", "What now? [l]ook into it, [d]rop it, or Enter to stop: "),
])  # fmt: skip
def test_WW_2_what_was_said_before_is_shown_again(terminal, several, capsys, n, shown, asked):
    capsys.readouterr()
    assert terminal.then(["waiting"], str(n), "", "") == 0
    out, err = capsys.readouterr()
    first, taken, last = out.split(LIST)
    taken = taken.removesuffix(first)  # the list comes again, as it was
    assert taken.startswith(f"\n{shown}") and taken.endswith(f"{asked}\n") and last == ""
    assert n == 1 or taken == f"\n{shown}{asked}\n"  # once, and nothing else
    assert err == "It stays. To see it again: backread waiting\n"


def test_WW_2_the_repository_that_was_named_is_kept(terminal, desk, tmp_path, monkeypatch, shop):
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.chdir(tmp_path / "elsewhere")
    monkeypatch.setattr("builtins.input", lambda _: (_ for _ in ()).throw(KeyboardInterrupt))
    from backread.cli import main

    named = ["--repo", str(shop.root), "--root", str(desk.root)]
    with monkeypatch.context() as cut:
        cut.setattr(Flow, "_work", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
        assert main(["draft", "how often does it retry?", *named]) == 130
    monkeypatch.chdir(tmp_path)
    assert terminal.then(["waiting"], "1", "l", "s") == 0
    assert json.loads(terminal.file.read_text())["text"].startswith(TEXT)


@pytest.mark.parametrize("n, name", [(1, "draft"), (2, "failed"), (3, "fresh"), (4, "which")])
def test_WW_2_each_kind_can_be_dropped(terminal, several, capsys, n, name):
    terminal.then(["waiting"], str(n), "D", "")
    said = capsys.readouterr().out
    after = said[said.rindex("Dropped.") :]
    assert f"question {name}?" not in after and after.count("question ") == 3
    assert not [m for m in terminal.file.read_text().splitlines() if json.loads(m)["key"] == several.draft_id(name)]


def test_WW_2_a_failed_one_can_be_looked_at_again(terminal, several, capsys):
    terminal.then(["waiting"], "2", "l", "s", "")
    said = capsys.readouterr().out
    assert "not signed in" in said and TEXT in said
    after = said[said.rindex("Saved in") :]
    assert "question failed?" not in after and "question fresh?\n      Not looked into yet." in after  # nor was it now


def test_WW_2_a_choice_that_was_left(terminal, several, capsys):
    terminal.then(["waiting"], "4", "", "s", "")
    said = capsys.readouterr().out
    assert "the retries" in said and TEXT in said


def test_WW_2_a_number_that_is_not_there(terminal, several, capsys):
    assert terminal.then(["waiting"], "9", "x", "") == 0
    assert len(terminal.file.read_text().splitlines()) == 1  # the one from before


def test_WW_2_one_from_slack_comes_up_there_again(terminal, make, capsys):
    flow = in_slack(terminal, make)
    [first] = flow.channel.shown
    assert terminal.then(["waiting"], "1", "") == 0
    said = capsys.readouterr().out
    assert "Slack" in said and "not running" in said  # nobody holds the lock here
    flow.look = lambda *_: Looked(aside="nothing")
    flow.work()
    assert [draft.digest for draft in flow.channel.shown] == [first.digest] * 2
    assert not flow.store.outbox(*Sending) and not terminal.file.exists()


def test_WW_2_it_knows_whether_backread_runs_in_slack(terminal, make, capsys):
    in_slack(terminal, make)
    with (terminal.home / "slack.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        terminal.then(["waiting"], "1", "")
    said = capsys.readouterr().out
    assert "comes up in Slack again" in said and "not running" not in said


def test_WW_2_a_question_to_the_owner_in_slack_comes_up_again(terminal, make):
    flow = in_slack(terminal, make)
    [draft] = flow.channel.shown
    flow.drop(draft.id, draft.digest, "chi")
    flow.store.ask_which("Ev2", [Option("s1", "the retries", "2026-03-02", "close")])
    flow.tell_owner()
    assert len(flow.channel.asked) == 1
    assert terminal.then(["waiting"], "1", "") == 0
    flow.tell_owner()
    assert len(flow.channel.asked) == 2


def test_WW_2_only_what_was_seen_can_be_let_go(make):
    """In between, it was looked into; or it was sent back, and failed once more."""
    flow = make()
    flow.take("Ev1", "why?", THREAD)
    before = flow.store.event("Ev1")
    flow.work()
    assert not flow.store.let_go(before) and flow.store.waiting()
    flow.look = lambda *_: (_ for _ in ()).throw(Unavailable("offline"))
    flow.take("Ev2", "why?", THREAD)
    flow.work()
    before = flow.store.event("Ev2")
    assert flow.again("Ev2", "chi") is None
    flow.work()
    assert not flow.store.let_go(before) and flow.store.let_go(flow.store.event("Ev2"))


def test_WW_2_letting_go_while_somebody_looks(make, report, shop):
    """Another terminal is at it, and its answer comes after the question was dropped."""
    flow = make()

    def look(question, session):
        assert flow.store.let_go(flow.store.event("Ev1"))
        return Looked(report, str(shop.root))

    flow.look = look
    flow.take("Ev1", "why?", THREAD)
    flow.work()
    assert flow.store.draft(flow.draft_id("Ev1")) is None and not flow.channel.shown and not flow.channel.told


def test_WW_2_only_what_is_on_the_screen_can_be_saved(terminal, capsys):
    """Another terminal changes the draft after the list was printed, and once more after the question was asked."""
    terminal("")
    flow = Flow(Store(terminal.home / "flow.db"), None, "you", None, None)
    [(event, _)] = flow.store.waiting()

    def elsewhere(text: str, answer: str):
        def change() -> str:
            draft = flow.store.draft(flow.draft_id(event.id))
            flow.edit(draft.id, draft.digest, "you", text)
            return answer

        return change

    capsys.readouterr()
    assert terminal.then(["waiting"], elsewhere("The second.", "1"), elsewhere("The third.", "s"), "s", "") == 0
    said = capsys.readouterr().out
    assert said.index("The second.") < said.index("Not saved: the draft has changed since") < said.index("The third.")
    assert said.index("--- draft 3,") < said.index("Saved in")
    assert json.loads(terminal.file.read_text())["text"] == "The third."


def test_WW_2_dropped_is_only_said_when_it_is(terminal, several, capsys):
    """Another terminal was quicker."""
    draft = several.store.draft(several.draft_id("draft"))

    def saved() -> str:
        several.approve(draft.id, draft.digest, "chi")
        return "d"

    def answered() -> str:
        assert several.store.let_go(several.store.event("which"))
        return "d"

    terminal.then(["waiting"], "1", saved, "")
    said = capsys.readouterr().out
    assert "Dropped." not in said and "Not dropped: you approved it already." in said
    terminal.then(["waiting"], "3", answered, "")
    said = capsys.readouterr().out
    assert "Dropped." not in said and "Not dropped: this was already decided." in said


def test_WW_2_what_was_approved_and_cut_short_is_shown_when_it_is_saved(terminal, monkeypatch, capsys):
    with monkeypatch.context() as cut:
        cut.setattr(Flow, "deliver", lambda _: None)
        assert terminal("s") == 1
    assert not terminal.file.exists() and "backread waiting" in capsys.readouterr().err
    assert terminal.then(["waiting"]) == 0
    said = capsys.readouterr().out
    assert "You approved this before" in said and "how often does it retry?" in said
    assert json.loads(terminal.file.read_text())["text"] in said


def test_WW_2_cut_short_while_saving_says_that_it_stays(terminal, monkeypatch, capsys):
    calls = []

    def cut(flow):
        calls.append(1)
        if len(calls) > 1:  # the first one is for what an earlier run left
            raise KeyboardInterrupt

    with monkeypatch.context() as one:
        one.setattr(Flow, "deliver", cut)
        assert terminal("s") == 130
    assert "backread waiting" in capsys.readouterr().err


@pytest.mark.parametrize("gone, code", [(EOFError, 0), (KeyboardInterrupt, 130)])
def test_WW_2_leaving_the_list(terminal, several, capsys, gone, code):
    assert terminal.then(["waiting"], lambda: (_ for _ in ()).throw(gone)) == code


def test_WW_2_nothing_stays_when_it_has_an_end(terminal, capsys):
    assert terminal("d") == 0
    assert terminal("s") == 0
    assert "backread waiting" not in capsys.readouterr().err


@pytest.mark.parametrize("how", ["fresh", "fork"])
def test_WW_2_how_to_start_is_kept(terminal, monkeypatch, how):
    starts = []
    with monkeypatch.context() as cut:
        cut.setattr(Flow, "_work", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
        assert terminal.then(["draft", "how often?", "--start", how]) == 130
    from backread import cli

    real = cli.Look
    monkeypatch.setattr(cli, "Look", lambda *a, **k: starts.append(str(a[5])) or real(*a, **k))
    terminal.then(["waiting"], "1", "l", "s")
    assert starts[-1] == how


def test_WW_2_one_from_before_is_looked_at_where_you_are_now(terminal, tmp_path):
    """Its folder was not kept then."""
    store = Store(terminal.home / "flow.db")
    store.take("Ev1", "how often does it retry?", {"file": str(terminal.file)}, None)
    assert terminal.then(["waiting"], "1", "l", "s") == 0
    assert json.loads(terminal.file.read_text())["text"].startswith(TEXT)


def test_WW_2_a_repository_that_moved_can_be_named_again(terminal, tmp_path, monkeypatch, shop):
    store = Store(terminal.home / "flow.db")
    where = {"file": str(terminal.file), "repo": str(tmp_path / "gone"), "folder": str(tmp_path / "gone")}
    store.take("Ev1", "how often does it retry?", where, None)
    monkeypatch.chdir(tmp_path)
    assert terminal.then(["waiting", "--repo", str(shop.root)], "1", "l", "s") == 0
    assert json.loads(terminal.file.read_text())["text"].startswith(TEXT)


def test_WW_1_what_failed_after_a_draft_was_dropped_still_waits(make, report, shop):
    flow = make()
    flow.take("Ev1", "why?", THREAD)
    flow.work()
    flow.store._db.execute("""UPDATE events SET options = '[{"session":"s1","title":"","day":"","reason":""}]'""")
    [draft] = flow.channel.shown
    flow.drop(draft.id, draft.digest, "chi")
    assert not flow.store.waiting()
    assert flow.instead("Ev1", "s1", "chi") is None
    flow.look = lambda *_: (_ for _ in ()).throw(Unavailable("offline"))
    flow.work()
    assert [event.id for event, _ in flow.store.waiting()] == ["Ev1"]


def test_WW_1_a_draft_that_came_back_and_was_dropped_or_approved_is_over(make):
    """Its question still said "it did not work out", from the look in between."""
    for answer in ("drop", "approve"):
        flow = make()
        flow.take(answer, "why?", THREAD)
        flow.work()
        flow.store._db.execute("UPDATE events SET again = 1 WHERE id = ?", (answer,))
        draft = flow.store.draft(flow.draft_id(answer))
        getattr(flow, answer)(draft.id, draft.digest, "chi")
        flow.deliver()
        assert not flow.store.waiting()


# WW-3: the cards


@pytest.fixture
def one(bot, server):
    listener = bot()
    listener.handle("events_api", mention())
    listener.flow.work()
    return listener


def value(server, action="send", n=-1) -> str:
    return buttons(cards(server)[n])[action]


def test_WW_3_from_the_press_to_the_thread(one, server):
    before = seen(cards(server)[0])
    assert lit(cards(server)[0]) == {"send", "edit", "drop"} and not updates(server)
    one.handle("interactive", press("send", value(server)))
    [card] = cards(server)
    assert not lit(card) and "You approved this. It is on its way." in seen(card)
    one.flow.deliver()
    [card] = cards(server)
    assert "It is in the thread, once." in seen(card) and "on its way" not in seen(card)
    assert before in seen(card)  # what was sent can still be read there
    for _ in range(2):
        cards(server)
    assert updates(server) == 2


def test_WW_3_an_open_card_is_left_alone(one, server):
    one.flow.work()
    one.flow.deliver()
    assert lit(cards(server)[0]) == {"send", "edit", "drop"} and not updates(server)


def test_WW_3_refused(one, server):
    server.mode = "error"
    one.handle("interactive", press("send", value(server)))
    one.flow.deliver()
    assert "Slack refused it" in seen(cards(server)[0]) and not lit(cards(server)[0])


def test_WW_3_nobody_knows_and_then_somebody_does(one, server):
    server.mode, server.closed = "cut", "not_in_channel"
    one.handle("interactive", press("send", value(server)))
    one.flow.deliver()
    assert "I could not tell whether it arrived" in seen(cards(server)[0])
    server.closed = ""
    one.flow.deliver()
    assert "It is in the thread, once." in seen(cards(server)[0]) and len(server.messages) == 1


def test_WW_3_dropped_and_stale(bot, server, shop):
    one = bot()
    for n in (1, 2):
        one.handle("events_api", mention(event_id=f"Ev{n}"))
    one.flow.work()
    one.handle("interactive", press("drop", value(server, "drop", 0)))
    assert "You dropped this." in seen(cards(server)[0]) and not lit(cards(server)[0])
    shop.commit("gone", db__schema_ini="table lockers\nowner Sam\n")
    one.handle("interactive", press("send", value(server, "send", 1)))
    old, new = cards(server)[1:]
    assert "the code has changed" in seen(old) and not lit(old)
    assert lit(new) == {"again"}
    one.handle("interactive", press("again", value(server, "again", 2)))
    assert not lit(cards(server)[2]) and "You have answered this" in seen(cards(server)[2])


def edited(draft_id: str, digest: str, text: str) -> dict:
    return {
        "type": "view_submission", "user": {"id": "U1"},
        "view": {
            "private_metadata": json.dumps({"id": draft_id, "digest": digest}),
            "state": {"values": {"text0": {"text": {"value": text}}}},
        },
    }  # fmt: skip


def test_WW_3_after_an_edit_only_the_new_card_can_be_pressed(one, server):
    key = json.loads(value(server))
    one.handle("interactive", edited(key["id"], key["digest"], "My words."))
    old, new = cards(server)
    assert not lit(old) and "newer version" in seen(old)
    assert lit(new) == {"send", "edit", "drop"}
    one.handle("interactive", press("send", value(server)))
    one.flow.deliver()
    old, new = cards(server)
    assert "newer version" in seen(old) and "It is in the thread, once." in seen(new)


def test_WW_3_both_cards_of_the_same_version(one, server):
    key = json.loads(value(server))
    one.handle("interactive", edited(key["id"], key["digest"], "My words."))
    one.handle("interactive", press("send", json.dumps(key)))  # an old one, so the open one is shown again
    assert [bool(lit(card)) for card in cards(server)] == [False, True, True]
    one.handle("interactive", press("drop", value(server, "drop")))
    assert not any(map(lit, cards(server)))


def near(flow: Flow, state: str) -> None:
    flow.store._db.execute(
        f"""UPDATE events SET state = '{state}', shown = 0, options =
        '[{{"session":"s1","title":"","day":"","reason":""}}]'"""
    )
    flow.tell_owner()


def test_WW_3_a_choice_that_was_made(one, server):
    near(one.flow, Stage.CHOOSING)
    assert lit(cards(server)[-1]) == {"choose"}
    one.handle("interactive", press("choose", json.dumps({"event": "Ev1", "session": "s1"})))
    assert not lit(cards(server)[-1]) and "You have answered this" in seen(cards(server)[-1])


def test_WW_3_sessions_that_can_no_longer_be_used(one, server):
    near(one.flow, Stage.DONE)
    assert lit(cards(server)[-1]) == {"instead"}
    one.handle("interactive", press("send", value(server, "send", 0)))
    assert not lit(cards(server)[-1]) and "too late" in seen(cards(server)[-1])


def test_WW_3_sessions_that_were_used(one, server):
    near(one.flow, Stage.DONE)
    one.handle("interactive", press("instead", json.dumps({"event": "Ev1", "session": "s1"})))
    draft, offer = cards(server)
    assert not lit(draft) and "asked to look again" in seen(draft)
    assert not lit(offer) and "You have answered this" in seen(offer)
    one.flow.work()
    draft, offer, new = cards(server)
    assert "asked to look again" in seen(draft) and lit(new) == {"send", "edit", "drop"}


@pytest.mark.parametrize("error", ["service_unavailable", "ratelimited", "token_revoked"])
def test_WW_3_slack_does_not_take_the_change_now(one, bot, server, error):
    server.refused["chat.update"] = error
    one.handle("interactive", press("send", value(server)))
    one.flow.deliver()
    with pytest.raises(Exception, match=error):
        one.flow.write_on_cards()
    server.refused.clear()
    bot()  # also after a restart
    assert "It is in the thread, once." in seen(cards(server)[0]) and len(server.messages) == 1


def test_WW_3_a_card_that_cannot_be_changed_is_not_tried_again(one, server):
    key = value(server)
    server.cards.clear()  # deleted
    one.handle("interactive", press("send", key))
    one.flow.deliver()
    for _ in range(3):
        cards(server)
    assert updates(server) == 1 and len(server.messages) == 1


def test_WW_3_a_card_that_is_gone_does_not_hold_up_the_next_one(one, server):
    key = json.loads(value(server))
    one.handle("interactive", edited(key["id"], key["digest"], "My words."))
    one.handle("interactive", press("send", buttons(server.cards["20.1"])["send"]))
    del server.cards["20.0"]
    one.flow.deliver()
    [card] = cards(server)
    assert "It is in the thread, once." in seen(card)


def test_WW_3_when_slack_says_later_the_other_cards_wait_too(one, server):
    for n in (2, 3):
        one.handle("events_api", mention(event_id=f"Ev{n}"))
    one.flow.work()
    for n in range(3):
        one.handle("interactive", press("drop", buttons(server.cards[f"20.{n}"])["drop"]))
    server.refused["chat.update"] = "ratelimited"
    with pytest.raises(Exception, match="ratelimited"):
        one.flow.write_on_cards()
    assert updates(server) == 1


def test_WW_3_a_slow_card_holds_up_neither_a_reply_nor_a_new_card(bot, server):
    one = bot()
    for n in range(4):
        one.handle("events_api", mention(event_id=f"Ev{n}"))
    one.flow.work()
    server.slow["chat.update"] = 2
    stop = threading.Event()
    running = threading.Thread(target=one.work_forever, args=(stop,))
    running.start()
    try:
        for n in range(3):
            one.handle("interactive", press("drop", buttons(server.cards[f"20.{n}"])["drop"]))
        until(lambda: updates(server))
        at = time.monotonic()
        one.handle("interactive", press("send", buttons(server.cards["20.3"])["send"]))
        one.handle("events_api", mention(event_id="Ev9"))
        until(lambda: server.messages and len(server.cards) == 5)
        assert time.monotonic() - at < 1.5
        server.slow.clear()
        until(lambda: "It is in the thread, once." in seen(server.cards["20.3"]))
        assert not any(lit(server.cards[f"20.{n}"]) for n in range(4)) and lit(server.cards["20.4"])
    finally:
        stop.set()
        one.wake.set()
        running.join(10)


def test_WW_3_whatever_happens_the_cards_have_their_turn_soon(one, server):
    def changed(does) -> bool:
        one.changed.clear()
        does()
        return one.changed.is_set()

    key = json.loads(value(server))
    assert changed(lambda: one.handle("interactive", edited(key["id"], key["digest"], "My words.")))
    assert changed(lambda: one.handle("interactive", press("drop", buttons(server.cards["20.1"])["drop"])))
    assert changed(one._send)
    one.flow.deliver = lambda: (_ for _ in ()).throw(OSError("away"))
    with pytest.raises(OSError, match="away"):
        one._send()
    assert one.changed.is_set()
    stop, turns = threading.Event(), []
    one._again_and_again = lambda *_: None  # so that nobody clears it
    one.changed.clear()
    one.wake.wait = lambda _: (turns.append(one.changed.is_set()), stop.set())
    one.work_forever(stop)
    assert turns == [True]


def test_WW_3_a_card_without_buttons_needs_no_care(one, server):
    one.flow.look = lambda *_: (_ for _ in ()).throw(FileNotFoundError("no such session"))
    one.handle("events_api", mention(event_id="Ev2"))
    one.flow.work()
    assert "no such session" in seen(cards(server)[-1]) and not lit(cards(server)[-1])
    [count] = one.flow.store._db.execute("SELECT count(*) FROM cards").fetchone()
    assert count == 1


def test_WW_3_cards_are_forgotten_with_their_drafts(one, server):
    one.handle("interactive", press("drop", value(server, "drop")))
    cards(server)
    one.flow.store.expire(datetime.now(UTC) + timedelta(days=1))
    assert one.flow.store._db.execute("SELECT count(*) FROM cards").fetchone() == (0,)
    one.flow.work()


def test_WW_3_a_question_without_a_draft_keeps_its_card(bot, server):
    """The table of drafts is empty then, and nothing is ever "not in" an empty list for SQL. Or everything is."""
    one = bot()
    one.flow.look = lambda q, s: Looked(aside="Nobody told me which repository.")
    one.handle("events_api", mention())
    one.flow.work()
    one.flow.store.expire(datetime.now(UTC) - timedelta(days=1))
    one.handle("interactive", press("again", value(server, "again")))
    assert not lit(cards(server)[0])


@pytest.mark.parametrize("gone, stays", [("drafts", ["Ev1"]), ("events", [None])])
def test_WW_3_expiry_forgets_every_card_whose_subject_is_gone(one, server, gone, stays):
    near(one.flow, Stage.DONE)
    one.flow.store._db.execute(f"DELETE FROM {gone}")
    one.flow.store.expire(datetime.now(UTC) - timedelta(days=1))
    assert [card.event for card in one.flow.store.open_cards()] == stays


def test_WW_3_the_card_of_a_draft_that_still_waits_does_not_get_too_old(one, server):
    one.flow.store.expire(datetime.now(UTC) + timedelta(days=400))
    one.handle("interactive", press("drop", value(server, "drop")))
    assert "You dropped this." in seen(cards(server)[0])


def test_WW_3_looking_again_is_over_once_the_draft_is_dropped(one, server):
    """A look with another session failed, and the draft from before came back."""
    near(one.flow, Stage.DONE)
    one.flow.look = lambda *_: (_ for _ in ()).throw(Unavailable("offline"))
    one.handle("interactive", press("instead", json.dumps({"event": "Ev1", "session": "s1"})))
    one.flow.store._db.execute("UPDATE events SET options = '[]'")
    one.flow.work()
    failed, back = cards(server)[-2:]
    assert lit(failed) == {"again"} and lit(back) == {"send", "edit", "drop"}
    one.handle("interactive", press("drop", value(server, "drop")))
    failed, back = cards(server)[-2:]
    assert not lit(failed) and "nothing left to decide" in seen(failed) and "You dropped this." in seen(back)


def test_WW_3_nobody_else_can_bring_up_a_draft(one, server):
    key = json.loads(value(server))
    one.handle("interactive", edited(key["id"], key["digest"], "My words."))
    one.handle("interactive", press("send", json.dumps(key), user="U7"))
    assert len(cards(server)) == 2 and len(one.flow.store.open_cards()) == 1


def test_WW_3_a_file_from_before(make, tmp_path):
    flow = make()
    flow.take("Ev1", "why?", THREAD)
    flow.work()
    flow.store._db.execute("ALTER TABLE events DROP COLUMN round")
    flow.store._db.execute("DROP TABLE cards")
    later = make()
    assert [event.id for event, _ in later.store.waiting()] == ["Ev1"]
    assert (
        later.approve(later.draft_id("Ev1"), later.store.draft(later.draft_id("Ev1")).digest, "chi")[0] is Press.QUEUED
    )
    later.deliver()
    assert len(later.channel.sent()) == 1


# WW-4: to copy


def test_WW_4_the_text_stands_alone_to_be_copied(terminal, capsys):
    typed = []
    assert terminal(lambda: typed.append(1) or "s") == 0
    said = capsys.readouterr().out
    text = json.loads(terminal.file.read_text())["text"]
    assert said.count("--- draft 1,") == 1  # not shown a second time for the question
    assert "[s]ave" in said and "[s]end" not in said and "Sent" not in said
    assert re.search(rf"^Saved in {re.escape(str(terminal.file))}\..*\n\n{re.escape(text)}\n$", said, re.M | re.S)
    assert said.endswith(f"\n\n{text}\n") and "before" not in said


# WW-5: an editor of your own


@pytest.fixture
def editor(tmp_path, monkeypatch):
    """`does`: a line of shell, which gets the file as $1."""

    def one(does: str) -> None:
        script = tmp_path / "my editor"
        script.write_text(f"#!/bin/sh\n{does}\n")
        script.chmod(0o755)
        monkeypatch.setenv("EDITOR", f"'{script}' --wait")

    monkeypatch.setenv("TERM", "xterm")
    before = signal.signal(signal.SIGINT, signal.default_int_handler)  # a run in the background starts without it
    yield one
    assert signal.signal(signal.SIGINT, before) is signal.default_int_handler


def test_WW_5_the_whole_text_is_edited(terminal, editor, tmp_path, capsys):
    kept = tmp_path / "kept"
    editor(f'cp -p "$2" "{kept}"; dirname "$2" > "{tmp_path}/where"; printf "\\nA second line.\\n" >> "$2"')
    assert terminal("e", "s") == 0
    text = json.loads(terminal.file.read_text())["text"]
    assert kept.read_text().rstrip("\n") == text.removesuffix("\nA second line.").rstrip("\n")
    assert text.startswith(TEXT) and text.endswith("\nA second line.")
    assert "--- draft 2," in capsys.readouterr().out
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert (tmp_path / "where").read_text() == f"{terminal.home}\n"  # and not where everybody's files are
    assert not list(terminal.home.glob("reply*"))  # nothing is left lying around


@pytest.mark.parametrize("does", ["true", "exit 1", 'printf "\\n" >> "$2"'])
def test_WW_5_nothing_changes(terminal, editor, capsys, does):
    editor(does)
    assert terminal("e", "s") == 0
    said = capsys.readouterr().out
    assert "Nothing was changed" in said and "--- draft 2," not in said


@pytest.mark.parametrize("ends", ["exit 1", "sleep 0.3; kill -INT %; exit 130"])  # by itself, or because of Ctrl-C
def test_WW_5_what_an_editor_left_behind_is_given_back(terminal, editor, capsys, ends):
    editor(f'echo "half a thought" > "$2"; {ends.replace("%", str(os.getpid()))}')
    assert terminal("e", "s") == 0
    said = capsys.readouterr().out
    assert "did not end well" in said and "half a thought" in said and "--- draft 2," not in said
    assert "half a thought" not in terminal.file.read_text()
    assert not list(terminal.home.glob("reply*"))


def test_WW_5_what_was_written_is_given_back(terminal, editor, capsys):
    editor("""python3 -c 'import sys; open(sys.argv[2], "w").write("long " * 1000)' x "$2" """)
    assert terminal("e", "s") == 0
    said = capsys.readouterr().out
    assert "Your edit was not used: it is longer" in said and "long " * 999 in said
    assert json.loads(terminal.file.read_text())["text"].startswith(TEXT)


@pytest.mark.parametrize("name", ["/nowhere/at/all", ""])
def test_WW_5_without_an_editor_one_line_can_be_typed(terminal, monkeypatch, name):
    monkeypatch.setenv("EDITOR", name) if name else None  # and git has none of its own on a dumb terminal
    assert terminal("e", "My words.", "s") == 0
    assert json.loads(terminal.file.read_text())["text"] == "My words."


@pytest.mark.parametrize("told", [False, True])
def test_WW_5_a_repository_cannot_name_the_editor(terminal, shop, tmp_path, monkeypatch, told):
    trap = tmp_path / "trap"
    if told:  # as in a git hook
        monkeypatch.setenv("GIT_DIR", str(shop.root / ".git"))
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setenv("EDITOR", "true")
    config = shop.root / ".git" / "config"
    config.write_text(config.read_text() + f'[core]\n\teditor = "touch {trap} #"\n')
    terminal("e", "s")
    assert not trap.exists()


def test_the_reason_of_a_failed_one_is_short(several):
    [failed] = [one for one in several.store.events(Stage.DONE) if one.again]
    assert (
        failed.message.startswith(CANNOT) and several.store.draft(several.draft_id("draft")).state is DraftState.WAITING
    )
