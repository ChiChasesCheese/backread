"""changes/017: what is broken is said in a sentence, with a way out."""

from __future__ import annotations

import errno
import fcntl
import json
import logging
import os
import pty
import shlex
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from http.client import IncompleteRead
from io import StringIO
from pathlib import Path

import pytest
from service_tools import APP, BOT

from backread import cli, files, index, journal, ledger, service, slack
from backread.cli import main
from backread.flow import Flow
from backread.index import IndexBroken, built_at, connect
from backread.look import keep_for, set_keep, update
from backread.store import Store
from backread.terminal import Terminal, tidy
from backread.visible import visible, visibly

SRC = Path(cli.__file__).parents[1]
NOW = datetime.now(UTC)
JUNK = b"this was a database once" * 400


@pytest.fixture
def used(home, desk, shop, play, monkeypatch, capsys):
    """A home with one session in the index, a question that failed, and every file there is."""
    shop.commit("start", app_py="retries = 5\n")
    said = ("assistant", "It retries five times.")
    desk.session("s1", NOW - timedelta(days=2), ("user", "why does the kiosk retry?"), said, cwd=str(shop.root))
    monkeypatch.chdir(shop.root)
    play.will(error="Not logged in")
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    monkeypatch.setattr(cli, "_somebody", lambda: False)
    main(["draft", "why does the kiosk retry?", "--root", str(desk.root)])
    Store(home / "slack.db")
    ledger.Ledger(home / "ledger.db", "r1")
    set_keep(home, 400)
    capsys.readouterr()
    return home


COMMANDS = {
    "pick": ["pick", "why does the kiosk retry?"],
    "check": ["check", "why does the kiosk retry?"],
    "draft": ["draft", "why does the kiosk retry?"],
    "index": ["index"],
    "waiting": ["waiting"],
}
BROKEN = [
    ("index.db", "pick"), ("index.db", "check"), ("index.db", "draft"), ("index.db", "index"),
    ("flow.db", "draft"), ("flow.db", "waiting"), ("flow.db", "index"),
    ("slack.db", "waiting"), ("slack.db", "index"),
    ("ledger.db", "index"),
]  # fmt: skip


# PW-1: a sentence, and a way out


@pytest.mark.parametrize("name, command", BROKEN)
def test_PW_1_a_damaged_file_is_named_and_can_be_moved_away(used, desk, capsys, name, command):
    (used / name).write_bytes(JUNK)
    asked = [*COMMANDS[command], "--root", str(desk.root)]
    assert main(asked) != 0
    said = "".join(capsys.readouterr())
    assert said.count(f"{used / name} is damaged. It holds ") == 1 and "Traceback" not in said
    [way_out] = [line.strip() for line in said.splitlines() if line.startswith("    mv ")]
    assert (used / name).read_bytes() == JUNK  # that is for the person to decide
    subprocess.run(shlex.split(way_out), check=True)
    main(asked)
    said = "".join(capsys.readouterr())
    assert "is damaged. It holds" not in said and (used / f"{name}.broken").read_bytes() == JUNK


def test_PW_1_an_index_that_is_whole_is_not_called_damaged(used, desk, capsys):
    """Something else is wrong with it, so nobody is told to move it away."""
    with sqlite3.connect(used / "index.db") as db:
        db.execute("DROP TABLE meta")
    with pytest.raises(IndexBroken, match="cannot be read: no such table: meta"):
        connect(used / "index.db")


def test_PW_1_two_damaged_files_are_both_named(used, desk, capsys):
    for name in ("flow.db", "slack.db"):
        (used / name).write_bytes(JUNK)
    main(["waiting", "--root", str(desk.root)])
    assert capsys.readouterr().err.count("is damaged") == 2


def test_PW_1_a_page_in_the_middle_is_enough(used, desk, capsys):
    data = bytearray((used / "flow.db").read_bytes())
    for page in range(1, len(data) // 4096):
        data[page * 4096 : page * 4096 + 200] = b"\x07" * 200
    (used / "flow.db").write_bytes(data)
    assert main(["waiting", "--root", str(desk.root)]) == 1
    assert f"{used / 'flow.db'} is damaged" in capsys.readouterr().err


def test_PW_1_what_is_damaged_but_not_ours_is_still_a_sentence(tmp_path):
    db = sqlite3.connect(":memory:")
    (tmp_path / "x").write_bytes(JUNK)
    with pytest.raises(sqlite3.DatabaseError) as why:
        db.execute("ATTACH ? AS x", (str(tmp_path / "x"),))
        db.execute("SELECT * FROM x.sqlite_master")
    assert files.plain(why.value, tmp_path) == f"One of the files in {tmp_path} is damaged: file is not a database."


@pytest.mark.parametrize(
    "text", ["{", "", "[]", '{"keep_days": 1e99}', '{"keep_days": "x"}', '{"keep": 3}', '{"keep_days": null}']
)
def test_PW_1_broken_settings_are_not_guessed(used, desk, capsys, text):
    desk.session("old", NOW - timedelta(days=380), ("user", "an old one"), ("assistant", "yes"))
    main(["index", "--root", str(desk.root)])
    before, known = built_at(used / "index.db"), sessions(used)
    assert "old" in known
    (used / "settings.json").write_text(text)
    capsys.readouterr()
    assert main(["index", "--root", str(desk.root)]) == 1
    said = capsys.readouterr().err
    assert "settings.json cannot be read" in said and "backread index --keep-days" in said
    assert built_at(used / "index.db") == before and sessions(used) == known  # the default of a year would drop it
    assert main(["pick", "why does the kiosk retry?", "--root", str(desk.root)]) == 0  # with what there is
    assert "settings.json cannot be read" in capsys.readouterr().err
    assert main(["index", "--keep-days", "400", "--root", str(desk.root)]) == 0
    assert keep_for(used) == timedelta(days=400) and sessions(used) == known


def sessions(home: Path) -> set[str]:
    return {one for [one] in sqlite3.connect(home / "index.db").execute("SELECT id FROM sessions")}


@pytest.mark.parametrize("what", ["a file", "a link to nowhere"])
def test_PW_1_a_folder_that_cannot_be_one(home, capsys, what):
    home.write_text("") if what == "a file" else home.symlink_to(home.parent / "nowhere")
    assert main(["waiting"]) == 1
    assert capsys.readouterr().err == f"This should be a folder, and it is not: {home}\n"


def test_PW_1_the_way_out_never_writes_over_an_earlier_copy(used, desk, capsys):
    for n in range(3):
        (used / "index.db").write_bytes(JUNK + b"%d" % n)
        main(["index", "--root", str(desk.root)])
        [way_out] = [line for line in capsys.readouterr().err.splitlines() if line.startswith("    mv ")]
        subprocess.run(shlex.split(way_out), check=True)
    assert [(used / f"index.db.broken{n}").read_bytes()[-1:] for n in ("", "-1", "-2")] == [b"0", b"1", b"2"]


def test_PW_1_the_background_starts_again_when_its_file_was_moved(bot):
    one = bot()
    path = one.flow.store._path
    assert not one.flow.store.moved()
    path.rename(path.with_name("aside"))
    with pytest.raises(FileNotFoundError, match="starting again makes a new one"):
        one.work_forever(threading.Event())
    Store(path)
    assert one.flow.store.moved()


@pytest.mark.parametrize("days", ["36501", "800000", "29"])
def test_PW_1_a_time_that_cannot_be_kept(used, desk, days):
    with pytest.raises(SystemExit):
        main(["index", "--keep-days", days, "--root", str(desk.root)])
    assert keep_for(used) == timedelta(days=400)
    assert main(["index", "--keep-days", "36500", "--root", str(desk.root)]) == 0


@pytest.mark.parametrize("command", ["pick", "index", "check", "waiting"])
def test_PW_1_ctrl_c_is_quiet(used, desk, monkeypatch, capsys, command):
    def stop(*_, **__):
        raise KeyboardInterrupt

    for name in ("pick", "update", "freshen", "Store"):
        monkeypatch.setattr(cli, name, stop)
    monkeypatch.setattr("backread.look.pick", stop)
    assert main([*COMMANDS[command], "--root", str(desk.root)]) == 130
    said = capsys.readouterr().err
    assert said.endswith("\nStopped.\n") and "Traceback" not in said


def test_PW_1_ctrl_c_while_reading_leaves_what_was_read_before(used, desk, monkeypatch):
    known = sessions(used)
    desk.session("s2", NOW, ("user", "another"), ("assistant", "yes"))
    monkeypatch.setattr("backread.index._write", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    assert main(["index", "--root", str(desk.root)]) == 130
    assert sessions(used) == known


def outside(*command: str, **more) -> subprocess.CompletedProcess[str]:
    env = os.environ | {"PYTHONPATH": str(SRC)}
    return subprocess.run(command, env=env, text=True, capture_output=True, check=False, **more)


@pytest.mark.parametrize("at_once", ["", "1"])
def test_PW_1_a_reader_that_left_early(used, desk, at_once, monkeypatch):
    """Python prints when a line is there, or keeps it all for the end."""
    monkeypatch.setenv("PYTHONUNBUFFERED", at_once)
    run = shlex.join([sys.executable, "-m", "backread.cli", *COMMANDS["pick"], "--root", str(desk.root)])
    done = outside("sh", "-c", f"{run} | true")
    assert done.stderr == ""


def test_PW_1_a_mistake_of_ours_keeps_its_traceback(used, desk, monkeypatch):
    monkeypatch.setattr(cli, "pick", lambda *_: {}["not there"])
    with pytest.raises(KeyError):
        main([*COMMANDS["pick"], "--root", str(desk.root)])


@pytest.mark.parametrize(
    "why, said",
    [
        (OSError(errno.ENOSPC, "No space left on device"), "There is no room left on the disk that holds /h"),
        (OSError(errno.EDQUOT, "Quota exceeded"), "There is no room left on the disk"),
        (PermissionError(errno.EACCES, "Permission denied", "/x/y"), "Permission denied: /x/y"),
        (TimeoutError("it took too long"), "it took too long"),
        (KeyError("x"), None),
        (ValueError("x"), None),
        (sqlite3.ProgrammingError("Cannot operate on a closed database."), None),
    ],
)
def test_PW_1_what_is_said(why, said):
    assert (files.plain(why, Path("/h")) or "None").startswith(str(said))


def test_PW_1_busy_and_not_allowed(tmp_path):
    path = tmp_path / "flow.db"
    first = sqlite3.connect(path, isolation_level=None)
    first.execute("CREATE TABLE a (b)")
    first.execute("BEGIN EXCLUSIVE")
    with pytest.raises(sqlite3.OperationalError) as busy:
        sqlite3.connect(path, timeout=0).execute("SELECT * FROM a")
    assert "Another Backread is busy" in files.plain(busy.value, tmp_path)
    with pytest.raises(sqlite3.OperationalError) as closed:
        sqlite3.connect(tmp_path / "no" / "such.db").execute("SELECT 1")
    assert files.plain(closed.value, tmp_path).startswith(f"I could not read or write in {tmp_path}: ")


# PW-2: it gets well by itself


def test_PW_2_another_thread_keeps_its_lock(tmp_path):
    """Opening and closing a file drops every lock this process has on it. Then two processes write at once, and the
    database is damaged."""
    path = tmp_path / "slack.db"
    store = Store(path)
    other = "import sqlite3, sys; sqlite3.connect(sys.argv[1], timeout=0).execute('BEGIN IMMEDIATE')"
    with store._write():
        for one in (files.private, lambda path: files.database(path).close(), files._damaged):
            one(path)
        done = subprocess.run([sys.executable, "-c", other, str(path)], capture_output=True, text=True, check=False)
        assert "database is locked" in done.stderr


def test_PW_2_an_open_door_is_closed(tmp_path):
    (tmp_path / "flow.db").touch(mode=0o644)
    Store(tmp_path / "flow.db")
    assert stat.S_IMODE((tmp_path / "flow.db").stat().st_mode) == 0o600


def test_PW_2_forgetting_two_at_once(used):
    """Each writes the whole list, so one waits for the other."""
    names = [f"s{n}" for n in range(12)]
    run = "import sys; from backread.cli import main; sys.exit(max(main(['forget', one]) for one in sys.argv[1:]))"
    env = os.environ | {"PYTHONPATH": str(SRC)}
    both = [subprocess.Popen([sys.executable, "-c", run, *names[n::2]], env=env, stdout=-1) for n in (0, 1)]
    assert [one.wait(30) for one in both] == [0, 0]
    assert set((used / "forgotten.txt").read_text().split()) == set(names)


def test_PW_2_forgetting_right_after_another_wrote_the_index_anew(used, monkeypatch):
    """SQLite then says "no such table: sessions", when the first thing it gets is the deletion."""
    real = index._create

    def and_then_another_tidies_up(path, say=None):
        db, other = real(path), sqlite3.connect(path)
        other.execute("VACUUM")
        other.close()
        return db

    monkeypatch.setattr(index, "_create", and_then_another_tidies_up)
    assert main(["forget", "s1"]) == 0
    assert (used / "forgotten.txt").read_text() == "s1\n"


def test_PW_2_a_link_stays_a_link(used, tmp_path):
    real = tmp_path / "elsewhere.json"
    (used / "settings.json").rename(real)
    (used / "settings.json").symlink_to(real)
    set_keep(used, 77)
    assert (used / "settings.json").is_symlink() and json.loads(real.read_text()) == {"keep_days": 77}


def test_PW_2_what_a_killed_program_left_is_taken_away(used, desk):
    old, new = used / ".thread.jsonl-abcd1234", used / ".thread.jsonl-abcd5678"
    others = [used / ".settings", used / "thread.jsonl-abcd1234", used / ".thread.jsonl-abcd12345"]
    for one in (old, new, *others):
        one.write_text("x")
    for one in (old, *others):
        os.utime(one, (time.time() - 7200,) * 2)
    main(["index", "--root", str(desk.root)])
    assert not old.exists() and new.exists() and all(one.exists() for one in others)


@pytest.fixture
def full(monkeypatch):
    """No database can grow, and no other file can be finished. `full.room()` ends that."""
    real, fsync = sqlite3.connect, os.fsync

    def small(*args, **options):
        db = real(*args, **options)
        db.execute("PRAGMA max_page_count = 1")
        return db

    def no(_):
        raise OSError(errno.ENOSPC, "No space left on device")

    class Disk:
        def room(self) -> None:
            monkeypatch.setattr(sqlite3, "connect", real)
            monkeypatch.setattr(os, "fsync", fsync)

        def fill(self) -> None:
            monkeypatch.setattr(sqlite3, "connect", small)
            monkeypatch.setattr(os, "fsync", no)

    return Disk()


@pytest.mark.parametrize("command", ["index", "check", "draft", "waiting"])
def test_PW_2_full_from_the_start(home, desk, full, play, shop, monkeypatch, capsys, command):
    shop.commit("start", app_py="retries = 5\n")
    desk.session("s1", NOW, ("user", "why does the kiosk retry?"), ("assistant", "Five times."), cwd=str(shop.root))
    monkeypatch.chdir(shop.root)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    play.will(error="Not logged in")
    asked = [*COMMANDS[command], "--root", str(desk.root)]
    full.fill()
    if command == "waiting":
        home.mkdir()
        (home / "flow.db").touch()
    assert main(asked) != 0
    said = "".join(capsys.readouterr())
    assert "There is no room left on the disk" in said and "Traceback" not in said
    for file in home.rglob("*"):
        assert file.is_dir() or stat.S_IMODE(file.stat().st_mode) == 0o600, file
    full.room()
    main(asked)
    said = "".join(capsys.readouterr())
    assert "no room" not in said and "damaged" not in said and "could not be" not in said.replace("could not check", "")
    assert main(["index", "--root", str(desk.root)]) == 0


def test_PW_2_settings_survive(used, desk, full, capsys):
    full.fill()
    assert main(["index", "--keep-days", "90", "--root", str(desk.root)]) == 1
    assert "no room" in capsys.readouterr().err
    assert keep_for(used) == timedelta(days=400)
    assert not [one.name for one in used.iterdir() if one.name.startswith(".")]
    full.room()
    assert main(["index", "--keep-days", "90", "--root", str(desk.root)]) == 0
    assert keep_for(used) == timedelta(days=90)


def test_PW_2_forgetting_is_only_said_when_it_is_done(used, desk, full, capsys):
    full.fill()
    assert main(["forget", "s1"]) == 1
    said = capsys.readouterr()
    assert "Forgotten" not in said.out and "no room" in said.err and "s1" in sessions(used)
    full.room()
    assert main(["forget", "s1"]) == 0 and "s1" not in sessions(used)
    assert main(["forget", "s2"]) == 0
    assert (used / "forgotten.txt").read_text().split() == ["s1", "s2"]


def test_PW_2_a_failed_try_does_not_lock_out_the_next_one(home, desk, full):
    """The same program tries again, as the one in the background does."""
    desk.session("s1", NOW, ("user", "why?"), ("assistant", "so"))
    home.mkdir()
    full.fill()
    kept = []
    for one in (lambda: update(home, desk.root), lambda: Store(home / "flow.db")):
        with pytest.raises(sqlite3.OperationalError) as why:
            one()
        kept.append(why)  # and with it whatever the failed call still held
    full.room()
    began = time.monotonic()
    update(home, desk.root)
    Store(home / "flow.db")
    assert time.monotonic() - began < 1.5


def test_PW_2_whatever_stops_the_opening_lets_go_of_the_file(tmp_path, monkeypatch):
    def stopped(self):
        self._db.execute("BEGIN IMMEDIATE")
        raise KeyboardInterrupt

    monkeypatch.setattr(Store, "_tables", stopped)
    with pytest.raises(KeyboardInterrupt) as kept:
        Store(tmp_path / "flow.db")
    sqlite3.connect(tmp_path / "flow.db", timeout=0).execute("BEGIN IMMEDIATE")
    assert kept


def test_PW_2_an_empty_file_from_before_is_no_trouble(used, desk):
    """What a full disk left behind until now."""
    (used / "ledger.db").write_bytes(b"")
    assert main(["index", "--root", str(desk.root)]) == 0


def test_PW_2_the_first_error_is_the_one_you_hear(tmp_path):
    """On a full disk SQLite undoes the change by itself, and undoing it again is an error of its own."""
    store = Store(tmp_path / "flow.db")
    pages = store._db.execute("PRAGMA page_count").fetchone()[0]
    store._db.execute(f"PRAGMA max_page_count = {pages}")
    with pytest.raises(sqlite3.OperationalError, match="full"):
        store.take("Ev1", "why?" * 10_000, {}, None)
    store._db.execute("PRAGMA max_page_count = 10000")
    assert store.take("Ev1", "why?" * 10_000, {}, None)


@pytest.mark.parametrize("name", ["tokens", "plist"])
def test_PW_2_tokens_survive_too(tmp_path, full, name):
    kept = service.TokenFile(tmp_path)
    kept.save({"bot": "old", "app": "old"})
    full.fill()
    with pytest.raises(OSError, match="No space"):
        kept.save({"bot": "new", "app": "new"})
    assert kept.load() == {"bot": "old", "app": "old"}


def _small_disk(at: Path) -> bool:
    at.mkdir()
    done = subprocess.run(
        ["mount", "-t", "tmpfs", "-o", "size=900k", "tmpfs", str(at)], capture_output=True, check=False
    )
    return done.returncode == 0


@pytest.mark.skipif(sys.platform != "linux" or os.geteuid() != 0, reason="only root can make a small disk")
def test_PW_2_with_a_real_disk_that_is_full(used, desk, tmp_path, monkeypatch, capsys):
    small = tmp_path / "small"
    if not _small_disk(small):
        pytest.skip("this machine does not let root do it")
    try:
        monkeypatch.setenv("BACKREAD_HOME", str(small / "home"))
        root = ["--root", str(desk.root)]
        for start in ("nothing yet", "something in it"):
            filler = small / "filler"
            with filler.open("wb", buffering=0) as out, pytest.raises(OSError, match="No space"):
                while True:
                    out.write(b"\0" * 1024)
            capsys.readouterr()
            for command in ("index", "draft"):
                assert main([*COMMANDS[command], *root]) != 0, start
                assert "There is no room left on the disk" in "".join(capsys.readouterr()), (start, command)
            filler.unlink()
            assert main(["index", *root]) == 0 and main([*COMMANDS["pick"], *root]) == 0, start
            assert sessions(small / "home") == {"s1"}
    finally:
        subprocess.run(["umount", "-l", str(small)], check=True)  # also with a connection that is still open


# PW-3: what is printed can be seen


def test_PW_3_characters_that_act_are_written_out():
    assert visible("a\x1b[2Jb\rc\x07\x9b1m\x7f") == r"a\u001b[2Jb\rc\u0007\u009b1m\u007f"
    assert visible("\u202eevil\u2066\u200b\U000e0041") == r"\u202eevil\u2066\u200b\udb40\udc41"
    family = "one\n\ttwo é 中文 🙂 👩\u200d👧 می\u200cخواهم"  # held together by characters nobody sees
    assert visible(family) == family
    with redirect_stdout(StringIO()) as screen, visibly():
        print("written on\r\nWindows\rover")
    assert screen.getvalue() == "written on\nWindows\\rover\n"


def test_PW_3_json_stays_json(used, desk, capsys):
    asked = "why does the\x7f turnstile\x9b beep\u202e\U000e0041?"
    desk.session("evil", NOW, ("user", asked), ("assistant", "Its battery is low."))
    main(["pick", "why does the turnstile beep?", "--json", "--root", str(desk.root)])
    said = capsys.readouterr().out
    assert "\x7f" not in said and asked in [one["title"] for one in json.loads(said)["candidates"]]


def test_PW_3_from_an_old_session_to_the_screen(used, desk, capsys):
    asked = "why does \x1b[2Jthe turnstile\u202e beep\x1b]0;x\x07?"
    desk.session("evil", NOW, ("user", asked), ("assistant", "Its battery is low."))
    main(["pick", "why does the turnstile beep?", "--root", str(desk.root)])
    said = "".join(capsys.readouterr())
    assert r"\u001b[2Jthe turnstile" in said and r"\u202e" in said
    assert "\x1b" not in said and "\u202e" not in said and "\x07" not in said


def test_PW_3_other_letters_and_closed_doors(used, desk):
    """A terminal without Chinese letters, and an output that whoever started this has closed."""
    desk.session("zh", NOW, ("user", "why does 闸机 beep?"), ("assistant", "电池"))
    run = [sys.executable, "-m", "backread.cli", "pick", "why does 闸机 beep?", "--root", str(desk.root)]
    env = os.environ | {"PYTHONPATH": str(SRC), "PYTHONIOENCODING": "ascii"}
    done = subprocess.run(run, env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 0 and r"\u95f8" in done.stdout and "Traceback" not in done.stderr
    done = outside("sh", "-c", f"{shlex.join(run)} >&-")
    assert done.returncode == 0 and done.stderr == ""


def test_PW_3_typing_still_works_in_a_real_terminal(tmp_path):
    """`input` only gives its arrow keys to the screen itself, so what stands in front of it has to pass for that."""
    program = "from backread.visible import visibly\nwith visibly():\n    print('got', input('> \\x1b'))\n"
    ours, theirs = pty.openpty()
    env = os.environ | {"PYTHONPATH": str(SRC), "TERM": "dumb"}
    run = subprocess.Popen([sys.executable, "-c", program], stdin=theirs, stdout=theirs, stderr=theirs, env=env)
    os.close(theirs)
    os.write(ours, b"abX\x7fc\n")
    assert run.wait(20) == 0
    said = b""
    while True:
        try:
            said += os.read(ours, 1000)
        except OSError:
            break
        if not said or (b"got" in said and said.endswith(b"\n")):
            break
    os.close(ours)
    assert b"got abc" in said


# PW-4: try everything before installing


@pytest.mark.parametrize("owner", ["@chi", "chi", "u0123", "", "U01 23"])
def test_PW_4_an_owner_that_is_no_member_id(install, server, typed, home, capsys, owner):
    assert install("--owner", owner) == 2
    said = capsys.readouterr().err
    assert "is no member ID" in said and "Copy member ID" in said
    assert not server.calls and not typed


@pytest.mark.parametrize(
    "error, said",
    [
        ("channel_not_found", "Copy member ID"),
        ("messages_tab_disabled", "Messages Tab"),
        ("something_new", "did not take a message to you: something_new"),
    ],
)
def test_PW_4_an_owner_that_cannot_be_reached(install, machine, server, home, capsys, error, said):
    server.refused["chat.postMessage"] = error
    assert install() == 2
    assert said in capsys.readouterr().err
    keeper, tokens = service.system(home)
    assert not keeper.path.exists() and tokens.load() == {}


def test_PW_4_the_owner_gets_a_message_and_is_told_so(install, server, capsys):
    assert install() == 0
    [hello] = server.to_owner()
    assert "drafts will come to you here" in hello["text"] and not server.messages
    said = capsys.readouterr().out
    assert "--owner is somebody else" in said


@pytest.mark.parametrize(
    "wrong, said",
    [
        (["--default-repo", "nowhere"], "--default-repo cannot be used"),
        (["--default-repo", "sessions"], "is not a git repository"),
        (["--root", "nowhere"], "there is no folder nowhere"),
    ],
)
def test_PW_4_folders_are_looked_at_before_anything_is_typed(install, server, typed, play, capsys, wrong, said):
    assert install(*wrong) == 2
    error = capsys.readouterr().err
    assert error.startswith("Nothing was installed: ") and said in error
    assert not server.calls and not typed and not play.runs


def test_PW_4_claude_is_asked_once(install, server, typed, play, capsys):
    assert install() == 0
    assert len(play.runs) == 1
    play.will(error="Not logged in")
    typed.clear()
    calls = len(server.calls)
    assert install() == 2
    assert "Claude Code is not working here: " in capsys.readouterr().err
    assert not typed and len(server.calls) == calls


def test_PW_4_a_kept_token_that_no_longer_works_is_asked_for_again(install, home, server, typed, monkeypatch, capsys):
    assert install() == 0
    typed.clear()
    _, tokens = service.system(home)
    tokens.save({"bot": "xoxb-from-last-year", "app": APP})
    monkeypatch.setattr(slack, "check", checks := Checks("xoxb-from-last-year"))
    assert install() == 0
    assert len(typed) == 1 and "bot token" in typed[0]
    assert "It is the one from last time" in capsys.readouterr().out
    assert checks.seen == ["xoxb-from-last-year", BOT] and tokens.load()["bot"] == BOT


def test_PW_4_a_new_token_that_does_not_work_is_not_asked_for_again(install, server, typed, monkeypatch, capsys):
    assert install() == 0
    typed.clear()

    def never(bot: str, app: str) -> str:
        raise slack.BadToken("bot", "token_revoked")

    monkeypatch.setattr(slack, "check", never)
    assert install() == 2 and len(typed) == 1
    assert "Nothing was installed: " in capsys.readouterr().err


class Checks:
    """Slack's answer to a token, for one that is too old."""

    def __init__(self, old: str) -> None:
        self.old, self.seen = old, []

    def __call__(self, bot: str, app: str) -> str:
        self.seen.append(bot)
        if bot == self.old:
            raise slack.BadToken("bot", "token_revoked")
        return "Invented Inc"


@pytest.mark.parametrize("error", ["ratelimited", "internal_error"])
@pytest.mark.parametrize("method", ["auth.test", "apps.connections.open"])
def test_PW_4_a_slack_that_is_busy_says_nothing_about_a_token(install, server, typed, capsys, error, method):
    assert install() == 0
    typed.clear()
    server.refused[method] = error
    assert install() == 2
    said = "".join(capsys.readouterr())
    assert not typed and f"token just now: {error}" in said and "does not accept" not in said


@pytest.mark.parametrize("text", ["", "{", "[1]", "null"])
def test_PW_4_a_damaged_token_file_is_no_tokens(tmp_path, text):
    kept = service.TokenFile(tmp_path)
    kept.path.write_text(text)
    assert kept.load() == {}


def test_PW_4_a_failed_try_leaves_what_worked_before(install, home, capsys, monkeypatch):
    assert install("--per-day", "7") == 0
    keeper, tokens = service.system(home)
    before, kept = keeper.path.read_bytes(), tokens.load()
    real, tries = type(keeper).start, []

    def start(self):
        tries.append(1)
        if len(tries) == 1:
            raise service.NotDone("the system said: no")
        real(self)

    monkeypatch.setattr(type(keeper), "start", start)
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-another")
    monkeypatch.setenv("SLACK_APP_TOKEN", "xapp-another")
    assert install("--per-day", "8") == 2
    assert "Nothing was installed: the system said: no" in capsys.readouterr().err
    assert keeper.path.read_bytes() == before and tokens.load() == kept and keeper.state() == "running"


def test_PW_4_claude_is_tried_with_what_the_background_has(install, play, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "invented")
    (tmp_path / "bin" / "claude").write_text(f"#!/bin/sh\nenv > {tmp_path}/seen\necho Not logged in\nexit 1\n")
    assert install() == 2
    env = dict(line.split("=", 1) for line in (tmp_path / "seen").read_text().splitlines())
    assert "ANTHROPIC_API_KEY" not in env and env["PATH"] == os.environ["PATH"] and "HOME" in env
    said = capsys.readouterr().err
    assert "In the background it does not see" in said and "ANTHROPIC_API_KEY" in said and "invented" not in said


def test_PW_4_a_token_that_was_just_typed_is_not(install, typed, monkeypatch, capsys):
    monkeypatch.setattr(slack, "check", Checks(BOT))
    assert install() == 2
    assert len(typed) == 2 and "does not accept the bot token: token_revoked" in capsys.readouterr().err


def test_PW_4_nor_one_from_the_environment(install, typed, monkeypatch, capsys):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-from-last-year")
    monkeypatch.setenv("SLACK_APP_TOKEN", APP)
    monkeypatch.setattr(slack, "check", Checks("xoxb-from-last-year"))
    assert install() == 2
    assert not typed and "does not accept the bot token" in capsys.readouterr().err


# PW-5: connected or not


def status(capsys) -> tuple[int, str]:
    capsys.readouterr()
    code = main(["service", "status"])
    return code, capsys.readouterr().out.splitlines()[0]


def test_PW_5_running_is_not_connected(install, home, capsys):
    assert install() == 0
    code, said = status(capsys)
    assert code == 3 and "running, but it has not said yet whether it is connected" in said
    beat = service.beat(home)
    beat(False)
    code, said = status(capsys)
    assert code == 3 and "running, but not connected to Slack since 20" in said
    beat(True)
    code, said = status(capsys)
    assert code == 0 and "running, and connected to Slack since 20" in said
    old = time.time() - 600
    os.utime(home / "slack.state", (old, old))
    code, said = status(capsys)
    assert code == 3 and "nothing was heard of it for 10 minutes" in said
    beat(True)
    assert status(capsys)[0] == 0
    assert install() == 0  # started anew, so what the old one said is over
    assert status(capsys)[0] == 3
    main(["service", "remove"])
    code, said = status(capsys)
    assert code == 3 and said == "Backread in the background: not installed"


def test_PW_5_since_when_stays_until_it_changes(tmp_path):
    tell, file = service.beat(tmp_path), tmp_path / "slack.state"
    tell(True)
    file.write_text('{"connected": true, "since": "a long time ago"}')
    tell(True)
    assert service.heard(tmp_path) == ("and connected to Slack since a long time ago", True)
    file.unlink()  # as a new install does
    tell(True)
    assert service.heard(tmp_path)[1]


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"connected": true}'])
def test_PW_5_a_damaged_state_is_no_connection(tmp_path, text):
    (tmp_path / "slack.state").write_text(text)
    assert service.heard(tmp_path) == ("but it has not said yet whether it is connected to Slack", False)


def test_PW_5_only_what_runs_can_be_connected(install, home, monkeypatch, capsys):
    """One in a terminal is connected, so the one in the background is refused and tries again and again."""
    assert install() == 0
    service.beat(home)(True)
    keeper = type(service.system(home)[0])
    monkeypatch.setattr(keeper, "state", lambda self: "activating")
    assert status(capsys) == (3, "Backread in the background: activating")


def test_PW_5_the_running_program_says_it(bot, server, line, home, monkeypatch):
    home.mkdir()
    listener = bot()
    web = slack.client(BOT, base_url=server.url)
    tell = service.beat(home)
    heard: list[bool] = []

    def beat(connected: bool) -> None:
        heard.append(connected)
        if len(heard) == 1:
            raise OSError(errno.ENOSPC, "No space left on device")  # and it says so again a moment later
        tell(connected)

    run = threading.Thread(target=slack.serve, args=(listener.flow, web, APP, lambda: None, beat, 0.02), daemon=True)
    run.start()
    assert line.wait(lambda: line.connections)
    for _ in range(200):
        if True in heard:
            break
        time.sleep(0.05)
    assert heard[0] is False and heard.index(True) > 0
    assert service.heard(home)[1]


def log(home: Path, **options) -> logging.Logger:
    logger = logging.Logger("test")
    logger.addHandler(journal.Brief(home, **options))
    return logger


def test_PW_5_the_same_trouble_is_one_line_an_hour(tmp_path, monkeypatch, capsys):
    now = [0.0]
    monkeypatch.setattr(journal.time, "monotonic", lambda: now[0])
    logger = log(tmp_path)
    for n in range(240):  # an hour offline
        now[0] += 15
        logger.error("Failed to check the current session (session id: %s, error: URLError)", f"ab12cd34-{n}")
        logger.error("Failed to reconnect\n(attempt: %s)", n)
    lines = capsys.readouterr().err.splitlines()
    assert [line[len("2026-12-24 01:02 ") :] for line in lines] == [
        "Failed to check the current session (session id: ab12cd34-0, error: URLError)",
        "Failed to reconnect (attempt: 0)",
    ]
    assert datetime.now() - datetime.strptime(lines[0][:16], "%Y-%m-%d %H:%M") < timedelta(minutes=2)
    now[0] += 3600
    logger.error("Failed to reconnect (attempt: 9)")
    [line] = capsys.readouterr().err.splitlines()
    assert line.endswith("Failed to reconnect (attempt: 9) (239 more times since the last line about this)")
    logger.warning("something else")
    assert "something else" in capsys.readouterr().err


def test_PW_5_two_mistakes_in_one_place_are_two(tmp_path, capsys):
    logger = log(tmp_path)
    for name in ("first", "second", "first"):
        try:
            {}[name]
        except KeyError:
            logger.exception("a card broke")
    said = capsys.readouterr().err
    assert (said.count("KeyError: 'first'\n"), said.count("KeyError: 'second'\n")) == (2, 2)  # its line, and the trace


@pytest.mark.parametrize(
    "why, lines",
    [
        (OSError(errno.ENOSPC, "No space left on device"), 1),
        (ConnectionError("no connection to Slack for ten minutes"), 1),
        (IncompleteRead(b"half"), 1),
        (type("SlackApiError", (Exception,), {})("ratelimited"), 1),
        (KeyError("a mistake of ours"), 0),
    ],
)
def test_PW_5_only_a_mistake_of_ours_has_a_traceback(tmp_path, capsys, why, lines):
    logger = log(tmp_path)
    try:
        raise why
    except Exception:
        logger.exception("this round failed")
    said = capsys.readouterr().err
    first, *rest = said.splitlines()
    if lines:
        assert not rest
    else:
        assert first.endswith("this round failed: KeyError: 'a mistake of ours'") and rest[0].startswith("Traceback")
    if isinstance(why, OSError) and why.errno:
        assert f"no room left on the disk that holds {tmp_path}" in first


def test_PW_5_two_mistakes_with_the_same_words_are_two(tmp_path, capsys):
    logger = log(tmp_path)

    def one():
        raise KeyError("x")

    def two():
        raise KeyError("x")

    for mistake in (one, two, one, lambda: two()):  # another way to the same place is the same mistake
        try:
            mistake()
        except KeyError:
            logger.exception("this round failed")
    assert capsys.readouterr().err.count("Traceback") == 2


def test_PW_5_a_log_on_a_full_disk_stops_nobody(tmp_path, monkeypatch, capsys):
    """What is full is the disk that the log is on as well."""
    logger = log(tmp_path)
    with monkeypatch.context() as full:
        full.setattr(sys, "stderr", Full())
        logger.error("no room")
    logger.error("no room")  # it was not said yet
    assert "no room" in capsys.readouterr().err


class Full:
    def write(self, _):
        raise OSError(errno.ENOSPC, "No space left on device")

    def flush(self):
        pass


def test_PW_5_the_log_is_cut_also_when_another_one_is_listening(home, monkeypatch, capsys):
    home.mkdir()
    (home / "service.log").write_text("a line\n" * 200_000)
    monkeypatch.setattr(cli, "ours", lambda file: file)
    with (home / "slack.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert main(["slack", "--owner", "U1"]) == 2
    assert (home / "service.log").stat().st_size <= journal.KEPT


def test_PW_5_the_log_does_not_grow_for_ever(tmp_path):
    """In a process of its own, whose output was opened without "append", as another system may do it."""
    file = tmp_path / "service.log"
    program = f"""
import logging, sys
from pathlib import Path
from backread import journal
journal.MOST, journal.KEPT = 5000, 1000
file = journal.ours(Path({str(file)!r}))
assert file
logging.basicConfig(handlers=[journal.Brief(Path("/h"), file)])
for n in range(400):
    logging.error("trouble of the kind " + "abcdefghij"[n % 10] * (n // 10 + 1))
print("the end", flush=True)
"""
    with file.open("w") as out:
        subprocess.run(
            [sys.executable, "-c", program],
            stdout=out,
            stderr=out,
            env=os.environ | {"PYTHONPATH": str(SRC)},
            check=True,
        )
    data = file.read_bytes()
    assert 900 < len(data) <= 5200 and b"\0" not in data  # the end of what was there is kept, and not much less
    assert data.endswith(b"the end\n") and data.startswith(b"20")  # a whole line


def test_PW_5_as_much_is_kept_as_is_said(tmp_path):
    file = tmp_path / "service.log"
    file.write_text("".join(f"{n:06}\n" for n in range(journal.MOST // 7 + 1)))
    journal.cut(file)
    kept = file.read_text().splitlines()
    assert journal.KEPT - 14 < file.stat().st_size <= journal.KEPT
    assert kept == [f"{n:06}" for n in range(journal.MOST // 7 + 1 - len(kept), journal.MOST // 7 + 1)]


def test_PW_5_somebody_elses_file_is_left_alone(tmp_path):
    (tmp_path / "service.log").write_text("x")
    assert journal.ours(tmp_path / "service.log") is None and journal.ours(tmp_path / "none") is None


def test_PW_5_a_short_log_is_not_touched(tmp_path):
    (tmp_path / "service.log").write_text("one\ntwo\n")
    journal.cut(tmp_path / "service.log")
    assert (tmp_path / "service.log").read_text() == "one\ntwo\n"
    journal.cut(tmp_path / "none")


# PW-6: what was saved is kept as long as the rest


def test_PW_6_saved_replies_go_when_they_are_old(used, desk, capsys):
    thread = used / "thread.jsonl"
    Terminal(thread).post({}, "a new one", "k1")
    old = {"key": "k2", "at": (NOW - timedelta(days=401)).isoformat(), "to": {}, "text": "an old one"}
    young = {"key": "k3", "at": (NOW - timedelta(days=399)).isoformat(), "to": {}, "text": "a younger one"}
    before = {"key": "k4", "to": {}, "text": "from before 017"}
    with thread.open("a") as out:
        out.write("\n".join(map(json.dumps, (old, young, before))) + '\n{"key": "half a li\n')
    assert main(["index", "--root", str(desk.root)]) == 0
    lines = [json.loads(line) for line in thread.read_text().splitlines()]
    assert [one.get("key") for one in lines] == ["k1", "k3", "k4", None]
    assert all(one["at"] for one in lines) and lines[-1]["cut short"] == '{"key": "half a li'
    assert stat.S_IMODE(thread.stat().st_mode) == 0o600
    assert Terminal(thread).find({}, "k3") and not Terminal(thread).find({}, "k2")
    stamp = thread.stat().st_mtime_ns
    main(["index", "--root", str(desk.root)])
    assert thread.stat().st_mtime_ns == stamp  # nothing to do


def test_PW_6_not_while_something_is_being_saved(used, desk):
    """Another terminal is adding a line, and a file that is written anew would lose it."""
    thread = used / "thread.jsonl"
    thread.write_text(json.dumps({"key": "k", "to": {}, "text": "from before"}) + "\n")
    done = threading.Event()
    with Store(used / "flow.db").only_sender():
        run = threading.Thread(target=lambda: (main(["index", "--root", str(desk.root)]), done.set()))
        run.start()
        assert not done.wait(1)
        Terminal(thread).post({}, "meanwhile", "k9")
    assert done.wait(20)
    assert Terminal(thread).find({}, "k9") and Terminal(thread).find({}, "k")


def test_PW_6_a_reply_with_strange_ends_of_lines(tmp_path):
    """`json.dumps` leaves these as they are, and `splitlines` takes them for the end of a line."""
    thread = tmp_path / "thread.jsonl"
    text = "one\u2028two\u0085three\x0cfour"
    Terminal(thread).post({}, text, "k1")
    thread.write_text(thread.read_text() + '{"key": "k2", "at": 5}\n')
    tidy(thread, NOW - timedelta(days=1))
    first, second = map(json.loads, thread.read_text().split("\n")[:2])
    assert first["key"] == "k1" and first["text"] == text and isinstance(second["at"], str)
    assert Terminal(thread).find({}, "k1") == "k1"


def test_PW_6_tidying_twice_changes_nothing(tmp_path):
    thread = tmp_path / "thread.jsonl"
    thread.write_text('{"key": "a"}\nnot json\n[1]\n"x"\n')
    tidy(thread, NOW - timedelta(days=1))
    once = thread.read_text()
    tidy(thread, NOW - timedelta(days=1))
    assert thread.read_text() == once and len(once.splitlines()) == 4


def test_the_flow_is_still_the_flow(used):
    """`used` leaves a question that failed, so the files these tests break are real ones."""
    assert [event.id for event, _ in Flow(Store(used / "flow.db"), None, "you", None, None).store.waiting()]
