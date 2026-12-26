"""What goes out is what was seen, and what is said after a press is true: changes/013, specs/seen-is-sent."""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import replace

import pytest

pytest.importorskip("slack_sdk")

from approval_tools import GOOD, says
from slack_sdk.errors import SlackApiError
from slack_tools import buttons, mention, press, until, words

from backread import slack
from backread.cli import main
from backread.draft import MAX_REPLY, LeftOut, _unknown, write_draft
from backread.flow import MASKED, Looked, Press
from backread.model import Candidate
from backread.slack import plain
from backread.store import DraftState, Sending

LONG = says(*((f"Sentence {n} says that the index is there. " + f"word{n} " * 100, ["F1"]) for n in range(5)))


def blocks(message: dict) -> list[dict]:
    found = message.get("blocks") or []
    return json.loads(found) if isinstance(found, str) else found


def on_card(message: dict) -> str:
    return "".join(b["text"]["text"] for b in blocks(message) if b["type"] == "section")


def answers(server) -> list[str]:
    return [given["text"] for method, given in server.calls if method == "chat.postEphemeral"]


def ready(bot, server, ask=GOOD, text="<@B1> why is the locker page slow?"):
    one = bot(ask)
    one.handle("events_api", mention(text))
    one.flow.work()
    return one, buttons(server.to_owner()[-1])


def form(server) -> dict:
    view = [given["view"] for method, given in server.calls if method == "views.open"][-1]
    return json.loads(view) if isinstance(view, str) else view


def saved(view: dict, *texts: str, user="U1") -> dict:
    """What Slack sends when the form is saved, with these texts in its boxes, or as they were."""
    values = {}
    for n, block in enumerate(view["blocks"]):
        text = texts[n] if n < len(texts) else "" if texts else block["element"]["initial_value"]
        assert text or block.get("optional"), "Slack does not let an empty box through"
        assert "\n" not in text or block["element"].get("multiline"), "Slack makes one line of it"
        values[block["block_id"]] = {block["element"]["action_id"]: {"value": text or None}}
    return {"type": "view_submission", "user": {"id": user}, "view": view | {"state": {"values": values}}}


def test_SS_1_every_character_that_goes_out_was_on_the_card(bot, server):
    one, keys = ready(bot, server, LONG)
    card = on_card(server.to_owner()[-1])
    one.handle("interactive", press("send", keys["send"]))
    one.flow.deliver()
    [reply] = server.messages
    assert len(reply["text"]) > 3000 and reply["text"] in card


def test_SS_1_what_is_too_long_to_show_is_not_written(report, shop):
    huge = says(*((f"Sentence {n}. " + "x" * 1200, ["F1"]) for n in range(6)))
    draft = write_draft(huge, report, draft_id="d", destination={}, repo=str(shop.root), now=NOON)
    assert len(draft.text) <= MAX_REPLY and "Sentence 1." in draft.text and "Sentence 5." not in draft.text
    assert "Based on db/schema.ini:2" in draft.text
    assert "3 sentences too long" in draft.note
    for alone in ("x" * 9000, "x" * (MAX_REPLY - 10)):
        with pytest.raises(LeftOut, match="1 sentence too long"):
            write_draft(says((alone, ["F1"])), report, draft_id="d", destination={}, repo="", now=NOON)
    after = says(("x" * 9000, ["F1"]), ("The index is there.", ["F1"]))
    draft = write_draft(after, report, draft_id="d", destination={}, repo="", now=NOON)
    assert draft.text.startswith("The index is there.")


def test_SS_1_one_reply_is_one_message(report):
    """Slack may make two of a message of more than about 4000 characters, and it gets these as five and four."""
    draft = write_draft(
        says(*(("a < b & c > d " * 60, ["F1"]) for _ in range(6))),
        report,
        draft_id="d",
        destination={},
        repo="",
        now=NOON,
    )
    assert 2000 < len(plain(draft.text)) <= MAX_REPLY < 4000


def test_SS_1_text_without_a_space_is_split_too(bot, server):
    one, _ = ready(bot, server)
    for long in ("汉" * MAX_REPLY, "x" * 2899 + "  " + "y" * 700, "x" * 2900, "x" * 2901):
        one.handle("interactive", press("edit", buttons(server.to_owner()[-1])["edit"]))
        one.handle("interactive", saved(form(server), long))
        assert long in on_card(server.to_owner()[-1])


def test_SS_1_a_card_that_was_cut_short_no_longer_counts(bot, server):
    """Before this, a card showed 2900 characters, and its button stood for all of them."""
    one, _ = ready(bot, server, LONG)
    draft = one.flow.store.draft(one.flow.draft_id("Ev1"))
    whole = json.dumps([draft.version, draft.destination, draft.text], sort_keys=True, ensure_ascii=False)
    old = json.dumps({"id": draft.id, "digest": hashlib.sha256(whole.encode()).hexdigest()[:32]})
    one.handle("interactive", press("send", old))
    one.flow.deliver()
    assert not server.messages and draft.text in on_card(server.to_owner()[-1])
    assert answers(server)[-1] == "Not sent: the draft has changed since; look at the new one."


def test_SS_1_what_does_not_fit_beside_it_says_so(bot, server):
    ready(bot, server, text="<@B1> why? " + "at frame 7 " * 600)
    [asked, *_] = [b["text"]["text"] for b in blocks(server.to_owner()[-1]) if b["type"] == "section"]
    assert asked.startswith("They asked: why?") and asked.endswith("(cut here)")


def test_SS_1_a_long_one_can_be_edited_too(bot, server):
    one, keys = ready(bot, server, LONG)
    one.handle("interactive", press("edit", keys["edit"]))
    view = form(server)
    before = one.flow.store.draft(one.flow.draft_id("Ev1")).text
    assert len(view["blocks"]) > 1
    one.handle("interactive", saved(view))
    assert one.flow.store.draft(one.flow.draft_id("Ev1")).text == before
    one.handle("interactive", press("edit", buttons(server.to_owner()[-1])["edit"]))
    back = saved(form(server), "Only ", "this.")
    boxes = back["view"]["state"]["values"]
    back["view"]["state"]["values"] = dict(reversed(boxes.items()))  # nobody promises an order
    one.handle("interactive", back)
    one.handle("interactive", press("send", buttons(server.to_owner()[-1])["send"]))
    one.flow.deliver()
    assert [m["text"] for m in server.messages] == ["Only this."]


def test_SS_1_an_edit_that_could_not_be_shown_is_given_back(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("edit", keys["edit"]))
    one.handle("interactive", saved(form(server), "y" * (MAX_REPLY + 1)))
    assert one.flow.store.draft(one.flow.draft_id("Ev1")).version == 1
    assert "Your edit was not used" in server.to_owner()[-1]["text"] and str(MAX_REPLY) in server.to_owner()[-1]["text"]


def test_SS_2_one_refused_card_does_not_stop_the_rest(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("send", keys["send"]))
    answer = server.answer

    def picky(method, given):
        if method == "chat.postMessage" and "poison" in str(given.get("blocks")):
            return 200, {"ok": False, "error": "invalid_blocks"}
        return answer(method, given)

    server.answer = picky
    one.handle("events_api", mention("<@B1> poison?", "Ev2"))
    one.handle("events_api", mention("<@B1> and the other page?", "Ev3"))
    one.flow.work()
    one.flow.deliver()
    assert len(server.messages) == 1
    [plain] = [m for m in server.to_owner() if "poison" in m["text"] and not m.get("blocks")]
    for part in ("The index is there now", "db/schema.ini:2", "invalid_blocks", "no buttons", "<@U7>", "<#C1>"):
        assert part in plain["text"]
    assert "the other page" in on_card(server.to_owner()[-1])
    before = len(server.calls)
    one.flow.work()
    assert len(server.calls) == before  # nothing is left to show


def test_SS_2_the_plain_words_call_nobody(bot, server):
    answer = server.answer
    server.answer = lambda method, given: (
        (200, {"ok": False, "error": "invalid_blocks"})
        if method == "chat.postMessage" and given.get("blocks")
        else answer(method, given)
    )
    ready_or_not = bot(says(("The index is there, <!channel>.", ["F1"])))
    ready_or_not.handle("events_api", mention())
    ready_or_not.flow.work()
    said = server.to_owner()[-1]["text"]
    assert "&lt;!channel&gt;" in said and "<!channel>" not in said and "<@U7> asked in <#C1>" in said


def test_SS_2_words_that_are_refused_are_not_repeated(bot, server):
    server.refused["chat.postMessage"] = "msg_too_long"
    with pytest.raises(SlackApiError):
        bot().flow.channel.tell_owner("Only words.")
    assert len(server.calls) == 1


def test_SS_2_news_that_cannot_be_told_holds_up_nothing_either(bot, server):
    answer = server.answer
    server.answer = lambda method, given: (
        (200, {"ok": False, "error": "msg_too_long"})
        if method == "chat.postMessage" and "poison" in str(given)
        else answer(method, given)
    )
    one = bot(says())
    one.handle("events_api", mention("<@B1> poison?", "Ev1"))
    one.handle("events_api", mention("<@B1> and the other page?", "Ev2"))
    with pytest.raises(Exception, match="msg_too_long"):
        one.flow.work()
    assert "the other page" in on_card(server.to_owner()[-1])


@pytest.mark.parametrize("status, error, times", [(429, "ratelimited", 3), (500, "internal_error", 1)])
def test_SS_2_later_is_not_no(bot, server, status, error, times):
    answer, busy = server.answer, [True] * times
    server.answer = lambda method, given: (
        (status, {"ok": False, "error": error})
        if method == "chat.postMessage" and busy and busy.pop()
        else answer(method, given)
    )
    one = bot()
    one.handle("events_api", mention())
    with pytest.raises(Exception, match=error):
        one.flow.work()
    one.flow.work()
    assert buttons(server.to_owner()[-1]).keys() == {"send", "edit", "drop"}
    assert "no buttons" not in str(server.calls)


def test_SS_2_nobody_has_to_press_again(bot, server, monkeypatch):
    """What did not get through is tried again every minute, for as long as it runs."""
    monkeypatch.setattr(slack, "ROUND", 0.02)
    one, keys = ready(bot, server)
    looks, stop = [], threading.Event()
    monkeypatch.setattr(one.flow, "work", lambda: looks.append(1))
    answer, busy = server.answer, [True] * 3  # Slack's own library tries three times before it gives up
    server.answer = lambda method, given: (
        (429, {"ok": False, "error": "ratelimited"})
        if method == "chat.postMessage" and given["channel"] == "C1" and busy and busy.pop()
        else answer(method, given)
    )
    running = threading.Thread(target=one.work_forever, args=(stop,))
    running.start()
    try:
        one.handle("interactive", press("send", keys["send"]))
        until(lambda: server.messages and len(looks) > 3)
        tries = [method for method, given in server.calls if method == "chat.postMessage" and given["channel"] == "C1"]
        assert len(tries) == 4 and len(server.messages) == 1
    finally:
        stop.set()
        one.wake.set()
        running.join()


def test_SS_2_a_line_that_breaks_is_not_a_refusal(bot, server):
    answer, cut = server.answer, [True]
    server.answer = lambda method, given: (
        (0, None) if method == "chat.postMessage" and cut and cut.pop() else answer(method, given)
    )
    one = bot(says())
    one.handle("events_api", mention())
    with pytest.raises(Exception):  # noqa: B017
        one.flow.work()
    one.flow.work()
    assert "nothing I can show" in on_card(server.to_owner()[-1]) and "no buttons" not in str(server.calls)


def test_SS_2_what_cannot_be_shown_at_all_holds_up_nothing(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("send", keys["send"]))
    answer, open_again = server.answer, []

    def closed(method, given):
        if given.get("channel") == "U1" and method == "chat.postMessage" and "poison" in str(given) and not open_again:
            return 200, {"ok": False, "error": "msg_too_long"}
        return answer(method, given)

    server.answer = closed
    one.handle("events_api", mention("<@B1> poison?", "Ev2"))
    one.handle("events_api", mention("<@B1> and the other page?", "Ev3"))
    stop = threading.Event()
    one.wake.wait = lambda _: stop.set()
    one.work_forever(stop)
    assert len(server.messages) == 1 and "the other page" in on_card(server.to_owner()[-1])
    open_again.append(True)
    one.flow.work()
    assert "poison" in on_card(server.to_owner()[-1])


def test_SS_3_a_second_press_is_not_told_that_nothing_went_out(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("send", keys["send"]))
    one.handle("interactive", press("send", keys["send"]))
    one.flow.deliver()
    one.handle("interactive", press("send", keys["send"]))
    one.handle("interactive", press("drop", keys["drop"]))
    first, second, third, dropped = answers(server)
    assert first == "On its way."
    assert second == "You approved this already. It is on its way."
    assert third == "You approved this already. It is in the thread, once."
    assert dropped == "Not dropped: you approved it already."
    one.flow.deliver()
    assert len(server.messages) == 1


def test_SS_3_a_press_after_a_refusal_hears_of_it(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("send", keys["send"]))
    server.mode = "error"
    one.flow.deliver()
    one.handle("interactive", press("send", keys["send"]))
    assert answers(server)[-1] == "You approved this already. But Slack refused it, so it did not go out."


def test_SS_3_a_press_after_a_broken_line_hears_that_nobody_knows(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("send", keys["send"]))
    server.mode = "cut"
    one.flow.deliver()
    one.handle("interactive", press("send", keys["send"]))
    assert "could not tell whether it arrived" in answers(server)[-1]
    one.flow.deliver()
    assert len(server.messages) == 1


@pytest.mark.parametrize("quicker", ["send", "drop", "edit"])
def test_SS_3_two_presses_at_the_same_moment(bot, server, monkeypatch, quicker):
    """The second gets in between the look and the decision of the first, as it does on two threads."""
    one, _ = ready(bot, server)
    draft = one.flow.store.draft(one.flow.draft_id("Ev1"))
    key, close, edit = (draft.id, draft.digest, "U1"), one.flow.store.close, one.flow.store.edit
    truth = {"send": Press.ALREADY, "drop": Press.DROPPED, "edit": Press.CHANGED}[quicker]

    def put_back() -> None:
        one.flow.store.close, one.flow.store.edit = close, edit

    def beaten(then):
        def late(*args):
            put_back()
            {"send": one.flow.approve, "drop": one.flow.drop, "edit": lambda *k: one.flow.edit(*k, "New.")}[quicker](
                *key
            )
            return then(*args)

        return late

    for name, then in (("close", close), ("edit", edit)):
        monkeypatch.setattr(one.flow.store, name, beaten(then))
        said = one.flow.edit(*key, "Mine.")[0] if name == "edit" else one.flow.approve(*key)[0]
        assert said is truth
        put_back()
    monkeypatch.setattr(one.flow.store, "close", beaten(close))
    assert one.flow.drop(*key) is truth
    one.flow.deliver()
    assert len(server.messages) == (quicker == "send")


def test_SS_3_a_press_while_the_code_is_compared(bot, server, monkeypatch):
    """Comparing takes a moment, and then the draft may be closed already."""
    one, _ = ready(bot, server)
    draft = one.flow.store.draft(one.flow.draft_id("Ev1"))
    key = (draft.id, draft.digest, "U1")
    monkeypatch.setattr("backread.flow.gone", lambda _: one.flow.drop(*key) or ["a.py:1"])
    assert one.flow.approve(*key)[0] is Press.DROPPED


@pytest.mark.parametrize(("late", "does"), [("edit", "edit"), ("drop", "close")])
def test_SS_3_another_press_was_a_moment_quicker(make, monkeypatch, late, does):
    """Between looking at the draft and closing it. What the draft is now is what the person hears."""
    flow, other = make(), make()  # two connections, as two processes have
    flow.take("Ev1", "Why?", {"channel": "C1", "thread": "17.1"})
    flow.work()
    draft = flow.store.draft(flow.draft_id("Ev1"))
    key, real = (draft.id, draft.digest, "chi"), getattr(flow.store, does)

    def slower(*args, **more):
        assert other.approve(*key)[0] is Press.QUEUED
        return real(*args, **more)

    monkeypatch.setattr(flow.store, does, slower)
    heard = flow.edit(*key, "Mine.")[0] if late == "edit" else flow.drop(*key)
    assert heard is Press.ALREADY
    flow.deliver()
    assert [one["text"] for one in flow.channel.sent()] == [draft.text]


def test_SS_3_code_that_is_gone_is_named_and_a_closed_draft_is_not_edited(bot, server, shop):
    one, keys = ready(bot, server)
    (shop.root / "db/schema.ini").unlink()
    shop.commit("gone")
    one.handle("interactive", press("send", keys["send"]))
    assert "No longer there: db/schema.ini:2" in on_card(server.to_owner()[-1])
    one.handle("interactive", press("edit", keys["edit"]))
    assert answers(server)[-1] == "Not opened: the code has changed since this was written."
    assert not [method for method, _ in server.calls if method == "views.open"]


@pytest.mark.parametrize("meanwhile", ["send", "drop"])
def test_SS_3_an_edit_that_came_too_late_is_given_back(bot, server, meanwhile):
    one, keys = ready(bot, server)
    one.handle("interactive", press("edit", keys["edit"]))
    one.handle("interactive", press(meanwhile, keys[meanwhile]))
    one.handle("interactive", saved(form(server), "What I wanted to say."))
    said = server.to_owner()[-1]["text"]
    assert said.startswith("Your edit was not used") and "What I wanted to say." in said
    one.handle("interactive", saved(form(server), f"With {SECRET}."))
    assert SECRET not in str(server.calls) and "With [redacted]." in server.to_owner()[-1]["text"]
    one.handle("interactive", saved(form(server), "From a stranger.", user="U7"))
    assert "stranger" not in str(server.calls)


def test_SS_3_a_choice_is_acknowledged(bot, server, report, shop):
    from datetime import UTC, datetime

    two = tuple(Candidate(n, n, "/w", datetime(2026, 3, 4, tzinfo=UTC), 0.5, (), "why") for n in ("s1", "s2"))
    one = bot()
    one.flow.look = lambda question, session: Looked(options=two) if session is None else Looked(report, str(shop.root))
    one.handle("events_api", mention())
    one.flow.work()
    choose = lambda session, user="U1": one.handle(  # noqa: E731
        "interactive", press("choose", json.dumps({"event": "Ev1", "session": session}), user)
    )
    choose("s1", "U7")
    assert answers(server)[-1] == "Nothing changed: only the owner can do that."
    choose("s1")
    assert answers(server)[-1] == "Looking, with this session."
    choose("s2")
    assert answers(server)[-1] == "Nothing changed: this was already decided."
    one.handle("events_api", mention(event_id="Ev2"))
    one.flow.work()
    one.handle("interactive", press("choose", json.dumps({"event": "Ev2", "session": ""})))
    assert answers(server)[-1] == "Looking, without a past session."


def test_SS_3_a_long_question_leaves_room_for_why_there_is_no_draft(bot, server):
    one = bot(says())
    one.handle("events_api", mention("<@B1> why? " + "at frame 7 " * 600))
    one.flow.work()
    assert "found nothing I can show evidence for" in on_card(server.to_owner()[-1])


@pytest.fixture
def terminal(play, shop, desk, tmp_path, monkeypatch):
    """`backread draft` in shop, with these answers at the prompts. Returns its exit code."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("BACKREAD_HOME", str(home))
    shop.commit("start", app_py="retries = 5\n")
    desk.root.mkdir()
    monkeypatch.chdir(shop.root)

    def run(*typed: str) -> int:
        proof = [{"entry": "E1", "quote": "retries = 5"}]
        play.will(
            ("read_file", {"path": "app.py"}), findings=[{"text": "It tries five times", "evidence": proof}],
            sentences=[{"text": "It retries five times.", "facts": ["F1"]}],
        )  # fmt: skip
        left = iter(typed)
        monkeypatch.setattr("builtins.input", lambda prompt="": next(left))
        return main(["draft", "how often does it retry?", "--root", str(desk.root)])

    run.file = home / "thread.jsonl"
    return run


def test_SS_4_sent_is_said_only_when_it_is(terminal, capsys):
    terminal.file.mkdir()  # so nothing can be written there, whoever runs this
    assert terminal("s") == 1
    said = capsys.readouterr().out
    assert "Saved in" not in said and "did not go out" in said and "directory" in said
    terminal.file.rmdir()
    assert terminal("s") == 0
    assert "Saved in" in capsys.readouterr().out
    assert len(terminal.file.read_text().splitlines()) == 1


def test_SS_4_a_broken_line_is_left_alone(terminal, capsys):
    terminal.file.write_text('{"key": "half a li')
    assert terminal("s") == 0
    first, second = terminal.file.read_text().splitlines()
    assert json.loads(first)["cut short"] == '{"key": "half a li'
    assert json.loads(second)["text"].startswith("It retries five times.")
    assert terminal("s") == 0


def test_SS_4_an_unsettled_reply_does_not_keep_anyone_from_asking(terminal, capsys, make, monkeypatch):
    from backread.terminal import Terminal

    def dies(*_):
        raise TimeoutError("the disk did not answer")

    with monkeypatch.context() as slow:
        slow.setattr(Terminal, "post", dies)
        assert terminal("s") == 1
        said = capsys.readouterr().out
        assert "Saved in" not in said and "I could not tell whether it was written" in said
        slow.setattr(Terminal, "find", dies)
        assert terminal("d") == 0
        assert "An earlier reply could not be settled" in capsys.readouterr().err
        assert terminal("s") == 1  # and again at the end, which is no reason to break off without a word
        assert "could not tell" in capsys.readouterr().out
    assert terminal("d") == 0  # now it is looked for, not there, and written
    assert len(terminal.file.read_text().splitlines()) == 2


@pytest.mark.parametrize("odd", ["[1, 2]", "{}", "7", "\x00\x01"])
def test_SS_4_a_strange_line_is_not_a_reply(tmp_path, odd):
    from backread.terminal import Terminal

    file = tmp_path / "thread.jsonl"
    file.write_text(f'{odd}\n{{"key": "k"}}\n')
    assert Terminal(file).find({}, "k") == "k" and Terminal(file).find({}, "other") is None


def test_SS_4_a_reply_never_joins_a_line_that_was_cut_short(tmp_path):
    from backread.terminal import Terminal

    file = tmp_path / "thread.jsonl"
    file.write_text('{"key": "half a li')
    for key in ("one", "two"):
        Terminal(file).post({}, "Yes: 好", key)
    assert [Terminal(file).find({}, key) for key in ("one", "two")] == ["one", "two"]
    assert file.read_text().count("\n") == 3 and file.read_text().count("好") == 2  # and a person can read it


def test_SS_5_it_shows_who_asked_and_leads_back(bot, server):
    answer = server.answer
    link = "https://invented.slack.com/archives/C1/p171"

    def linked(method, given):
        if method == "chat.getPermalink":
            right = (given["channel"], given["message_ts"]) == ("C1", "17.1")
            return 200, {"ok": True, "permalink": link} if right else {"ok": False}
        return answer(method, given)

    server.answer = linked
    ready(bot, server)
    for message in server.to_owner():
        shown = json.dumps(blocks(message))
        assert "<@U7>" in shown and "<#C1>" in shown and link in shown
    one = bot(says())
    one.handle("events_api", mention(event_id="Ev2"))
    one.flow.work()
    shown = json.dumps(blocks(server.to_owner()[-1]))
    assert "<@U7>" in shown and link in shown
    server.answer = lambda method, given: (0, None) if method == "chat.getPermalink" else answer(method, given)
    one.handle("events_api", mention(event_id="Ev3"))
    one.flow.work()
    server.answer = lambda method, given: (
        (200, {"ok": False, "error": "message_not_found"}) if method == "chat.getPermalink" else answer(method, given)
    )
    one.handle("events_api", mention(event_id="Ev4", ts="17.9", thread_ts="17.1"))
    one.flow.work()
    assert server.calls[-2][1]["message_ts"] == "17.9"  # to the mention, not to where the thread began
    assert "<@U7>" in json.dumps(blocks(server.to_owner()[-1]))


def test_SS_5_what_was_kept_before_this_has_no_name(bot, server):
    one = bot()
    one.flow.take("old", "why is the locker page slow?", {"channel": "C1", "thread": "17.1"})
    one.flow.work()
    assert "<#C1>" in json.dumps(blocks(server.to_owner()[-1]))


SECRET = "ghp_" + "a1B2" * 9


def test_SS_6_a_secret_in_an_edit_is_masked_and_shown_again(bot, server, tmp_path):
    one, keys = ready(bot, server)
    one.handle("interactive", press("edit", keys["edit"]))
    one.handle("interactive", saved(form(server), f"Use {SECRET} for now."))
    card = server.to_owner()[-1]
    assert SECRET not in str(server.calls) and "looked like a secret" in json.dumps(blocks(card))
    assert "Use [redacted] for now." in on_card(card)
    one.handle("interactive", press("edit", buttons(card)["edit"]))
    one.handle("interactive", saved(form(server)))
    card = server.to_owner()[-1]
    assert MASKED not in on_card(card)  # this one had nothing to mask
    assert SECRET.encode() not in (tmp_path / "flow.db").read_bytes()
    one.handle("interactive", press("send", buttons(card)["send"]))
    one.flow.deliver()
    assert server.messages[0]["text"] == "Use [redacted] for now."


def test_SS_6_an_empty_edit_changes_nothing(bot, server, terminal, capsys):
    one, keys = ready(bot, server)
    one.handle("interactive", press("edit", keys["edit"]))
    one.handle("interactive", saved(form(server), " "))
    assert "Your edit was not used: it was empty" in server.to_owner()[-1]["text"]
    one.handle("interactive", press("send", keys["send"]))
    one.flow.deliver()
    assert len(server.messages) == 1 and one.flow.store.outbox(Sending.SENT)
    assert terminal("e", "  ", "s") == 0
    assert "it was empty" in capsys.readouterr().out
    assert "It retries five times." in terminal.file.read_text()


@pytest.mark.parametrize(
    "extra",
    [
        "See evil.example/x for it.",
        "Ask at evil-site.com about it.",
        "Write to help@evil.example now.",
        "See HTTPS://a.b",
        "去evil.com看看。",
        "See ftp://evil/x now.",
        "See 6.6.6.6:80/evil now.",
        "See evil.page/x or evil.de:80 now.",
        "See https://asked.example/evil now.",
    ],
)
def test_SS_6_no_address_without_evidence(make, extra):
    flow = make(says(("The index is there now.", ["F1"]), (extra, ["F1"])))
    flow.take("Ev1", "why? see https://asked.example/evil", {"channel": "C1", "thread": "1"})
    flow.work()
    [draft] = flow.channel.shown
    assert "1 sentence with an address that is not in what I looked at" in draft.note
    assert "The index is there now." in draft.text and "evil" not in draft.text and "a.b" not in draft.text


@pytest.mark.parametrize(
    "fine",
    [
        "It is in db/schema.ini now.",
        "Node.js reads schema.ini at v1.2.",
        "Ask Sam, e.g. today.",
        "It moved to pkg/my.shop/a.py.",
        "ASP.NET calls logger.info from System.IO.Path.",
        "It runs on Python 3.11/3.12, at 2.5/s.",
        "It is in conf.d/nginx.conf, package.json/yarn.lock and a.py/b.py.",
        "The class is com.example.shop.Order.",
        "文件在db/schema.ini里。",
    ],
)
def test_SS_6_file_names_are_not_addresses(make, fine):
    flow = make(says((fine, ["F1"])))
    flow.take("Ev1", "why?", {"channel": "C1", "thread": "1"})
    flow.work()
    assert fine in flow.channel.shown[0].text


def test_SS_6_an_address_from_the_evidence_may_stay():
    page = "https://wiki.example/pool?id=7"
    assert not _unknown(f"It is at {page}.", f"# see {page}, or")
    assert _unknown("It is at evil.com now.", "or evil.com.example") and not _unknown(
        "去https://a.example/x看", "https://a.example/x"
    )
    assert (
        _unknown("It is at evil.com now.", "notevil.com")
        and _unknown("It is at t.co now.", "cart.config")
        and not _unknown("Ask sam@a.example.", "by sam@a.example")
    )


def test_SS_6_a_place_that_was_looked_at_is_not_an_address(report):
    entries = {name: replace(e, args={"path": "shop.app/schema.ini"}) for name, e in report.entries.items()}
    fine = says(("It is in shop.app/schema.ini now.", ["F1"]))
    draft = write_draft(fine, replace(report, entries=entries), draft_id="d", destination={}, repo="", now=NOON)
    assert draft.text.startswith("It is in shop.app/schema.ini now.")


def test_SS_1_what_could_not_be_checked_carries_no_draft(report):
    changed, unclear = report.claims
    unclear = replace(unclear, evidence=changed.evidence)  # even if somebody hangs evidence on it
    only = says(("The supplier may have been down.", ["F2"]))
    assert (
        write_draft(only, replace(report, claims=(changed, unclear)), draft_id="d", destination={}, repo="", now=NOON)
        is None
    )


def test_SS_6_when_nothing_is_left_it_says_why(make):
    flow = make(says(("See https://evil.example/x.", ["F1"]), ("And evil.com.", ["F1"])))
    flow.take("Ev1", "why?", {"channel": "C1", "thread": "1"})
    flow.work()
    [said] = flow.channel.told
    assert "2 sentences with an address" in said and "found nothing" not in said and "evil" not in said


def test_SS_3_a_draft_that_is_closed_says_how(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("drop", keys["drop"]))
    one.handle("interactive", press("send", keys["send"]))
    assert answers(server)[-1] == "Not sent: you dropped this draft."
    assert one.flow.store.draft(one.flow.draft_id("Ev1")).state is DraftState.DROPPED


from datetime import UTC, datetime  # noqa: E402

NOON = datetime(2026, 12, 24, 12, tzinfo=UTC)


def test_SS_1_the_card_and_the_form_word_for_word(bot, server):
    one, keys = ready(bot, server)
    card = server.to_owner()[-1]
    draft = one.flow.store.draft(json.loads(keys["send"])["id"])
    assert (card["text"], card["unfurl_links"], card["unfurl_media"]) == (f"Draft reply: {draft.text}", False, False)
    key = {"id": draft.id, "digest": draft.digest}
    assert words(card) == [
        ("header", "Draft reply, version 1"),
        ("context", "<@U7> asked in <#C1>"),
        ("section", "They asked: why is the locker page slow?"),
        ("section", draft.text),
        ("divider",),
        ("section", "What it rests on:\ndb/schema.ini:2: index lockers site_id"),
        ("section", "What became of its conclusions:\n   changed since: No index on site_id\n"
                    "   could not be checked: The supplier was down"),
        ("context", "Goes to the thread in <#C1>, as this app."),
        ("actions", ("Send", "send", "primary"), ("Edit", "edit", None), ("Drop", "drop", None)),
    ]  # fmt: skip
    assert {json.loads(value) == key for value in keys.values()} == {True}
    assert not any(b["text"].get("emoji") for b in blocks(card) if b["type"] == "section")  # ":x:" stays as it is
    one.handle("interactive", press("edit", keys["edit"]))
    view = form(server)
    assert (view["title"]["text"], view["submit"]["text"], json.loads(view["private_metadata"])) == (
        "Edit the reply", "Save", key)  # fmt: skip
    [box] = view["blocks"]
    assert (box["label"]["text"], box["optional"]) == ("Saving does not send it", True)
    assert box["element"]["initial_value"] == draft.text


def test_SS_1_a_long_one_says_that_it_goes_on(bot, server):
    one, keys = ready(bot, server, LONG)
    one.handle("interactive", press("edit", keys["edit"]))
    assert [box["label"]["text"] for box in form(server)["blocks"]] == ["Saving does not send it", "It goes on here"]


def test_SS_5_slacks_own_notation_is_read_as_a_person_sees_it():
    people = {"U7": "person 1"}
    for text, seen in {
        "<@U7> and <@U8>": "@person 1 and @someone",
        "<#C1|ops> and <#C2>": "#ops and #channel",
        "<!here> <!subteam^S1|@crew> <!subteam^S2> <!date^1700000000^{date}|Nov 14>": "@here @crew @subteam Nov 14",
        "<https://a.example/x> <https://a.example/x|https://a.example/x>": "https://a.example/x https://a.example/x",
        "<https://a.example/x|the page>": "the page (https://a.example/x)",
        "a &lt;b&gt; &amp;amp; c": "a <b> &amp; c",
    }.items():
        assert slack._readable(text, people) == seen
