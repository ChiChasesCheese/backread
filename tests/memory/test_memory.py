"""What backread keeps, for how long, and who can read it. One test per requirement in changes/005."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from backread.cli import main
from backread.index import connect, forget, refresh, stored, unread
from backread.ledger import Ledger, expire
from backread.model import Outcome
from backread.sessions import read_session
from backread.store import Draft, DraftState, Sending, Stage, Store

LONG_AGO = datetime.now(UTC) - timedelta(days=400)
YEAR = timedelta(days=365)

PROOF = {"entry": "E1", "quote": "retries = 5"}
# The stand-in gives one answer to every call, so this is a claim in the note and also what became of it.
BOTH = {"text": "It tries once", "quote": "because retries = 1", "recheck": "app.py"}
BOTH |= {"claim": "C1", "now": "changed", "evidence": [PROOF]}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def everything_in(folder) -> bytes:
    return b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())


def test_MR_1_an_answer_outlives_its_file(desk, shop, play, home, capsys):
    shop.commit("start", app_py="retries = 5\n")
    recently = datetime.now(UTC) - timedelta(days=40)
    talk = ("user", "why does the kiosk drop orders?"), ("assistant", "The kiosk gives up because retries = 1.")
    file = desk.session("kiosk", recently, *talk, cwd=str(shop.root))
    assert main(["index", "--root", str(desk.root)]) == 0
    file.unlink()  # Claude Code removes old session files
    assert main(["index", "--root", str(desk.root)]) == 0

    kept = stored(home / "index.db", "kiosk")
    assert [t.text for t in kept.turns] == [text for _, text in talk]
    play.will(("read_file", {"path": "app.py"}), claims=[BOTH])
    main(["check", "why does the kiosk drop orders?", "--session", "kiosk", "--root", str(desk.root)])
    assert "The kiosk gives up because retries = 1." in play.runs[0]["prompt"]
    assert "changed since: It tries once" in capsys.readouterr().out


def test_MR_1_what_the_index_kept_is_what_the_file_said(desk):
    talk = ("user", "why?"), ("assistant", "Let me look."), ("assistant", "Because of the cable."), ("user", "thanks")
    file = desk.session("s1", datetime(2026, 3, 1, 9, tzinfo=UTC), *talk, cwd="/work/shop")
    desk.build()
    whole = read_session(file)
    asked, _, answered, thanks = whole.turns  # what it said on the way is not kept
    assert stored(desk.index, "s1") == replace(whole, turns=(asked, answered, thanks))
    assert stored(desk.index, "s2") is None


def test_MR_1_a_copy_of_the_session_needs_the_real_file(desk, shop, play, home, capsys):
    desk.session("kiosk", datetime.now(UTC), ("user", "kiosk?"), ("assistant", "Retries."), cwd=str(shop.root)).unlink()
    args = ["check", "kiosk?", "--session", "kiosk", "--start", "fork", "--root", str(desk.root)]
    assert main(args) == 2
    assert "no session kiosk" in capsys.readouterr().err


def test_MR_2_old_sessions_leave_no_bytes(desk, home):
    desk.session("old", LONG_AGO, ("user", "tangerine outage"), ("assistant", "The tangerine disk was full."))
    desk.session("new", datetime.now(UTC), ("user", "quince outage"), ("assistant", "A bad quince deploy."))
    main(["index", "--root", str(desk.root), "--keep-days", "9999"])
    assert b"tangerine" in everything_in(home)
    main(["index", "--root", str(desk.root), "--keep-days", "365"])
    left = everything_in(home)
    assert b"tangerin" not in left  # the word table keeps stems
    assert b"quince" in left


def aged(path, table, **where):
    """Make rows old. The tool itself never changes a time."""
    db = sqlite3.connect(path)
    [(column, value)] = where.items()
    db.execute(f"UPDATE {table} SET at = ? WHERE {column} = ?", (LONG_AGO.isoformat(), value))
    db.commit()
    db.close()


def a_draft(name: str, text: str) -> Draft:
    return Draft(name, 1, "why?", {"file": "t"}, text, (), "/w", "c" * 40)


def test_MR_2_finished_drafts_go_and_waiting_ones_stay(home):
    home.mkdir()
    store = Store(home / "flow.db")
    for name, text in (("sent", "tangerine"), ("waiting", "quince"), ("stuck", "medlar"), ("young", "loquat")):
        store.take(name, f"about {text}", {"file": "t"}, per_day=99)
        [event] = [one for one in store.events(Stage.NEW) if one.id == name]
        store.add_draft(event, a_draft(name, f"It was the {text}."))
        if name != "waiting":
            store.close(store.draft(name), DraftState.APPROVED)
        if name in ("sent", "young"):
            store.mark(name, Sending.PENDING, Sending.SENDING)
            store.mark(name, Sending.SENDING, Sending.SENT, receipt="1")
    for name in ("sent", "waiting", "stuck"):
        aged(home / "flow.db", "events", id=name)
        aged(home / "flow.db", "drafts", id=name)
        aged(home / "flow.db", "outbox", key=name)
    store.expire(datetime.now(UTC) - YEAR)

    left = everything_in(home)
    assert b"tangerine" not in left
    assert store.draft("waiting").state is DraftState.WAITING
    assert [o.key for o in store.outbox(Sending.PENDING)] == ["stuck"]
    assert store.draft("stuck") and store.draft("young")


def test_MR_2_the_ledger_lets_go_only_of_what_is_old(home):
    home.mkdir()
    path = home / "ledger.db"
    ledger = Ledger(path, "r1")
    db = sqlite3.connect(path)
    db.execute(
        "INSERT INTO entries VALUES ('r0', 1, 'read_file', '{}', 'c', ?, 'tangerine', 'd', 0)", (LONG_AGO.isoformat(),)
    )
    db.commit()
    ledger.add("read_file", {"path": "a"}, "c", "quince")
    with pytest.raises(sqlite3.IntegrityError):
        expire(path, datetime.now(UTC) + timedelta(days=1))  # asked for too much: nothing goes
    assert b"tangerine" in path.read_bytes()
    expire(path, datetime.now(UTC) - YEAR)
    left = path.read_bytes()
    assert b"tangerine" not in left and b"quince" in left


def test_MR_3_a_forgotten_session_does_not_come_back(desk, home, capsys):
    talk = ("user", "tangerine outage"), ("assistant", "The tangerine disk was full.")
    now = datetime.now(UTC)
    desk.session("a", now, *talk)
    desk.session("b", now, ("user", "quince outage"), ("assistant", "A bad quince deploy."))
    main(["index", "--root", str(desk.root)])
    main(["forget", "a"])
    assert "will not be read again" in capsys.readouterr().out
    assert stored(home / "index.db", "a") is None and stored(home / "index.db", "b").title == "quince outage"
    desk.session("a", now, *talk, ("user", "more tangerine"))  # the file is there, and it even grew
    main(["index", "--root", str(desk.root)])
    assert b"tangerin" not in everything_in(home)

    (home / "index.db").unlink()  # and a new index does not bring it back either
    main(["index", "--root", str(desk.root)])
    assert b"tangerin" not in everything_in(home) and b"quince" in everything_in(home)
    desk.index = home / "index.db"
    assert desk.ask("tangerine outage", now).outcome is not Outcome.PICKED


def test_MR_3_forgetting_one_changes_nothing_about_the_others(desk, home):
    """Two that cannot be read, and one that can."""
    now = datetime.now(UTC)
    for name in ("a", "b"):
        desk.session(name, now, ("user", "x")).write_text("not json\n" * 5)
    desk.session("c", now, ("user", "quince outage"), ("assistant", "A bad deploy."))
    main(["index", "--root", str(desk.root)])
    index = home / "index.db"
    assert [Path(one.path).stem for one in _unread(index)] == ["a", "b"]
    assert forget(index, "c") is True
    assert [Path(one.path).stem for one in _unread(index)] == ["a", "b"]
    assert forget(index, "a") is True
    assert [Path(one.path).stem for one in _unread(index)] == ["b"]
    desk.session("z", now, ("user", "x")).write_text("not json\n" * 5)
    main(["index", "--root", str(desk.root)])
    (desk.root / "p" / "b.jsonl").unlink()  # it can never be read again, and the other still might
    main(["index", "--root", str(desk.root)])
    assert [Path(one.path).stem for one in _unread(index)] == ["z"]


def _unread(index: Path) -> tuple:
    db = connect(index)
    try:
        return unread(db)
    finally:
        db.close()


def test_MR_1_a_session_opens_only_what_it_opened(desk, home):
    now = datetime.now(UTC)
    for name in ("c", "d"):
        path = desk.session(name, now, ("user", f"{name} outage"), ("assistant", "A bad deploy."), cwd=f"/work/{name}")
        given = {"type": "tool_use", "id": "t", "name": "Read", "input": {"file_path": f"/work/{name}/x.py"}}
        record = {"type": "assistant", "sessionId": name, "cwd": f"/work/{name}", "timestamp": now.isoformat()}
        with path.open("a") as out:
            out.write(json.dumps(record | {"message": {"role": "assistant", "content": [given]}}) + "\n")
    main(["index", "--root", str(desk.root)])
    assert stored(home / "index.db", "d").places == (("/work/d", 1),)


def test_MR_2_the_look_ups_of_two_runs_are_kept_apart(home):
    """The number behind a quote is only true within its own run."""
    home.mkdir()
    one, two = Ledger(home / "ledger.db", "r1"), Ledger(home / "ledger.db", "r2")
    for ledger, words in ((one, "from one"), (two, "from two"), (one, "one again")):
        ledger.add("read_file", {"path": "a"}, "c", words)
    assert {name: entry.output for name, entry in one.entries().items()} == {"E1": "from one", "E2": "one again"}
    assert {name: entry.output for name, entry in two.entries().items()} == {"E1": "from two"}


def test_MR_3_forgetting_something_unknown_still_keeps_it_out(desk, home):
    home.mkdir()
    assert forget(home / "index.db", "a") is False
    desk.session("a", datetime.now(UTC), ("user", "tangerine outage"), ("assistant", "Full disk."))
    main(["index", "--root", str(desk.root)])
    assert stored(home / "index.db", "a") is None


def test_MR_3_forgetting_during_an_update_holds_too(desk, home):
    home.mkdir()
    file = desk.session("a", datetime.now(UTC), ("user", "tangerine outage"), ("assistant", "Full disk."))
    other = threading.Thread(target=forget, args=(home / "index.db", "a"))

    def files():
        other.start()
        other.join(timeout=0.5)  # either it is done by now, or it has to wait for the update
        yield file

    refresh(home / "index.db", files())
    other.join()
    assert stored(home / "index.db", "a") is None


def test_MR_4_only_the_person_can_read_it(desk, shop, play, home, monkeypatch):
    shop.commit("start", app_py="retries = 5\n")
    desk.session(
        "kiosk",
        datetime.now(UTC),
        ("user", "kiosk?"),
        ("assistant", "It fails because retries = 1"),
        cwd=str(shop.root),
    )
    main(["index", "--root", str(desk.root)])
    main(["forget", "other"])
    say = {"text": "It tries five times now.", "facts": ["F1"]}
    play.will(("read_file", {"path": "app.py"}), claims=[BOTH], sentences=[say])
    monkeypatch.setattr("builtins.input", lambda _: "s")
    main(["draft", "kiosk?", "--session", "kiosk", "--root", str(desk.root)])
    made = {p.name: oct(p.stat().st_mode & 0o077) for p in home.rglob("*") if p.is_file()}
    assert {"index.db", "ledger.db", "forgotten.txt", "flow.db", "flow.sending", "thread.jsonl"} <= made.keys()
    assert set(made.values()) == {"0o0"}
    assert home.stat().st_mode & 0o077 == 0


def test_what_could_not_be_dropped_changes_nothing_about_its_question(tmp_path):
    store = Store(tmp_path / "flow.db")
    store.take("e", "why?", {"file": "t"}, None)
    store.add_draft(store.event("e"), one := Draft("d", 1, "why?", {"file": "t"}, "text", (), "/w", "c" * 40))
    assert store.close(one, DraftState.APPROVED)
    with store._write() as db:
        db.execute("UPDATE events SET again = 1")
    assert not store.close(one, DraftState.DROPPED, event_id="e")
    assert store.event("e").again


def test_a_draft_that_was_approved_is_not_shown_for_its_first_version(tmp_path):
    store = Store(tmp_path / "flow.db")
    store.take("e", "why?", {"file": "t"}, None)
    store.add_draft(store.event("e"), one := Draft("d", 1, "why?", {"file": "t"}, "text", (), "/w", "c" * 40))
    two = store.edit(one, "better", "")
    assert store.unshown_drafts() == [two]
    assert store.close(two, DraftState.APPROVED) and store.unshown_drafts() == []
