"""The first hour with it: changes/012, specs/first-use."""

from __future__ import annotations

import os
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from slack_tools import mention

from backread import cli, index, look
from backread.cli import main
from backread.index import forget, refresh
from backread.look import Look, update
from backread.model import Outcome
from backread.pick import pick
from backread.store import Store

NOW = datetime.now(UTC)
SAID = "The login is slow because HASH_COST = 14."


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(mode=0o700)
    return tmp_path / "home"


@pytest.fixture
def login(desk, shop) -> str:
    """One past session about the login page of a repository."""
    shop.commit("start", login_py="HASH_COST = 14\n")
    when = NOW - timedelta(days=2)
    desk.session("login", when, ("user", "the login page is slow"), ("assistant", SAID), cwd=str(shop.root))
    return "login"


def ask(desk, command: str, question="why is the login page slow?", *more: str) -> int:
    return main([command, question, "--root", str(desk.root), *more])


def test_FU_1_what_is_not_kept_is_not_worked_on(home, desk, monkeypatch):
    seen = []
    monkeypatch.setattr(index, "redact", lambda text: seen.append(text) or text)
    monkeypatch.setattr(index, "terms", lambda text: seen.append(text) or [])
    desk.session("one", NOW, ("user", "quince"), ("tool", "a long log"), ("assistant", "so"), ("assistant", "Done."))
    update(home, desk.root)
    assert {"quince", "Done."} <= set(seen) and not {"a long log", "so"} & set(seen)


def test_FU_1_a_long_read_is_announced(home, desk, monkeypatch, capsys):
    for n in range(3):
        desk.session(f"s{n}", NOW, ("user", f"quince {n}"), ("assistant", "x" * 400))
    main(["index", "--root", str(desk.root)])
    assert "Reading" not in capsys.readouterr().err
    monkeypatch.setattr(index, "LONG", 1000)
    for n in range(3):
        desk.session(f"s{n}", NOW, ("user", f"quince {n}"), ("assistant", "y" * 500))
    main(["pick", "quince", "--root", str(desk.root)])
    assert "Reading 3 past sessions that are new to me" in capsys.readouterr().err
    desk.session("s0", NOW, ("user", "quince"), ("assistant", "z" * 5000))
    main(["index", "--root", str(desk.root)])
    assert "Reading 1 past session" in capsys.readouterr().err


def test_FU_1_another_program_waits_and_says_so(home, desk, monkeypatch, capsys):
    monkeypatch.setattr(index, "SOON", 0.1)
    desk.session("one", NOW, ("user", "quince outage QX-77"), ("assistant", "Full disk."))
    update(home, desk.root)
    busy = sqlite3.connect(home / "index.db", check_same_thread=False)
    busy.execute("BEGIN IMMEDIATE")
    threading.Timer(1, busy.rollback).start()
    assert main(["pick", "QX-77", "--root", str(desk.root)]) == 0
    out, err = capsys.readouterr()
    assert "Found it" in out and "Another backread is reading your past sessions. Waiting for it." in err


TROUBLE = {
    "missing": "Claude Code was not found",
    "logged out": "Not logged in",
    "limit": "hit your session limit",
    "offline": "Unable to connect",
    "too old": "unknown option",
    "not allowed": "Claude Code could not be started: [Errno 13] Permission denied",
}


@pytest.fixture
def claude_is(play, monkeypatch):
    def one(trouble: str) -> None:
        said = {
            "logged out": "Not logged in · Please run /login",
            "limit": "You've hit your session limit · resets 3pm",
            "offline": "API Error: Unable to connect to API (ENOTFOUND)",
        }
        play.will(error={"type": "result", "subtype": "success", "is_error": True, "result": said.get(trouble)})
        program = Path(os.environ["PATH"].split(os.pathsep)[0]) / "claude"
        if trouble == "missing":
            only_git = program.parent.with_name("only-git")
            only_git.mkdir()
            (only_git / "git").symlink_to(subprocess.check_output(["which", "git"], text=True).strip())
            monkeypatch.setenv("PATH", str(only_git))
        if trouble == "not allowed":
            program.with_name("git").symlink_to(subprocess.check_output(["which", "git"], text=True).strip())
            monkeypatch.setenv("PATH", str(program.parent))
            program.chmod(0o644)
        if trouble == "too old":
            program.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(\"error: unknown option '--json-schema'\")\n")

    return one


@pytest.mark.parametrize("trouble", TROUBLE)
@pytest.mark.parametrize("command", ["check", "draft"])
def test_FU_2_the_reason_comes_first_and_nothing_is_asked(home, desk, login, play, claude_is, capsys, trouble, command):
    claude_is(trouble)
    assert ask(desk, command) != 0
    out, err = capsys.readouterr()
    said = [line for line in (out + err).splitlines() if line and not line.startswith("Looking")]
    assert said[0].startswith("I could not check this: ") and TROUBLE[trouble] in said[0], said
    assert "Which one" not in out and "Closest past sessions" not in out
    assert len(play.runs) <= 1


@pytest.mark.parametrize("command", ["check", "draft"])
def test_FU_2_also_when_no_past_session_is_used(home, desk, login, shop, play, claude_is, capsys, monkeypatch, command):
    """No word fits any of them, or none is to be used. A failure is still not "nothing found"."""
    claude_is("logged out")
    monkeypatch.chdir(shop.root)
    for more in ([], ["--start", "fresh"]):
        assert ask(desk, command, "zebra stripes quagga", *more) != 0
        out, err = capsys.readouterr()
        said = "\n".join(line for line in (out + err).splitlines() if line and not line.startswith("Looking"))
        assert said.startswith("I could not check this: Claude Code says: Not logged in"), said
        assert "found nothing" not in said and "Nothing was found" not in said and "Still open" not in said


ONCE = {
    "it tried and failed": {"subtype": "error_max_structured_output_retries", "is_error": True},
    "cut off": '{"type": "result", "sub',
    "killed": None,
    "a list": "[]",
    "nothing": "",
}


@pytest.mark.parametrize("how", ONCE)
def test_FU_2_what_only_failed_this_time_leaves_the_choice(home, desk, login, play, capsys, how):
    program = Path(os.environ["PATH"].split(os.pathsep)[0]) / "claude"
    if how == "killed":
        program.write_text(f"#!{sys.executable}\nimport os\nos.kill(os.getpid(), 9)\n")
    elif isinstance(ONCE[how], str):
        program.write_text(f"#!{sys.executable}\nprint({ONCE[how]!r}, end='')\n")
    else:
        play.will(error=ONCE[how])
    assert ask(desk, "check") == 3
    said = capsys.readouterr().out
    assert said.startswith("I could not ask the model") and "the login page is slow" in said
    assert ("broke off" in said) == (how != "it tried and failed")


def test_FU_2_what_claude_code_says_is_quoted_and_masked(home, desk, login, play, capsys):
    program = Path(os.environ["PATH"].split(os.pathsep)[0]) / "claude"
    secret = "ghp_" + "a1B2" * 9
    program.write_text(f"#!{sys.executable}\nprint('Credit balance is too low {secret}')\nraise SystemExit(1)\n")
    assert ask(desk, "check") == 2
    said = capsys.readouterr().err
    assert "Credit balance is too low" in said and secret not in said
    play.will(error={"subtype": "success", "is_error": True, "result": f"seen {secret}"})
    program.write_text(program.read_text())
    for reply in ({"is_error": True, "result": f"seen {secret}"}, {"is_error": False, "result": f"seen {secret}"}):
        program.write_text(f"#!{sys.executable}\nimport json\nprint(json.dumps({reply!r}))\n")
        ask(desk, "check")
        out, err = capsys.readouterr()
        assert "seen " in out + err and secret not in out + err


@pytest.mark.parametrize("trouble", TROUBLE)
def test_FU_2_in_slack_too(home, desk, login, play, bot, server, claude_is, trouble):
    claude_is(trouble)
    one = bot(play.claude)
    one.flow.look = Look(home, desk.root, play.claude, play.claude, lambda found: "")
    one.handle("events_api", mention("<@B1> why is the login page slow?"))
    one.flow.work()
    [told] = server.to_owner()
    assert told["text"].startswith("I could not check this: ") and TROUBLE[trouble] in told["text"]
    assert "choose" not in str(told["blocks"])


def test_FU_2_one_bad_answer_still_leaves_the_choice(home, desk, login, play, bot, server, capsys, monkeypatch):
    play.will(verdicts=[{}])
    assert ask(desk, "check") == 3
    said = capsys.readouterr().out
    reason = "I could not ask the model which past session fits"
    assert said.startswith(reason) and "goes by the words alone" in said and "the login page is slow" in said
    one = bot(play.claude)
    one.flow.look = Look(home, desk.root, play.claude, play.claude, lambda found: "")
    one.handle("events_api", mention("<@B1> why is the login page slow?"))
    one.flow.work()
    assert reason in str(server.to_owner()[-1]["blocks"])
    [event] = one.flow.store.events("choosing")
    assert not one.flow.chosen(event.id, "", "U1") and one.flow.store.events("new")[0].message is None
    play.will()
    one.flow.work()
    assert reason not in str(server.to_owner()[-1]["blocks"])  # said once
    monkeypatch.setattr("builtins.input", lambda *_: "")
    play.will(verdicts=[{}])
    ask(desk, "draft")
    assert capsys.readouterr().out.count(reason) == 1


def test_FU_2_no_answer_in_time_is_not_a_broken_program(home, desk, login, play):
    slow = look.ClaudeCode(home / "work", timeout=0.001)
    found = Look(home, desk.root, slow, slow, lambda result: "")("why is the login page slow?", None)
    assert found.options and "no answer within" in found.aside


def test_FU_3_a_broken_file_can_be_put_aside(home, desk, capsys):
    desk.session("good", NOW, ("user", "quince"), ("assistant", "Done."))
    bad = desk.root / "p" / "bad-1.jsonl"
    bad.write_text("not a session\n" * 5)
    assert ask(desk, "pick", "zebra stripes") == 2
    said = capsys.readouterr().out
    assert "bad-1" in said and "backread forget bad-1" in said
    assert main(["forget", "bad-1"]) == 0
    assert "Forgotten" in capsys.readouterr().out
    assert ask(desk, "pick", "zebra stripes") == 0
    bad.write_text("still not a session\n" * 6)
    assert ask(desk, "pick", "zebra stripes") == 0
    assert "No past session covers this" in capsys.readouterr().out
    assert main(["index", "--root", str(desk.root)]) == 0
    assert "0 unreadable" in capsys.readouterr().out


def test_FU_2_a_look_that_failed_is_said_once(home, desk, login, shop, play, capsys, monkeypatch):
    monkeypatch.chdir(shop.root)
    play.will(sessions=["none"], findings=[], sentences=[])
    ask(desk, "check", "zebra stripes quagga")
    out, err = capsys.readouterr()
    said = out + err
    assert "No past session covers this" in said and said.count("I could not look for sessions that say it") == 1


def test_FU_2_going_by_words_is_said_even_when_nothing_fits(home, desk, login, play, claude_is, capsys):
    claude_is("logged out")
    question = "slow " + " ".join(f"zebra{n}" for n in range(20))  # one word in common, too little to show
    reason = "I could not ask the model which past session fits (Claude Code says: Not logged in"
    assert ask(desk, "pick", question, "--judge", "claude") == 0
    said = capsys.readouterr().out
    assert reason in said and "No past session covers this" in said
    (desk.root / "p" / "bad-1.jsonl").write_text("not a session\n" * 5)
    assert ask(desk, "pick", question, "--judge", "claude") == 2
    said = capsys.readouterr().out
    assert reason in said and "this is not a no" in said


def test_FU_2_a_long_question_does_not_push_the_reason_out(home, desk, login, play, bot, server):
    play.will(verdicts=[{}])
    one = bot(play.claude)
    one.flow.look = Look(home, desk.root, play.claude, play.claude, lambda found: "")
    one.handle("events_api", mention("<@B1> why is the login page slow? " + "at frame 7 " * 400))
    one.flow.work()
    said = str(server.to_owner()[-1]["blocks"])
    assert "I could not ask the model" in said and "it is not certain" in said


def test_FU_3_only_that_one(home, desk):
    for name in ("bad-1", "bad-2"):
        (desk.root / "p").mkdir(parents=True, exist_ok=True)
        (desk.root / "p" / f"{name}.jsonl").write_text("not a session\n" * 5)
    update(home, desk.root)
    forget(home / "index.db", "bad-1")
    found = pick(home / "index.db", "zebra", NOW)
    assert found.outcome is Outcome.FAILED and "bad-2" in found.error and "bad-1" not in found.error


def test_FU_3_whatever_it_calls_itself_later(home, desk, capsys):
    (desk.root / "p").mkdir(parents=True, exist_ok=True)
    (desk.root / "p" / "copy-1.jsonl").write_text("not a session\n" * 5)
    update(home, desk.root)
    main(["forget", "copy-1"])
    good = desk.session("other-id", NOW, ("user", "quagga report"), ("assistant", "Done."))
    good.rename(good.with_name("copy-1.jsonl"))
    assert update(home, desk.root).read == 0
    ask(desk, "pick", "quagga report")
    assert "No past session" in capsys.readouterr().out
    main(["forget", "third-id"])  # and the other way round: by the id that is written inside
    desk.session("third-id", NOW, ("user", "quagga report"), ("assistant", "Done."))
    (desk.root / "p" / "third-id.jsonl").rename(desk.root / "p" / "a-copy.jsonl")
    assert update(home, desk.root).read == 0


def test_FU_3_many_are_counted(home, desk):
    (desk.root / "p").mkdir(parents=True, exist_ok=True)
    for n in range(5):
        (desk.root / "p" / f"bad-{n}.jsonl").write_text("not a session\n" * 5)
    update(home, desk.root)
    said = pick(home / "index.db", "zebra", NOW).error
    assert "5 session files" in said and "bad-0, bad-1, bad-2 and 2 more" in said


def test_FU_3_the_advice_says_when_an_answer_would_go_with_it(home, desk, capsys):
    path = desk.session("login", NOW, ("user", "quince"), ("assistant", "Done."))
    update(home, desk.root)
    path.write_text("damaged\n" * 5)
    ask(desk, "pick", "zebra stripes")
    assert "with what was read from it before" in capsys.readouterr().out
    main(["index", "--root", str(desk.root)])
    assert "with what was read from it before" in capsys.readouterr().out


def test_FU_4_the_terminal_does_not_count(home, desk, play, monkeypatch, capsys):
    desk.session("quince", NOW, ("user", "quince"), ("assistant", "Done."))
    monkeypatch.setattr("builtins.input", lambda *_: "")
    for _ in range(25):
        Store(home / "flow.db").take(os.urandom(4).hex(), "earlier", {"file": "t"}, None)
    play.will()
    ask(desk, "draft", "zebra stripes")
    said = capsys.readouterr().out
    assert "questions in a day" not in said and "No past session covers this" in said


def test_FU_5_the_ids_to_choose_from_are_there(home, desk, login, play, capsys):
    play.will(verdicts=[{"candidate": "A", "answers": "partly", "quote": "", "reason": "maybe"}])
    assert ask(desk, "check") == 3
    said = capsys.readouterr().out
    assert "session: login" in said and "--session" in said


@pytest.mark.parametrize("command", ["pick", "check", "draft"])
def test_FU_5_an_empty_question_is_refused(home, desk, play, capsys, command):
    with pytest.raises(SystemExit) as stop:
        ask(desk, command, "  ")
    assert stop.value.code == 2 and "the question is empty" in capsys.readouterr().err
    assert play.runs == [] and not (home / "index.db").exists()


def test_FU_5_fewer_than_thirty_days_is_refused(home, desk, capsys):
    with pytest.raises(SystemExit):
        main(["index", "--root", str(desk.root), "--keep-days", "5"])
    assert "at least 30" in capsys.readouterr().err
    assert look.keep_for(home) == timedelta(days=365)


def test_FU_5_sessions_are_where_claude_code_keeps_them(home, desk, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "elsewhere"))
    desk.session("one", NOW, ("user", "quince"), ("assistant", "Done."))
    (tmp_path / "elsewhere").mkdir()
    desk.root.rename(tmp_path / "elsewhere" / "projects")
    assert main(["index"]) == 0
    assert "1 read" in capsys.readouterr().out


def test_FU_5_no_git_is_not_no_repository(home, desk, login, play, tmp_path, monkeypatch):
    (tmp_path / "empty").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    found = Look(home, desk.root, play.claude, play.claude, lambda result: "", repo=tmp_path)("why?", "login")
    assert found.aside == "git was not found, so I did not look."


def test_FU_5_what_takes_long_is_named_and_all_of_it_is_paid(home, desk, login, play, capsys):
    good = {"candidate": "A", "answers": "yes", "quote": "because HASH_COST = 14", "reason": "same"}
    proof = [{"entry": "E1", "quote": "HASH_COST = 14"}]
    play.will(
        ("read_file", {"path": "login.py"}), verdicts=[good],
        claims=[{"text": "The cost is 14", "quote": "HASH_COST = 14", "recheck": "", "claim": "C1", "now": "holds",
                 "evidence": proof}],
    )  # fmt: skip
    assert ask(desk, "check") == 0
    out, err = capsys.readouterr()
    assert "Looking for the past session" in err and "Checking" in err
    assert len(play.runs) == 3 and "$0.03" in out


def test_FU_5_a_check_that_broke_off_is_not_a_success(home, desk, login, play, capsys, monkeypatch):
    play.will(claims=[{"text": "The cost is 14", "quote": "HASH_COST = 14", "recheck": ""}])
    real = look.investigate

    def broken(*args, **more):
        play.will(error={"is_error": True, "result": "You've hit your session limit"})
        return real(*args, **more)

    monkeypatch.setattr(look, "investigate", broken)
    assert ask(desk, "check", "why is the login page slow?", "--session", "login") == 2
    assert "session limit" in capsys.readouterr().out


def test_FU_5_an_answer_in_the_wrong_shape_is_not_a_success(home, desk, login, play, capsys):
    wrong = [{"text": "The cost is 14", "quote": "HASH_COST = 14", "recheck": "", "now": "holds"}]
    for looked in ([], [("read_file", {"path": "login.py"})]):
        play.will(*looked, claims=wrong)
        assert ask(desk, "check", "why is the login page slow?", "--session", "login") == 2
        said = capsys.readouterr().out
        assert said.startswith("I could not check this: the model's answer had the wrong shape")
        assert said.count("wrong shape") == 1 and ("1 look-ups" in said) == bool(looked)


def test_FU_1_whoever_waits_can_still_be_stopped(home, desk):
    desk.session("one", NOW, ("user", "quince"), ("assistant", "Done."))
    update(home, desk.root)
    busy = sqlite3.connect(home / "index.db")
    busy.execute("BEGIN IMMEDIATE")
    env = os.environ | {"PYTHONPATH": str(Path(index.__file__).parents[1])}
    for command in (["pick", "quince", "--root", str(desk.root)], ["forget", "one"]):
        with (home / "said").open("w+") as said:
            waiting = subprocess.Popen([sys.executable, "-m", "backread.cli", *command], env=env, stderr=said)
            for _ in range(80):
                if "Waiting for it" in (home / "said").read_text():
                    break
                time.sleep(0.1)
            waiting.send_signal(signal.SIGINT)
            try:
                assert waiting.wait(8) != 0
            finally:
                waiting.kill()
        assert "Waiting for it" in (home / "said").read_text()
    busy.rollback()


def test_FU_1_other_troubles_with_the_file_are_not_waited_for(home, desk):
    desk.session("one", NOW, ("user", "quince"), ("assistant", "Done."))
    other = sqlite3.connect(home / "index.db")
    other.execute("CREATE TABLE meta (a, b, c)")
    other.close()
    began = time.monotonic()
    with pytest.raises(sqlite3.OperationalError):
        update(home, desk.root)
    (home / "index.db").write_text("this is no database, and never was one\n" * 40)
    with pytest.raises(sqlite3.DatabaseError):
        update(home, desk.root)
    assert time.monotonic() - began < 1


def test_FU_1_nobody_waits_for_ever(home, desk, monkeypatch):
    desk.session("one", NOW, ("user", "quince"), ("assistant", "Done."))
    update(home, desk.root)
    monkeypatch.setattr(index, "SOON", 0.1)
    monkeypatch.setattr(index, "AT_MOST", 0.3)
    busy = sqlite3.connect(home / "index.db")
    busy.execute("BEGIN IMMEDIATE")
    assert "Another backread is busy" in look.freshen(home, desk.root)
    busy.rollback()


def test_FU_1_a_file_that_goes_while_it_is_read(home, desk, monkeypatch):
    desk.session("one", NOW, ("user", "quince"), ("assistant", "Done."))
    gone = desk.session("two", NOW, ("user", "medlar"), ("assistant", "Done."))
    real = index.read_session

    def read(file):
        gone.unlink(missing_ok=True)
        return real(file)

    monkeypatch.setattr(index, "read_session", read)
    done = update(home, desk.root)
    assert (done.read, done.unreadable) == (1, ())


def test_FU_1_a_first_read_that_is_stopped_is_simply_done_again(home, desk, monkeypatch):
    desk.session("one", NOW, ("user", "quince"), ("assistant", "Done."))
    desk.session("two", NOW, ("user", "medlar"), ("assistant", "Done."))
    real, read = index.read_session, []

    def dies(file):
        if read:
            raise KeyboardInterrupt
        read.append(file)
        return real(file)

    with monkeypatch.context() as stopped:
        stopped.setattr(index, "read_session", dies)
        with pytest.raises(KeyboardInterrupt):
            update(home, desk.root)
    assert pick(home / "index.db", "quince", NOW).outcome is Outcome.FAILED  # not a no
    assert refresh(home / "index.db", sorted(desk.root.glob("*/*.jsonl"))).read == 2


def test_FU_5_what_is_used_when_nothing_is_said():
    """These decide what a question may cost, so none of them changes by the way."""
    root = {"root": Path.home() / ".claude" / "projects"}
    limits = root | {"model": "sonnet", "max_calls": 30, "max_usd": 1.0, "minutes": 10}
    asked = limits | {"question": "why?", "session": None, "repo": None, "start": "note"}
    slack = limits | {"owner": "U1", "per_day": 20, "default_repo": None, "start": "note"}
    scored = {"report": None, "jobs": 4, "model": "sonnet", "runs": Path("docs/runs")}
    for argv, more in {
        ("pick", "why?"): root | {"question": "why?", "json": False, "judge": "rules", "model": "sonnet"},
        ("index",): root | {"keep_days": None},
        ("check", "why?"): asked,
        ("draft", "why?"): asked,
        ("waiting",): limits | {"repo": None},
        ("slack", "--owner", "U1"): slack,
        ("service", "install", "--owner", "U1"): slack | {"do": "install", "wait": 20},
        ("service", "status"): {"do": "status"},
        ("service", "remove"): {"do": "remove"},
        ("forget", "s1"): {"session": "s1"},
        ("eval",): scored | {"questions": Path("evals/tune.json"), "judge": "rules"},
        ("eval-check",): scored
        | {
            "cases": Path("evals/check-tune.json"),
            "starts": ["fresh", "note", "fork"],
            "max_usd": 1.0,
            "threads": False,
            "attack": False,
        },
    }.items():
        assert vars(cli._parsed(list(argv))) == {"command": argv[0]} | more
    given = ["--repo", "a", "--root", "b", "--model", "c", "--max-calls", "1", "--max-usd", "2.5", "--minutes", "0.5"]
    said = vars(cli._parsed(["check", "why?", "--start", "fork", "--session", "s", *given]))
    assert said == {
        "command": "check", "question": "why?", "start": "fork", "session": "s", "repo": Path("a"), "root": Path("b"),
        "model": "c", "max_calls": 1, "max_usd": 2.5, "minutes": 0.5,
    }  # fmt: skip


@pytest.mark.parametrize(("command", "told", "bare"), [
    ("", "index forget pick check draft waiting slack service eval eval-check", ""),
    ("service", "install status remove", ""),
    ("index", "--keep-days", "--root"),
    ("pick", "", "--json --root --judge --model"),
    ("check", "--session --repo --start --root --model --max-calls --max-usd --minutes", ""),
    ("draft", "--session --repo --start --root --model --max-calls --max-usd --minutes", ""),
    ("waiting", "--repo --root --model --max-calls --max-usd --minutes", ""),
    ("slack", "--owner --per-day --default-repo --start --root --model --max-calls --max-usd --minutes", ""),
    ("service install", "--owner --per-day --default-repo --start --root --model --max-calls --max-usd --minutes", ""),
    ("eval", "--jobs --runs", "--set --report --judge --model"),
    ("eval-check", "--max-usd --threads --attack --runs", "--set --starts --report --jobs --model"),
])  # fmt: skip
def test_FU_5_each_command_and_option_says_what_it_is_for(command, told, bare, monkeypatch, capsys):
    monkeypatch.setenv("COLUMNS", "300")
    monkeypatch.setenv("NO_COLOR", "1")
    with pytest.raises(SystemExit) as end:
        main([*command.split(), "--help"])
    said = capsys.readouterr().out
    assert end.value.code == 0 and said.startswith(f"usage: {f'backread {command}'.strip()} [-h]")
    names = dict(re.findall(r"^    ([a-z-]+) {2,}(\S+ \S+ \S+)", said, re.M))
    options = " ".join(said[said.index("options:") :].split())
    kinds = dict(re.findall(r" (--[a-z-]+)(?: [A-Z_]+| \{[^}]*\})?((?: (?!--?[a-z])\S+){3})?", options))
    del kinds["--help"]
    assert [name for name, words in {**names, **kinds}.items() if words] == told.split()
    assert [name for name, words in kinds.items() if not words] == bare.split()


@pytest.mark.parametrize("words", [
    "", "service", "slack", "service install", "check", "pick why? --judge me", "check why? --start over",
])  # fmt: skip
def test_FU_5_what_is_missing_or_wrong_is_said(words, capsys):
    with pytest.raises(SystemExit) as end:
        main(words.split())
    assert end.value.code == 2 and "error: " in capsys.readouterr().err
