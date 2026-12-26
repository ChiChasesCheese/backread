"""One test or more per requirement in changes/003-draft-approval/specs/draft-approval/spec.md."""

from __future__ import annotations

import json
import re
import signal
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from approval_tools import THREAD, run_and_kill, says

from backread import flow as flow_module
from backread.cli import main
from backread.draft import SCHEMA, SYSTEM, write_draft
from backread.flow import Flow, Looked, NotAccepted, Press
from backread.model import Candidate
from backread.store import Draft, DraftState, Sending, Source, Stage
from backread.terminal import Terminal


def drafted(flow: Flow, event: str = "Ev1"):
    flow.take(event, "Why is the locker page slow?", THREAD)
    flow.work()
    return flow.store.draft(flow.draft_id(event))


def test_DA_1_nothing_goes_out_without_a_yes(make):
    drafted(make())
    for _ in range(3):
        flow = make()
        flow.work()
        flow.deliver()
    assert flow.channel.sent() == []


def test_DA_1_the_owner_sees_text_place_and_quotes(make, capsys):
    draft = drafted(make())
    Terminal(Path("thread.jsonl")).show(draft)
    shown = capsys.readouterr().out
    assert draft.text in shown
    assert "thread.jsonl" in shown
    assert "db/schema.ini:2: index lockers site_id" in shown


def test_DA_2_a_yes_to_an_old_version_sends_nothing(make):
    flow = make()
    first = drafted(flow)
    _, second = flow.edit(first.id, first.digest, "chi", "Fixed in April.")
    press, now = flow.approve(first.id, first.digest, "chi")
    flow.deliver()
    assert (press, now) == (Press.CHANGED, second)
    assert flow.channel.sent() == []
    assert flow.approve(second.id, second.digest, "chi")[0] is Press.QUEUED
    flow.deliver()
    assert [m["text"] for m in flow.channel.sent()] == ["Fixed in April."]
    assert flow.channel.sent()[0]["to"] == THREAD


def test_DA_2_the_place_is_part_of_what_is_approved(make):
    draft = drafted(make())
    assert replace(draft, destination={"channel": "C2", "thread": "17.1"}).digest != draft.digest


@pytest.mark.parametrize("action", ["approve", "edit", "drop"])
def test_DA_3_only_the_owner_decides(make, action):
    flow = make()
    draft = drafted(flow)
    more = ("Mine now.",) if action == "edit" else ()
    answer = getattr(flow, action)(draft.id, draft.digest, "mallory", *more)
    flow.deliver()
    assert (answer if action == "drop" else answer[0]) is Press.NOT_OWNER
    assert flow.store.draft(draft.id) == draft
    assert flow.channel.sent() == []


def test_DA_4_a_sentence_without_a_fact_is_left_out(make):
    draft = drafted(
        make(says(("The index is there now.", ["F1"]), ("It should be fixed soon.", []), ("Ask Bo.", ["F9"])))
    )
    assert draft.text.startswith("The index is there now.\n\nBased on db/schema.ini:2. Checked against ")


def test_DA_4_what_could_not_be_checked_is_marked_by_code(make):
    draft = drafted(make(says(("The index is there now.", ["F1"]), ("The supplier is down.", ["F2"]))))
    assert "Could not be checked: The supplier is down." in draft.text


@pytest.mark.parametrize("ask", [says(("All good!", [])), says(("The supplier is down.", ["F2"])), says()])
def test_DA_4_no_evidence_means_no_draft(make, ask):
    flow = make(ask)
    assert drafted(flow) is None
    assert "no draft" in flow.channel.told[0]


def test_DA_4_the_reply_follows_the_language_of_the_question(report):
    asked = replace(report, question="储物柜页面为什么慢？")
    ask = says(("现在已经有索引了。", ["F1"]), ("供应商当时停机。", ["F2"]))
    draft = write_draft(ask, asked, draft_id="d", destination={}, repo="r", now=datetime(2026, 12, 22, tzinfo=UTC))
    assert draft.text == (
        f"现在已经有索引了。没法核对：供应商当时停机。\n\n"
        f"依据：db/schema.ini:2。对照的是 {report.commit[:10]}，2026-12-22。"
    )


def test_DA_4_the_whole_reply_and_what_it_was_written_from(report):
    heard = []

    def ask(system, prompt, schema):
        heard.append((system, prompt, schema))
        said = (("The index is there now.", ["F1"]), ("Sam  owns\nthe table.", ["F3"]))
        return {"sentences": [{"text": text, "facts": facts} for text, facts in said]}

    asked = replace(report, question="Why is <it> slow?")
    now, where = datetime(2026, 12, 22, tzinfo=UTC), {"channel": "C1"}
    draft = write_draft(ask, asked, draft_id="d", destination=where, repo="r", now=now)
    facts = """\
F1: An old answer, no longer true: No index on site_id What was seen now: An index is there now.
F2: An old answer that could NOT be checked: The supplier was down What was seen now: Not in the code.
F3: Seen now: Sam owns the table."""
    assert heard == [(SYSTEM, f"Question:\nWhy is ‹it› slow?\n\nFacts:\n{facts}", SCHEMA)]
    based = f"Based on db/schema.ini:2, db/schema.ini:3. Checked against {report.commit[:10]} on 2026-12-22."
    sources = tuple(
        Source("read_file", {"path": "db/schema.ini"}, quote, f"db/schema.ini:{line}")
        for quote, line in (("index lockers site_id", 2), ("owner Sam", 3))
    )
    text = f"The index is there now. Sam owns the table.\n\n{based}"
    assert draft == Draft("d", 1, asked.question, where, text, sources, "r", report.commit)


def test_DA_5_the_same_event_three_times_is_one_draft(make):
    looks = []
    flow = make()
    seen = flow.look
    flow.look = lambda q, s: looks.append(q) or seen(q, s)
    assert flow.take("Ev1", "q", THREAD)
    assert not flow.take("Ev1", "q", THREAD)
    flow.work()
    again = make(look=lambda q, s: looks.append(q) or seen(q, s))
    assert not again.take("Ev1", "q", THREAD)
    again.work()
    assert len(looks) == 1
    assert again.channel.shown == []


def test_DA_5_dying_while_looking_starts_over_and_makes_one_draft(make, monkeypatch):
    def die(name):
        raise KeyboardInterrupt

    flow = make()
    flow.take("Ev1", "Why?", THREAD)
    with monkeypatch.context() as dying, pytest.raises(KeyboardInterrupt):
        dying.setattr(flow_module, "step", die)
        flow.work()
    later = make()
    later.work()
    later.work()
    assert [d.version for d in later.channel.shown] == [1]


POINTS = [
    ("approve", "before the approval is kept"),
    ("approve", "before sending is marked"),
    ("approve", "before the message goes out"),
    ("approve", "before sent is marked"),
]


@pytest.mark.parametrize(("action", "point"), POINTS)
def test_DA_6_killed_at_any_point_it_is_sent_exactly_once(make, tmp_path, action, point):
    draft = drafted(make())
    killed = run_and_kill(tmp_path, action, point, draft.id)
    assert killed.returncode == -signal.SIGKILL, killed.stderr
    flow = make()
    if flow.store.draft(draft.id).state is DraftState.WAITING:  # the yes itself was lost, so it is asked for again
        assert flow.channel.sent() == []
        flow.approve(draft.id, draft.digest, "chi")
    flow.deliver()
    make().deliver()
    assert len(flow.channel.sent()) == 1
    assert flow.store.outbox(Sending.SENT)[0].key == draft.id


def test_DA_6_two_presses_send_once(make):
    flow = make()
    draft = drafted(flow)
    presses = [flow.approve(draft.id, draft.digest, "chi")[0] for _ in range(2)]
    flow.deliver()
    flow.deliver()
    assert presses == [Press.QUEUED, Press.ALREADY]
    assert len(flow.channel.sent()) == 1


@pytest.mark.parametrize("arrived", [True, False])
def test_DA_6_no_answer_means_look_first(make, arrived):
    flow = make()
    draft = drafted(flow)
    flow.approve(draft.id, draft.digest, "chi")
    real = flow.channel.post

    def cut(*args):
        if arrived:
            real(*args)
        raise TimeoutError

    flow.channel.post = cut
    flow.deliver()
    assert flow.store.outbox(Sending.UNKNOWN)
    make().deliver()
    assert len(flow.channel.sent()) == 1


def test_DA_6_a_clear_no_is_not_tried_again(make):
    flow = make()
    draft = drafted(flow)
    flow.approve(draft.id, draft.digest, "chi")

    def no(*args):
        raise NotAccepted("is_archived")

    flow.channel.post = no
    flow.deliver()
    make().deliver()
    assert flow.channel.sent() == []
    assert flow.store.outbox(Sending.REFUSED)[0].problem == "is_archived"


def test_DA_7_evidence_that_is_gone_stops_the_send(make, shop):
    draft = drafted(make())
    shop.commit("drop the index", db__schema_ini="table lockers\nowner Sam\n")
    flow = make()
    press, now = flow.approve(draft.id, draft.digest, "chi")
    flow.deliver()
    assert (press, now.note) == (Press.STALE, "No longer there: db/schema.ini:2")
    assert flow.store.draft(draft.id).state is DraftState.STALE
    assert flow.channel.sent() == []


def test_DA_7_other_changes_do_not_stop_it(make, shop):
    draft = drafted(make())
    shop.commit("more", db__schema_ini="# a new first line\ntable lockers\nindex lockers site_id\n", app_py="x = 1\n")
    assert make().approve(draft.id, draft.digest, "chi")[0] is Press.QUEUED


@pytest.mark.parametrize("link", ["https://evil.example/?q=secret", "www.evil.example/x"])
def test_DA_8_a_link_that_is_not_in_the_evidence_takes_its_sentence_with_it(make, link):
    draft = drafted(make(says(("The index is there now.", ["F1"]), (f"See {link} for more.", ["F1"]))))
    assert "evil" not in draft.text


def test_DA_9_a_yes_the_next_day_reaches_a_new_process(make):
    draft = drafted(make())
    flow = make()
    assert flow.approve(draft.id, draft.digest, "chi")[0] is Press.QUEUED
    make().deliver()
    assert len(flow.channel.sent()) == 1


@pytest.mark.parametrize("kind", ["draft", "choice", "failure"])
def test_DA_9_what_the_owner_was_not_shown_is_shown_later(make, report, shop, kind):
    """Slack may be down, or the process may die, just when the owner should be told."""
    look = {
        "draft": None,
        "choice": lambda q, s: Looked(options=(option("s1"),)),
        "failure": lambda q, s: Looked(),
    }[kind]

    def down(*args):
        raise ConnectionError

    flow = make(look=look)
    flow.channel.show = flow.channel.choose = flow.channel.tell = down
    flow.take("Ev1", "Why?", THREAD)
    with pytest.raises(ConnectionError):
        flow.work()
    later = make(look=look)
    later.work()
    later.work()
    assert len(later.channel.shown) + len(later.channel.asked) + len(later.channel.told) == 1


def option(name: str) -> Candidate:
    return Candidate(name, f"about {name}", "/work", datetime(2026, 3, 4, tzinfo=UTC), 0.5, (), "same words")


def test_the_owner_chooses_when_more_than_one_session_fits(make, report, shop):
    asked = []

    def look(question, session):
        asked.append(session)
        return Looked(report, str(shop.root)) if session else Looked(options=(option("s1"), option("s2")))

    flow = make(look=look)
    assert drafted(flow) is None
    assert flow.chosen("Ev1", "s2", "mallory") is Press.NOT_OWNER
    assert flow.chosen("Ev1", "s9", "chi") is Press.DECIDED
    assert make(look=look).chosen("Ev1", "s2", "chi") is None
    assert flow.chosen("Ev1", "s1", "chi") is Press.DECIDED
    assert [[one.session for one in options] for options in flow.channel.asked] == [["s1", "s2"]]
    flow.work()
    assert asked == [None, "s2"]
    assert flow.store.draft(flow.draft_id("Ev1"))


def test_a_failure_after_a_choice_is_told_too(make):
    def look(question, session):
        if session:
            raise FileNotFoundError("the session is gone")
        return Looked(options=(option("s1"),))

    flow = make(look=look)
    flow.take("Ev1", "Why?", THREAD)
    flow.work()
    flow.chosen("Ev1", "s1", "chi")
    flow.work()
    assert flow.channel.told == ["I could not check this: the session is gone"]


def test_a_failure_is_told_once_and_does_not_come_back(make):
    def broken(question, session):
        raise FileNotFoundError("there is no session s1")

    flow = make(look=broken)
    assert drafted(flow) is None
    flow.work()
    assert flow.channel.told == ["I could not check this: there is no session s1"]
    assert not flow.store.events(Stage.NEW)


@pytest.fixture
def command(desk, shop, play, tmp_path, monkeypatch):
    """`backread draft` with a stand-in for claude, and the keys a person would press."""
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    shop.commit("start", schema_ini="table orders\nindex orders user_id\n")
    quote = "there is no index on user_id"
    at = datetime(2026, 3, 2, tzinfo=UTC)
    desk.session("old", at, ("user", "why slow"), ("assistant", quote), cwd=str(shop.root))
    proof = [{"entry": "E1", "quote": "index orders user_id"}]
    says_now = {"claim": "C1", "now": "changed", "text": "It exists."}
    play.will(
        ("read_file", {"path": "schema.ini"}),
        claims=[says_now | {"evidence": proof, "quote": quote, "recheck": ""}],
        sentences=[{"text": "The index is there now.", "facts": ["F1"]}],
        verdicts=[{"candidate": "A", "answers": "partly", "quote": "", "reason": "maybe"}],
    )

    def run_it(*keys: str, named: bool = True) -> int:
        pressed = iter(keys)
        monkeypatch.setattr("builtins.input", lambda prompt: next(pressed))
        return main(["draft", "Why slow?", *(["--session", "old"] if named else []), "--root", str(desk.root)])

    run_it.thread = tmp_path / "home" / "thread.jsonl"
    return run_it


def test_the_whole_chain_in_a_terminal(command, capsys):
    assert command("e", "It has an index now.", "s") == 0
    [sent] = [json.loads(line) for line in command.thread.read_text().splitlines()]
    assert sent["text"] == "It has an index now."
    shown = capsys.readouterr().out
    assert "schema.ini:2: index orders user_id" in shown
    assert "Saved in" in shown


def test_choosing_in_a_terminal_asks_until_it_gets_a_number(command, desk, capsys):
    main(["index", "--root", str(desk.root)])
    assert command("s", "7", "1", "s", named=False) == 0
    shown = capsys.readouterr().out
    assert "This past session may be the one, but it is not certain:\n   1. 2026-03-02  why slow" in shown
    assert command.thread.exists()


def test_the_day_on_a_draft_is_the_day_where_the_owner_is(make, monkeypatch):
    days = set()
    with monkeypatch.context() as away:
        for n, zone in enumerate(("Etc/GMT+12", "Etc/GMT-14")):  # 26 hours apart, so never the same day
            away.setenv("TZ", zone)
            time.tzset()
            draft = drafted(make(), f"Ev{n}")
            days.add(re.search(r"on (\d{4}-\d\d-\d\d)", draft.text)[1])
    time.tzset()
    assert len(days) == 2


def test_dropping_in_a_terminal_sends_nothing(command):
    assert command("d") == 0
    assert not command.thread.exists()


# changes/008: none is not the end, in a terminal


@pytest.fixture
def none_fits(command, desk, shop, play, monkeypatch):
    """The same command, when the model turns down both past sessions. `finds`: it sees something without them."""
    at = datetime(2026, 3, 1, tzinfo=UTC)
    desk.session("other", at, ("user", "why slow, the export"), ("assistant", "A lock."), cwd=str(shop.root))
    monkeypatch.chdir(shop.root)
    monkeypatch.setattr("backread.cli._somebody", lambda: True)
    proof = [{"entry": "E1", "quote": "index orders user_id"}]
    claim = {"claim": "C1", "now": "changed", "text": "It exists.", "evidence": proof, "recheck": ""}
    prompts = []

    def run_it(*keys: str, finds: bool = True) -> int:
        play.will(
            ("read_file", {"path": "schema.ini"}),
            claims=[claim | {"quote": "there is no index on user_id"}],
            findings=[{"text": "There is an index.", "evidence": proof}] if finds else [],
            sentences=[{"text": "The index is there now.", "facts": ["F1"]}],
        )
        pressed = iter(keys)
        monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or next(pressed))
        return main(["draft", "Why slow?", "--root", str(desk.root)])

    run_it.prompts, run_it.thread = prompts, command.thread
    return run_it


def used_old_answer(play) -> bool:
    return any("<old_claims" in run["prompt"] for run in play.runs)


def number_of(title: str, shown: str) -> str:
    return re.search(rf"^   (\d)\. 2026-03-0\d  {re.escape(title)}$", shown, re.M)[1]


def test_terminal_CL_1_a_number_uses_that_session_instead(none_fits, play, capsys):
    none_fits("d")
    number = number_of("why slow", capsys.readouterr().out)
    assert not used_old_answer(play)
    assert none_fits(number, "s") == 0
    assert "a number to use" in none_fits.prompts[-1]
    shown = capsys.readouterr().out
    assert shown.index("--- draft 1,") < shown.index("--- draft 2,") < shown.index("Saved in")
    assert "In case that was the wrong past session" in shown
    assert used_old_answer(play)
    assert len(none_fits.thread.read_text().splitlines()) == 1


def test_terminal_CL_1_also_when_there_is_no_draft(none_fits, play, capsys):
    assert none_fits("", finds=False) == 1
    number = number_of("why slow", capsys.readouterr().out)
    assert none_fits("s", number, "s", finds=False) == 0
    first, _, third = none_fits.prompts[-3:]
    assert first.startswith("What now? A number") and third.startswith("[s]ave")
    assert none_fits.thread.exists()


def test_terminal_CL_1_with_nobody_to_ask_it_ends_as_before(none_fits, monkeypatch):
    monkeypatch.setattr("backread.cli._somebody", lambda: False)
    assert none_fits(finds=False) == 1
    assert none_fits.prompts == []


def test_terminal_CL_1_check_names_them_with_the_ids_to_use(none_fits, play, desk, capsys):
    none_fits("d")
    capsys.readouterr()
    assert main(["check", "Why slow?", "--root", str(desk.root)]) == 0
    shown = capsys.readouterr().out
    assert "2026-03-02  why slow  (old)" in shown and "2026-03-01  why slow, the export  (other)" in shown
    assert "--session" in shown
    assert not used_old_answer(play)
    assert main(["check", "Why slow?", "--root", str(desk.root), "--session", "old"]) == 0
    assert "The closest" not in capsys.readouterr().out
    assert used_old_answer(play)


def test_terminal_CL_4_only_a_number_from_the_list_counts(none_fits, play, capsys):
    assert none_fits("3", "12", "0", "d") == 0
    assert not used_old_answer(play)
    assert "--- draft 2," not in capsys.readouterr().out


def test_terminal_CL_5_it_says_they_were_not_picked(none_fits, desk, capsys):
    none_fits("d")
    [before, _] = capsys.readouterr().out.split("--- draft 1,")
    assert before.startswith("\nWhy slow?\nI think no past session answers this. The closest by their words, in case")
    main(["check", "Why slow?", "--root", str(desk.root)])
    shown = capsys.readouterr().out
    assert re.search(r"no past session .*\nThe closest by their words, in case that is wrong:\n   2026-", shown, re.I)
