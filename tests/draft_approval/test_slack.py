"""The Slack side, against a small stand-in for Slack's web API on this machine."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest

pytest.importorskip("slack_sdk")

from approval_tools import GOOD, says
from slack_tools import beside, buttons, mention, press

from backread.flow import Looked
from backread.model import Candidate
from backread.slack import Listener
from backread.store import DraftState, Sending, Stage


def ready(bot, server, ask=GOOD, **more) -> tuple[Listener, dict[str, str]]:
    one = bot(ask, **more)
    one.handle("events_api", mention())
    one.flow.work()
    return one, buttons(server.to_owner()[-1])


def test_slack_from_mention_to_one_reply(bot, server):
    one, keys = ready(bot, server)
    assert server.messages == []
    one.handle("interactive", press("send", keys["send"]))
    one.flow.deliver()
    [reply] = server.messages
    assert reply["text"].startswith("The index is there now")
    sent = next(g for m, g in server.calls if m == "chat.postMessage" and g["channel"] == "C1")
    assert sent["thread_ts"] == "17.1"


def test_slack_DA_3_someone_else_pressing_sends_nothing(bot, server):
    one, keys = ready(bot, server)
    for action in ("send", "edit", "drop"):
        one.handle("interactive", press(action, keys[action], user="U7"))
    one.flow.deliver()
    assert server.messages == []
    assert not [m for m, _ in server.calls if m == "views.open"]


def test_slack_DA_5_the_same_event_again_is_ignored(bot, server):
    for _ in range(3):
        one = bot()
        one.handle("events_api", mention())
        one.flow.work()
    assert len(server.to_owner()) == 1


@pytest.mark.parametrize("more", [{"bot_id": "B1"}, {"subtype": "message_changed"}, {"text": "<@B1>  "}])
def test_slack_DA_5_bots_changes_and_empty_mentions_start_nothing(bot, server, more):
    one = bot()
    one.handle("events_api", mention(**more))
    one.flow.work()
    assert server.calls == []


@pytest.mark.parametrize("mode", ["cut", "500"])
def test_slack_DA_6_a_reply_that_arrived_without_an_answer_is_found_again(bot, server, mode):
    one, keys = ready(bot, server)
    one.handle("interactive", press("send", keys["send"]))
    server.mode = mode
    one.flow.deliver()
    assert one.flow.store.outbox(Sending.UNKNOWN)
    server.mode = "ok"
    later = bot()
    later.flow.deliver()
    assert len(server.messages) == 1
    assert later.flow.store.outbox(Sending.SENT)[0].receipt == "18.0"


def test_slack_DA_6_too_many_requests_is_tried_again_and_a_clear_no_is_not(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("send", keys["send"]))
    server.mode = "busy"
    one.flow.deliver()
    assert len(server.messages) == 1

    one.handle("events_api", mention(event_id="Ev2"))
    one.flow.work()
    one.handle("interactive", press("send", buttons(server.to_owner()[-1])["send"]))
    server.mode = "error"
    one.flow.deliver()
    assert one.flow.store.outbox(Sending.REFUSED)[0].problem == "is_archived"
    said = json.dumps(server.to_owner()[-1])
    assert "The reply did not go out. It was refused: is_archived" in said and "They asked: why is the" in said


def test_slack_DA_8_text_cannot_ping_anyone_or_open_a_preview(bot, server):
    loud = says(("Hi <!channel> <@U9>, the index is there.", ["F1"]))
    one, keys = ready(bot, server, loud)
    one.handle("interactive", press("send", keys["send"]))
    one.flow.deliver()
    assert "&lt;!channel&gt; &lt;@U9&gt;" in server.messages[0]["text"]
    for method, given in server.calls:
        if method == "chat.postMessage":
            assert str(given["unfurl_links"]).lower() in ("false", "0")
            assert str(given["unfurl_media"]).lower() in ("false", "0")


def test_slack_edit_makes_a_new_version_and_the_old_button_stops_working(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("edit", keys["edit"]))
    view = next(given["view"] for method, given in server.calls if method == "views.open")
    view = json.loads(view) if isinstance(view, str) else view
    view["state"] = {"values": {"text": {"text": {"value": "Fixed in April."}}}}
    one.handle("interactive", {"type": "view_submission", "user": {"id": "U1"}, "view": view})
    one.handle("interactive", press("send", keys["send"]))
    one.flow.deliver()
    assert server.messages == []
    one.handle("interactive", press("send", buttons(server.to_owner()[-1])["send"]))
    one.flow.deliver()
    assert [m["text"] for m in server.messages] == ["Fixed in April."]


def test_slack_is_told_received_after_storing_but_before_a_slow_press(bot, server):
    one = bot()
    seen = []
    one.handle("events_api", mention(), lambda: seen.append(len(one.flow.store.events(Stage.NEW))))
    one.flow.work()
    keys = buttons(server.to_owner()[-1])
    draft_id = one.flow.draft_id("Ev1")
    one.handle("interactive", press("send", keys["send"]), lambda: seen.append(one.flow.store.draft(draft_id).state))
    assert seen == [1, DraftState.WAITING]


def test_slack_drop_closes_the_draft(bot, server):
    one, keys = ready(bot, server)
    one.handle("interactive", press("drop", keys["drop"]))
    one.handle("interactive", press("send", keys["send"]))
    one.flow.deliver()
    assert server.messages == []
    assert one.flow.store.draft(one.flow.draft_id("Ev1")).state is DraftState.DROPPED


# After "I found no past session"


def near(name: str) -> Candidate:
    day = datetime(2026, 3, 4, tzinfo=UTC)
    return Candidate(name, f"about {name} <!channel>", "/work", day, 0.5, (), "closest by its words")


@pytest.fixture
def none_found(bot, report, shop):
    """Listeners whose look finds no session but two close ones. `looks` holds the sessions it was asked to use."""
    looks: list[str | None] = []

    def one(ask=GOOD, drafts=True) -> Listener:
        def look(question, session):
            looks.append(session)
            if session:
                return Looked(report, str(shop.root))
            found = Looked(report, str(shop.root)) if drafts else Looked(aside="I was not told which repository.")
            return replace(found, near=(near("s1"), near("s2")))

        listener = bot(ask)
        listener.flow.look = look
        return listener

    one.looks = looks
    return one


def offers(server) -> list[dict]:
    return [message for message in server.to_owner() if beside(message)]


def answers(server) -> list[str]:
    return [given["text"] for method, given in server.calls if method == "chat.postEphemeral"]


def use(server, name: str, user="U1") -> dict:
    """A press on the button beside that session, in the newest message that has one."""
    [(action, value)] = [button for text, button in beside(offers(server)[-1]).items() if f"about {name}" in text]
    return press(action, value, user)


@pytest.mark.parametrize("drafts", [True, False])
def test_slack_CL_1_the_closest_can_be_used_with_one_press(none_found, server, drafts):
    ready(none_found, server, drafts=drafts)
    [offer] = offers(server)
    assert [text.splitlines()[0] for text in beside(offer)] == [
        "2026-03-04  about s1 <!channel>", "2026-03-04  about s2 <!channel>",
    ]  # fmt: skip
    later = none_found()  # the buttons outlive the process that showed them
    later.handle("interactive", use(server, "s2"))
    assert later.wake.is_set()
    assert answers(server)[-1].startswith("Looking again")
    later.flow.work()
    assert none_found.looks == [None, "s2"]
    later.handle("interactive", press("send", buttons(server.to_owner()[-1])["send"]))
    later.flow.deliver()
    assert len(server.messages) == 1


def test_slack_CL_1_without_anything_close_there_is_nothing_to_press(bot, server):
    ready(bot, server)
    assert offers(server) == []


def test_slack_CL_2_send_on_the_earlier_draft_sends_nothing(none_found, server):
    one, keys = ready(none_found, server)
    one.handle("interactive", use(server, "s1"))
    one.handle("interactive", press("send", keys["send"]))
    one.flow.ask = says(("With the old session: the index is there.", ["F1"]))
    one.flow.work()
    one.handle("interactive", press("send", keys["send"]))
    one.flow.deliver()
    assert server.messages == []
    assert [text.split(":")[0] for text in answers(server)] == [
        "Looking again, with this session. A draft made without it can no longer be sent.", "Not sent", "Not sent",
    ]  # fmt: skip
    one.handle("interactive", press("send", buttons(server.to_owner()[-1])["send"]))
    one.flow.deliver()
    [reply] = server.messages
    assert reply["text"].startswith("With the old session")


def test_slack_CL_3_after_send_it_is_too_late_and_says_so(none_found, server):
    one, keys = ready(none_found, server)
    one.handle("interactive", press("send", keys["send"]))
    one.wake.clear()
    one.handle("interactive", use(server, "s1"))
    one.flow.deliver()
    one.handle("interactive", use(server, "s1"))
    assert not one.wake.is_set()
    one.flow.work()
    assert answers(server)[-2:] == ["Nothing changed: a reply to this is already approved."] * 2
    assert none_found.looks == [None]
    assert len(server.messages) == 1


def test_slack_CL_4_only_the_owner_and_only_what_was_offered(none_found, server):
    one, _ = ready(none_found, server)
    before = one.flow.store.draft(one.flow.draft_id("Ev1"))
    one.wake.clear()
    one.handle("interactive", use(server, "s1", user="U7"))
    one.handle("interactive", press("instead", json.dumps({"event": "Ev1", "session": "s9"})))
    assert [text.split(":")[0] for text in answers(server)] == ["Nothing changed"] * 2
    assert not one.wake.is_set()
    one.flow.work()
    assert none_found.looks == [None]
    assert one.flow.store.draft(before.id) == before


def test_slack_CL_4_a_second_press_while_it_is_looking_changes_nothing(none_found, server):
    one, _ = ready(none_found, server)
    one.handle("interactive", use(server, "s1"))
    one.handle("interactive", use(server, "s2"))
    assert answers(server)[-1].startswith("Nothing changed: I am still looking")
    one.flow.work()
    assert none_found.looks == [None, "s1"]


def test_slack_CL_5_it_says_they_were_not_picked_even_under_a_long_question(none_found, server):
    one = none_found()
    one.handle("events_api", mention(text="<@B1> " + "why is the locker page slow? " * 200))
    one.flow.work()
    [offer] = offers(server)
    assert "I think no past session answers this" in json.dumps(offer["blocks"])
    assert "I think no past session answers this" in offer["text"]
    one.handle("interactive", use(server, "s1"))
    one.flow.work()
    [left] = beside(offers(server)[-1])
    assert "about s2" in left
    assert "In case that was the wrong past session" in json.dumps(offers(server)[-1]["blocks"])
