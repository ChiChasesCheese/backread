from __future__ import annotations

import json
import sqlite3
import stat
import threading
import time
from datetime import timedelta

import pytest
from days import day

from backread import index
from backread.index import IndexBroken, connect
from backread.model import Role
from backread.sessions import UnreadableSession, read_session
from backread.text import identifiers, terms


def line(**record) -> str:
    return json.dumps(record) + "\n"


def test_reads_the_real_shape_and_skips_the_rest(tmp_path):
    base = {"sessionId": "s1", "cwd": "/w", "timestamp": "2026-09-01T09:00:00.000Z"}
    path = tmp_path / "s1.jsonl"
    path.write_text(
        line(type="queue-operation", operation="enqueue", timestamp=base["timestamp"], sessionId="s1")
        + line(type="user", message={"role": "user", "content": "real question"}, **base)
        + line(type="user", message={"role": "user", "content": "<command-name>/clear</command-name>"}, **base)
        + line(type="user", message={"role": "user", "content": "meta"}, isMeta=True, **base)
        + line(type="assistant", message={"content": [{"type": "text", "text": "side"}]}, isSidechain=True, **base)
        + line(
            type="assistant", message={"content": [{"type": "text", "text": "error"}]}, isApiErrorMessage=True, **base
        )
        + line(type="user", message={"content": "<system-reminder>secret plan</system-reminder>and this"}, **base)
        + line(type="ai-title", aiTitle="A made title", sessionId="s1")
        + '{"type": "assistant", "mess'  # cut short by a crash
    )
    session = read_session(path)
    assert [t.text.strip() for t in session.turns] == ["real question", "and this"]
    assert (session.id, session.title, session.project) == ("s1", "A made title", "/w")


def test_what_is_said_beside_a_command_counts(tmp_path):
    path = tmp_path / "s1.jsonl"
    both = [{"type": "text", "text": text} for text in ("<command-name>/clear</command-name>", "and why is it slow?")]
    path.write_text(
        line(type="user", message={"content": both}, sessionId="s1", timestamp="2026-09-01T09:00:00.000Z", cwd="/w")
    )
    assert [turn.text for turn in read_session(path).turns] == ["and why is it slow?"]


def test_an_unknown_format_is_refused(tmp_path):
    path = tmp_path / "x.jsonl"
    path.write_text("plain text\nmore text\n")
    with pytest.raises(UnreadableSession):
        read_session(path)


def test_an_empty_or_unused_file_is_not_an_error(tmp_path):
    path = tmp_path / "x.jsonl"
    path.write_text("")
    assert read_session(path) is None


def test_refresh_reads_only_what_changed_and_keeps_deleted_sessions(desk):
    first = desk.session("a", day(9, 1), ("user", "alpha outage"), ("assistant", "Disk was full."))
    desk.session("b", day(9, 2), ("user", "beta outage"), ("assistant", "Bad deploy."))
    assert desk.build().read == 2
    again = desk.build()
    assert (again.read, again.unchanged) == (0, 2)
    desk.session("a", day(9, 1), ("user", "alpha outage"), ("assistant", "Disk was full."), ("user", "and gamma?"))
    assert desk.build().read == 1
    assert desk.ask("gamma").candidates[0].session_id == "a"
    first.unlink()  # Claude Code removes old session files
    desk.build()
    assert desk.ask("alpha outage").candidates[0].session_id == "a"
    db = desk.db()
    assert db.execute("SELECT count(*) FROM words").fetchone() == db.execute("SELECT count(*) FROM passages").fetchone()


def test_a_file_that_turns_unreadable_keeps_what_was_read(desk):
    path = desk.session("a", day(9, 1), ("user", "alpha outage"), ("assistant", "Disk was full."))
    desk.build()
    path.write_text("garbage\nmore garbage\n")
    assert [one.path for one in desk.build().unreadable] == [str(path)]
    assert desk.ask("alpha outage").candidates[0].session_id == "a"
    path.unlink()
    assert desk.build().unreadable == ()
    assert desk.ask("alpha outage").candidates[0].session_id == "a"  # Claude Code deleting the file changes nothing


def test_a_file_that_could_not_be_opened_is_read_once_it_can_be(desk, monkeypatch):
    """Being allowed to read a file again changes neither its size nor its time."""
    path = desk.session("a", day(9, 1), ("user", "alpha outage"), ("assistant", "Disk was full."))
    with monkeypatch.context() as now:
        now.setattr(index, "read_session", lambda file: (_ for _ in ()).throw(PermissionError("not allowed")))
        assert [one.path for one in desk.build().unreadable] == [str(path)]
    again = desk.build()
    assert (again.read, again.unchanged, again.unreadable) == (1, 0, ())
    assert desk.ask("alpha outage").candidates[0].session_id == "a"


def test_the_index_is_private(desk):
    desk.session("a", day(9, 1), ("user", "x"))
    desk.build()
    assert stat.S_IMODE(desk.index.stat().st_mode) == 0o600


def test_terms():
    assert terms("BK-655 slot_conflict") == ["bkx655", "bk", "655", "slotxconflict", "slot", "conflict"]
    assert terms("对账失败") == ["对账", "账失", "失败"]
    assert identifiers("at 14:30 on 2026-05-01, 30s later, BK-655 in getUser failed 3 times") == {"BK-655", "getUser"}


def test_chinese_is_searchable(desk):
    desk.session("zh", day(9, 1), ("user", "对账任务昨晚失败了"), ("assistant", "原因是上游文件晚到。"))
    desk.build()
    assert desk.ask("对账为什么失败").candidates[0].session_id == "zh"


def test_every_part_of_a_record(tmp_path):
    def said(kind: str, minute: int, content: object, **more) -> str:
        return line(type=kind, message={"content": content}, timestamp=f"2026-09-01T09:{minute:02}:00Z", **more)

    path = tmp_path / "old-name.jsonl"
    parts = [
        {"type": "text", "text": "a<system-reminder>\nx</system-reminder>b"},
        "not a block",
        {"type": "image", "source": {}},
        {"type": "tool_result", "content": "as one text"},
        {
            "type": "tool_result",
            "content": [{"text": "one"}, {"type": "image"}, "odd", {"type": "text", "text": "two"}],
        },
        {"type": "tool_result"},
        {"type": "text"},
        {"type": "tool_result", "content": "the last"},
    ]
    thought = [
        {"type": "thinking", "thinking": "hm"},
        {"type": "tool_use", "input": {}},
        {"type": "text", "text": "So."},
    ]
    path.write_text(
        "\n" + line(type="mode", mode="x") + said("assistant", 5, "Hello.") + said("user", 3, parts, cwd="/first")
        + line(type="user", message="no parts") + said("user", 4, 5)
        + said("assistant", 9, thought, sessionId="s", cwd="/w")
    )  # fmt: skip
    session = read_session(path)
    assert [(t.role, t.text, t.at.minute, t.line, t.block) for t in session.turns] == [
        (Role.ASSISTANT, "Hello.", 5, 3, 0),
        (Role.USER, "a" + " " * len("<system-reminder>\nx</system-reminder>") + "b", 3, 4, 0),
        (Role.TOOL, "as one text", 3, 4, 3), (Role.TOOL, "one\n\ntwo", 3, 4, 4), (Role.TOOL, "the last", 3, 4, 7),
        (Role.ASSISTANT, "So.", 9, 7, 2),
    ]  # fmt: skip
    assert (session.started.minute, session.last_active.minute) == (3, 9)
    assert (session.id, session.title, session.project, session.path) == ("s", "a b", "/first", str(path))
    path.write_text(said("assistant", 5, "Only an\nanswer. " + "x" * 200))
    assert read_session(path).title == "Only an answer. " + "x" * 104


@pytest.mark.parametrize(
    ("good", "bad", "refused"),
    [(1, 1, False), (0, 1, True), (8, 2, False), (7, 2, True), (0, 0, False), (6, 3, True)],
)  # one line is cut short by a crash; two of ten may be odd; more than that is a format that is not known
def test_how_much_may_be_unreadable(tmp_path, good, bad, refused):
    path = tmp_path / "x.jsonl"
    at = {"timestamp": "2026-09-01T09:00:00Z"}
    odd = [
        line(type="user", message={"content": "x"}, timestamp="2026-09-01T09:00:00"),
        "[]\n",
        '{"type": "us',
    ]  # no time zone; no kind; cut short
    path.write_text(line(type="ai-title", aiTitle="t") * bool(good) + line(type="user", message={"content": "x"}, **at)
                    * (good - 1) + "".join(odd[:bad]))  # fmt: skip
    if refused:
        with pytest.raises(UnreadableSession, match=f"{bad} of {good + bad} lines"):
            read_session(path)
    else:
        assert (read_session(path) is None) is (good < 2)


@pytest.mark.parametrize("longer_first", [True, False])
def test_two_files_with_one_session_are_one(desk, longer_first):
    """Claude Code writes a new file when a session is taken up again. The one that goes on longer has it all."""
    names = ["a", "b"] if longer_first else ["b", "a"]  # they are read by name
    said = ("user", "alpha outage"), ("assistant", "Disk was full.")
    for name, minutes, turns in ((names[0], 9, (*said, ("user", "and gamma?"))), (names[1], 5, said)):
        path = desk.session(name, day(9, 1) + timedelta(minutes=minutes), *turns)
        path.write_text(path.read_text().replace(f'"sessionId": "{name}"', '"sessionId": "one"'))
    done = desk.build()
    assert (done.read, done.skipped) == ((1, 1) if longer_first else (2, 0))
    assert [one.session_id for one in desk.ask("gamma").candidates] == ["one"]
    assert desk.db().execute("SELECT count(*) FROM sessions").fetchone() == (1,)


def test_what_is_passed_over_is_counted_and_holds_nobody_up(desk):
    """By name: two that are too old, the shorter one of a pair, and one that is read after them."""
    said = ("user", "alpha outage"), ("assistant", "Disk was full.")
    desk.session("a1", day(1, 1), *said)
    desk.session("a2", day(1, 2), *said)
    for name, minutes in (("b1", 9), ("b2", 5)):
        path = desk.session(name, day(9, 1) + timedelta(minutes=minutes), *said)
        path.write_text(path.read_text().replace(f'"sessionId": "{name}"', '"sessionId": "pair"'))
    desk.session("c", day(9, 2), ("user", "gamma outage"), ("assistant", "No memory."))
    done = desk.build(now=day(10, 1), keep=timedelta(days=90))
    assert (done.read, done.unchanged, done.skipped) == (2, 0, 3)
    assert [one.session_id for one in desk.ask("gamma").candidates] == ["c"]


def test_a_damaged_index_is_told_from_one_that_cannot_be_read(desk):
    desk.session("one", day(9, 1), ("user", "alpha outage"), ("assistant", "Disk was full."))
    desk.build()
    whole = desk.index.read_bytes()
    desk.index.write_bytes(b"This is not a database, " * 200)
    with pytest.raises(IndexBroken, match=r"index\.db is damaged\. It holds .* Move it out of the way with"):
        connect(desk.index)
    desk.index.write_bytes(whole)
    with sqlite3.connect(desk.index) as db:
        db.execute("DROP TABLE meta")
    db.close()
    with pytest.raises(IndexBroken, match=r"index\.db cannot be read: no such table: meta"):
        connect(desk.index)


def test_waiting_for_another_program_is_said_once(desk, monkeypatch):
    """However long it takes. And the size of a long read is told in megabytes."""
    monkeypatch.setattr(index, "SOON", 0.02)
    monkeypatch.setattr(index, "LONG", 1_000_000)
    desk.session("one", day(9, 1), ("user", "alpha outage"), ("assistant", "x" * 2_100_000))
    desk.build()
    desk.session("one", day(9, 1), ("user", "alpha outage"), ("assistant", "y" * 2_100_000))
    busy, tries, said = sqlite3.connect(desk.index, isolation_level=None), [], []
    busy.execute("BEGIN IMMEDIATE")

    def once_more(of=time.monotonic) -> float:
        if threading.current_thread() is threading.main_thread():  # what another test left running asks for it too
            tries.append(1)
            if len(tries) == 5:
                busy.execute("ROLLBACK")
        return of()

    monkeypatch.setattr(index.time, "monotonic", once_more)
    desk.build(say=said.append)
    busy.close()
    assert said == [
        "Another backread is reading your past sessions. Waiting for it.",
        "Reading 1 past sessions that are new to me (2 MB). Next time is quick.",
    ]


def test_times_in_another_form_are_not_passed_over_in_silence(tmp_path):
    """If Claude Code writes them differently one day, every line looks fine by itself."""
    path = tmp_path / "x.jsonl"
    fine = line(type="user", message={"content": "x"}, timestamp="2026-09-01T09:00:00Z")
    path.write_text(fine * 5 + line(type="user", message={"content": "x"}, timestamp="Sep 1, 9:00") * 5)
    with pytest.raises(UnreadableSession, match="5 of 10 lines"):
        read_session(path)


def test_a_file_that_holds_another_session_now_no_longer_stands_for_the_old_one(desk):
    path = desk.session("one", day(9, 1), ("user", "why QX-77?"), ("assistant", "It is the cable."))
    desk.build()
    path.write_text(path.read_text().replace('"sessionId": "one"', '"sessionId": "two"') + "\n")
    desk.build()
    with desk.db() as db:
        assert db.execute("SELECT id FROM sessions").fetchall() == [("two",)]


def test_what_was_masked_by_the_same_rules_is_not_masked_again(desk, monkeypatch):
    calls = []
    mask = index._mask_again
    monkeypatch.setattr(index, "_mask_again", lambda db: calls.append(1) or mask(db))
    desk.session("one", day(9, 1), ("user", "why QX-77?"), ("assistant", "It is the cable."))
    desk.build()
    calls.clear()
    for _ in range(3):
        desk.build()
    assert calls == []


def test_a_name_in_capitals_counts_as_a_name():
    named = "ERR-TIMEOUT BK-655 app/main.py orders_by_day retryLimit"
    assert identifiers(f"{named} and/or well-known e.g. 2026-03-04 30s I") == set(named.split())
