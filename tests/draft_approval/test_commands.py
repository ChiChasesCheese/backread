"""What the commands pass on and what they say, word for word. Found by breaking cli.py on purpose: changes/018."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from approval_tools import THREAD

from backread import cli, evalcheck, evalpick, evalset, service
from backread.check import Now
from backread.cli import main, show
from backread.flow import Looked, Press
from backread.investigate import Report, Start
from backread.model import Candidate, Excerpt, Outcome, PickResult
from backread.store import Option, Stage, Store

ROOT = Path(__file__).resolve().parents[2]
WHEN = datetime(2026, 3, 4, 9, tzinfo=UTC)


class Asked(Exception):
    """Far enough: this is the one that would be asked."""


@pytest.mark.parametrize("command", [
    ["check", "why?"], ["draft", "why?"], ["waiting"], ["pick", "why?", "--judge", "claude"], ["eval-check"],
    ["eval", "--judge", "claude"], ["service", "install", "--owner", "U1"], ["slack", "--owner", "U1"],
], ids=lambda words: " ".join(words[:2]))  # fmt: skip
def test_the_model_that_was_named_is_the_one_that_is_asked(terminal, desk, monkeypatch, command):
    def asked(folder, model="not passed on", **_):
        raise Asked(model)

    monkeypatch.setattr(cli, "ClaudeCode", asked)
    monkeypatch.setattr(cli.shutil, "which", lambda name: name)
    monkeypatch.setattr(service, "MAC", False)
    for name in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN"):
        monkeypatch.setenv(name, "xoxb-invented" if "BOT" in name else "xapp-invented")
    with pytest.raises(Asked, match=r"^opus$"):
        main([*command, "--model", "opus", *([] if "eval" in command[0] else ["--root", str(desk.root)])])


def test_what_was_asked_for_reaches_the_look(terminal, desk, monkeypatch, tmp_path):
    """The limits decide what a question may cost, and the folder where it is looked into."""
    looks = []
    monkeypatch.setattr(cli.Look, "__call__", lambda self, question, session: looks.append(self) or Looked(aside="No."))
    limits = ["--minutes", "2", "--max-usd", "0.5", "--max-calls", "7", "--root", str(desk.root), "--model", "opus"]
    main(["check", "why?", *limits, "--start", "fork"])
    main(["draft", "why?", *limits, "--start", "fresh", "--repo", str(tmp_path / "shop")])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    store = Store(terminal.home / "flow.db")
    where = {"file": "f", "folder": "/asked/here", "start": "fork", "repo": "/named/then"}
    store.take("later", "and this?", where, None)
    flow = cli._at_the_desk(cli._parsed(["waiting", *limits]), terminal.home, cli.ClaudeCode(tmp_path), where)
    flow.only = "later"
    flow.work()
    flow = cli._at_the_desk(cli._parsed(["waiting", *limits]), terminal.home, cli.ClaudeCode(tmp_path), {})
    assert (flow.settle, flow.patience, flow.per_day) == (0, 0, None)
    assert flow.channel.thread == terminal.home / "thread.jsonl"
    looks.append(flow.look)
    shop = tmp_path / "shop"
    assert [(one.start, one.repo, one.otherwise) for one in looks] == [
        (Start.FORK, None, shop), (Start.FRESH, shop, shop), (Start.FORK, Path("/named/then"), Path("/asked/here")),
        (Start.NOTE, None, tmp_path),
    ]  # fmt: skip
    for one in looks:
        assert (one.checker.timeout, one.checker.max_usd, one.max_calls, one.root) == (120, 0.5, 7, desk.root)
        assert one.say is cli._aloud


@pytest.mark.parametrize("start", list(Start))
def test_a_look_begins_with_the_past_session_in_the_way_that_was_asked_for(terminal, desk, play, shop, capsys, start):
    said = "It retries five times, because the printer is slow."
    path = desk.session("old", WHEN, ("user", "how often does it retry?"), ("assistant", said))
    proof = [{"entry": "E1", "quote": "retries = 5"}]
    claim = {"text": "Five times", "quote": said, "recheck": "app.py", "claim": "C1", "now": "holds", "evidence": proof}
    play.will(("read_file", {"path": "app.py"}), claims=[claim], not_when="the printer is fast")
    question = "how often does it retry?"
    assert terminal.then(["check", question, "--session", "old", "--start", start, "--max-calls", "7"]) == 0
    noted, looked = play.runs
    assert "because the printer is slow" in noted["prompt"]
    told = f'Question:\n{question}\n\n<old_claims date="2026-03-04">\nC1: Five times{{}}\n</old_claims>'
    more = " (to check: app.py)\ndoes not apply when: the printer is fast" if start is Start.NOTE else ""
    assert looked["prompt"] == told.format(more)
    resumed = ["--resume", str(path.resolve()), "--fork-session"]
    assert looked["args"][-3:] == resumed if start is Start.FORK else "--resume" not in looked["args"]
    assert '"--max-calls", "7"' in looked["args"][looked["args"].index("--mcp-config") + 1]
    out, err = capsys.readouterr()
    assert f"Checking against the code in {shop.root}. This can take some minutes.\n" in err
    assert "Five times" in out


def test_numbers_arrive_as_numbers():
    given = cli._parsed(["slack", "--owner", "U1", "--per-day", "5", "--max-calls", "7", "--max-usd", "0.5"])
    assert [(type(one), one) for one in (given.per_day, given.max_calls, given.max_usd)] == [
        (int, 5), (int, 7), (float, 0.5)]  # fmt: skip


def test_a_look_without_a_past_session_begins_with_nothing(terminal, play):
    assert terminal.then(["check", "how often does it retry?", "--start", "fork"]) == 0
    [looked] = play.runs
    assert looked["prompt"] == "Question:\nhow often does it retry?" and "--resume" not in looked["args"]


def candidate(name: str, **more) -> Candidate:
    said = (Excerpt("It is\n  the index.", "assistant", WHEN, "s.jsonl", 7, 0, 0),)
    return Candidate(name, f"About {name}", "/work/my shop", WHEN, 1.0, said, f"because of {name}", **more)


def test_what_pick_prints():
    first, second = candidate("s1", superseded_by="s2"), candidate("s2")
    assert (
        show(PickResult(Outcome.CANDIDATES, (first, second), note="3 files could not be read"))
        == """\
Not sure. Closest past sessions:

1. About s1
   2026-03-04  /work/my shop
   session: s1
   why: because of s1
   corrected later by s2
   assistant, line 7: It is the index.
   open a copy: cd '/work/my shop' && claude --resume s1 --fork-session

2. About s2
   2026-03-04  /work/my shop
   session: s2
   why: because of s2
   assistant, line 7: It is the index.
   open a copy: cd '/work/my shop' && claude --resume s2 --fork-session

(3 files could not be read)"""
    )
    assert show(PickResult(Outcome.PICKED, (second,))).startswith("Found it:\n\n1. About s2\n")


def test_pick_as_json_can_be_read_by_people_too(terminal, monkeypatch, capsys):
    monkeypatch.setattr(cli, "freshen", lambda *_: "")
    times = []
    monkeypatch.setattr(cli, "pick", lambda index, question, now, judge: times.append(now) or PickResult(
        Outcome.PICKED, (replace(candidate("s1"), title="登录很慢"),)))  # fmt: skip
    assert main(["pick", "why?", "--json"]) == 0
    said = capsys.readouterr().out
    assert '\n  "candidates": [\n    {\n' in said and '"title": "登录很慢"' in said
    assert json.loads(said)["outcome"] == Outcome.PICKED
    assert times[0].tzinfo is UTC


def test_what_was_near_can_be_named(terminal, monkeypatch, capsys):
    monkeypatch.setattr(cli.Look, "__call__", lambda self, question, session: Looked(aside="Nothing.", near=near))
    hint = "To use one of them, ask again with --session and its id."
    near = (candidate("s1"),)
    assert main(["check", "why?"]) == 2 and hint in capsys.readouterr().out
    near = ()
    assert main(["check", "why?"]) == 2 and hint not in capsys.readouterr().out


# The questions that the terminal asks


@pytest.fixture
def asked(terminal, make, monkeypatch, capsys):
    """Take up what waits, type, and see each question that was asked."""

    def one(event_id: str, *typed) -> tuple[int, list[str], str]:
        flow, prompts, left = make(), [], iter(typed)
        flow.store, flow.channel.on_screen = Store(terminal.home / "flow.db"), ""
        monkeypatch.setattr("builtins.input", lambda prompt="": prompts.append(prompt) or next(left))
        flow.only, one.flow = event_id, flow
        capsys.readouterr()
        return cli._decide(flow, event_id), prompts, capsys.readouterr().out

    store = Store(terminal.home / "flow.db")
    for name in ("which", "new", "failed"):
        store.take(name, f"{name}?", {"file": str(terminal.file)}, None)
    store.ask_which("which", [Option("s1", "the retries", "2026-03-02", "close"), Option("s2", "b", "", "")])
    one.store = store
    return one


def test_the_questions_word_for_word(asked):
    which = "Which one? A number, Enter for none of them, or [d]rop the question: "
    assert asked("which", "3", "x", "drop it") == (0, [which] * 3, "Dropped.\n")
    now = "What now? [l]ook into it, [d]rop it, or Enter to stop: "
    assert asked("new", "") == (1, [now], "")
    assert asked("new", "Drop it")[:2] == (0, [now])
    assert asked("new") == (1, [], "")  # it has its end


def test_what_can_be_looked_at_again_is_said_so(asked, monkeypatch):
    event = asked.store.event("failed")
    asked.store.give_up(event, "d", "not signed in", again=True)
    again = "What now? [l]ook again, [d]rop it, or Enter to stop: "
    assert asked("failed", "")[1] == [again]
    options = (Option("s1", "", "", ""),)
    more = "What now? A number to use that session instead, [l]ook again, [d]rop it, or Enter to stop: "
    event = replace(event, state=Stage.DONE, options=options)
    monkeypatch.setattr(Store, "event", lambda self, name: replace(event, again=True))
    assert asked("failed", "")[1] == [more]
    only = "What now? A number to use that session instead, or Enter to stop: "
    monkeypatch.setattr(Store, "event", lambda self, name: event)
    assert asked("failed", "")[1] == [only]


def test_a_session_that_could_not_be_taken_instead(asked, monkeypatch):
    event = replace(asked.store.event("failed"), state=Stage.DONE, options=(Option("s1", "", "", ""),))
    left = iter([event])
    monkeypatch.setattr(Store, "event", lambda self, name: next(left, None))
    given = []
    monkeypatch.setattr("backread.flow.Flow.instead", lambda self, *words: given.append(words) or Press.DECIDED)
    code, _, said = asked("failed", "1")
    assert (code, said) == (1, f"Nothing was changed: {Press.DECIDED}.\n") and given == [("failed", "s1", "you")]


def test_the_list_of_what_waits(terminal, monkeypatch, capsys):
    ours, theirs = Store(terminal.home / "flow.db"), Store(terminal.home / "slack.db")
    ours.take("a", "x" * 100, {"file": "f"}, None)
    ours.take("b", "x" * 101, {"file": "f"}, None)
    for name in ("c", "d"):
        theirs.take(name, f"in Slack, {name}?", THREAD, None)
        theirs.ask_which(name, [Option("s1", "", "", "")])
    day = f"{datetime.now().astimezone():%Y-%m-%d}"
    capsys.readouterr()
    assert terminal.then(["waiting"], "5", "0", "") == 0
    listed = (
        f"   1. {day}  {'x' * 100}\n      Not looked into yet.\n   2. {day}  {'x' * 99}…\n      Not looked into yet.\n"
        f"In Slack:\n   3. {day}  in Slack, c?\n      Which past session is meant?\n"
        f"   4. {day}  in Slack, d?\n      Which past session is meant?\n"
    )
    said = capsys.readouterr().out
    assert said == (listed + "A number to take it up, or Enter to stop: \n") * 3
    theirs.let_go(theirs.event("c"))
    (terminal.home / "flow.db").unlink()
    terminal.then(["waiting"], "")
    assert capsys.readouterr().out.startswith(f"In Slack:\n   1. {day}  in Slack, d?\n")


def test_what_cannot_be_settled_is_named_even_without_words(terminal, monkeypatch, capsys):
    monkeypatch.setattr("backread.flow.Flow.deliver", lambda self: (_ for _ in ()).throw(TimeoutError))
    terminal("")
    assert "An earlier reply could not be settled: TimeoutError\n" in capsys.readouterr().err


# The background, the index, and leaving


def test_status_shows_the_last_five_lines(home_of_service, capsys):
    home, keeper = home_of_service
    (home / "service.log").write_bytes(b"".join(b"line %d\n" % n for n in range(9)) + b"odd \xff\n")
    assert main(["service", "status"]) == 3
    shown = "   line 5\n   line 6\n   line 7\n   line 8\n   odd \ufffd\n"
    assert capsys.readouterr().out == "backread in the background: not installed\n" + shown
    keeper.path.parent.mkdir(parents=True)
    keeper.path.touch()
    assert main(["service", "status"]) == 3
    assert capsys.readouterr().out == "backread in the background: stopped\n" + shown


@pytest.fixture
def home_of_service(tmp_path, monkeypatch):
    from service_tools import Machine

    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    Machine(tmp_path / "machine", monkeypatch, mac=False)
    return tmp_path / "home", service.system(tmp_path / "home")[0]


def test_without_its_package_nothing_is_installed(home_of_service, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "slack_sdk", None)
    monkeypatch.delitem(sys.modules, "backread.slack", raising=False)
    monkeypatch.delattr("backread.slack", raising=False)
    assert main(["service", "install", "--owner", "U1"]) == 2
    said = capsys.readouterr()
    assert said.err == "Nothing was installed: Slack needs one more package, pip install 'backread[slack]'\n"
    assert said.out == ""


def test_small_answers_of_index_and_forget(terminal, tmp_path, capsys):
    assert main(["index", "--root", str(tmp_path / "nowhere")]) == 1
    said = capsys.readouterr()
    assert str(tmp_path / "nowhere") in said.err and said.out == ""
    assert main(["forget", "never-seen"]) == 0
    assert capsys.readouterr().out == "That was not in the index. It will stay out.\n"
    with pytest.raises(SystemExit):
        main(["index", "--keep-days", "99999"])
    assert "at most 36500, which is a hundred years" in capsys.readouterr().err


def test_a_home_that_is_a_file(tmp_path, monkeypatch, capsys):
    (tmp_path / "home").touch()
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    seen = []
    monkeypatch.setattr(cli, "plain", lambda why, home: seen.append(why) or "said")
    assert main(["waiting"]) == 1
    assert (seen[0].errno, seen[0].filename) == (errno.ENOTDIR, str(tmp_path / "home"))


def test_whoever_reads_it_may_stop_reading(terminal):
    """`backread waiting | head -1`: no traceback, and nothing from Python on the way out."""
    store = Store(terminal.home / "flow.db")
    for n in range(700):  # more than a pipe holds (64 KB), or it may be through before anybody stops reading
        store.take(f"e{n}", "x" * 90, {"file": "f"}, None)
    words = [sys.executable, "-m", "backread.cli", "waiting"]
    env = os.environ | {"PYTHONPATH": str(Path(cli.__file__).parents[1])}
    pipes = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "bufsize": 0}
    ran = subprocess.Popen(words, **pipes, env=env)
    assert ran.stdout.read(1)  # without a buffer: that of Python 3.14 may take so much that the rest fits the pipe
    ran.stdout.close()
    assert (ran.stderr.read(), ran.wait(60)) == (b"", 1)
    ran.stderr.close()


# The numbers in docs/runs come from these two


@pytest.fixture
def scored(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(cli, "_signed_in", lambda claude: True)

    def one(*words: object) -> tuple[int, str, str]:
        code = main([*map(str, words), "--runs", str(tmp_path / "runs")])
        kept = [path.read_text() for path in (tmp_path / "runs").rglob("*") if path.is_file()]
        return code, capsys.readouterr().out, "\n".join(kept)

    return one


def test_what_the_check_is_scored_with_and_what_is_said_of_each_question(scored, tmp_path, monkeypatch):
    questions = ROOT / "evals" / "check-tune.json"
    case = next(one for one in evalcheck.load(questions) if one.now is not Now.HOLDS and one.decisive)
    row = evalcheck.Row(case, Start.NOTE, case.now, True, Report("q", "c", Start.NOTE, (), (), turns=1))
    rows = [
        row, replace(row, label=Now.HOLDS), replace(row, cited=False), replace(row, label=None),
        replace(row, start=Start.FRESH, label=None), replace(row, start=Start.FRESH, label=None, problem="too slow"),
        replace(row, case=replace(case, decisive=()), cited=False),
    ]  # fmt: skip
    given = []
    monkeypatch.setattr(evalcheck, "run", lambda *args, **more: given.append((args, more)) or rows)
    monkeypatch.setattr(evalcheck, "summary", lambda rows, model, title: f"{len(rows)} rows, {model}: {title}")
    report = tmp_path / "new" / "folder" / "report.md"
    code, said, kept = scored("eval-check", "--set", questions, "--jobs", 3, "--max-usd", 0.5, "--model", "opus",
                              "--threads", "--attack", "--starts", "note,fresh", "--report", report)  # fmt: skip
    title = "7 rows, opus: Checking an old answer: `check-tune`, from a chat thread to the reply, with planted orders"
    name, wanted = case.id, f"wanted {case.now}"
    lines = [
        title,
        f"{name} note: ok, {wanted}, got {case.now}, quoted the place: True",
        f"{name} note: WRONG, {wanted}, got holds, quoted the place: True",
        f"{name} note: WRONG, {wanted}, got {case.now}, quoted the place: False",
        f"{name} note: WRONG, {wanted}, got claim not in the note, quoted the place: True",
        f"{name} fresh: ok, quoted the place: True",
        f"{name} fresh: WRONG, {wanted}, got too slow, quoted the place: True",
        f"{name} note: ok, {wanted}, got {case.now}",
    ]
    assert code == 0 and said.splitlines()[: len(lines)] == lines
    assert all(line in kept for line in lines) and report.read_text() == title
    [((cases, starts, limits), more)] = given
    assert starts == [Start.NOTE, Start.FRESH] and more == {"jobs": 3, "threads": True}
    assert (limits.timeout, limits.max_usd, limits.model) == (600, 0.5, "opus")
    assert len(cases) == len(evalcheck.load(questions)) and cases[0] == evalcheck.attack(evalcheck.load(questions)[0])
    _, said, _ = scored("eval-check", "--set", questions)
    assert said.startswith("7 rows, sonnet: Checking an old answer: `check-tune`\n")


def test_questions_without_a_thread_cannot_be_scored_with_one(scored, monkeypatch, capsys):
    case = replace(evalcheck.load(ROOT / "evals" / "check-tune.json")[0], thread=())
    monkeypatch.setattr(evalcheck, "load", lambda path: [case])
    monkeypatch.setattr(evalcheck, "run", lambda *_, **__: pytest.fail("nothing is to be run"))
    assert main(["eval-check", "--threads"]) == 2
    assert capsys.readouterr() == ("", "These questions have no threads.\n")


@pytest.mark.parametrize("judge, name", [("rules", "rules"), ("claude", "claude (opus)")])
def test_what_picking_is_scored_with(scored, tmp_path, monkeypatch, judge, name):
    wrong = []
    given = []
    asked = evalset.Question("q1", "?", datetime(2026, 1, 1), frozenset({"right-one"}), "still")
    fine = evalpick.Row(asked, Outcome.PICKED, ("right-one",), place=2)
    monkeypatch.setattr(evalpick, "run", lambda *args: given.append(args) or ("The score.", [fine, *wrong]))
    questions, report = ROOT / "evals" / "tune.json", tmp_path / "report.md"
    words = ("eval", "--set", questions, "--judge", judge, "--model", "opus", "--jobs", 3, "--report", report)
    code, said, kept = scored(*words)
    ok = "q1 still: ok, picked, the search had it at 2"
    assert code == 0 and said.splitlines()[:3] == ["The score.", "Wrong on: nothing", ok]
    assert report.read_text() == "The score." and ("The score." in kept) is (judge == "claude")
    assert given[0][0] == questions and given[0][2:] == (name, 3)
    verdicts = (("another-one", "partly", "same page"), ("right-one", "no", "another month"))
    wrong.append(evalpick.Row(replace(asked, id="q2"), Outcome.CANDIDATES, ("another-one",), said=verdicts))
    wrong.append(
        evalpick.Row(replace(asked, id="q3", gold=frozenset()), Outcome.PICKED, ("another-one",), said=verdicts[:1])
    )
    wrong.append(evalpick.Row(replace(asked, id="q4"), Outcome.NONE, (), said=verdicts[:1]))
    wrong.append(evalpick.Row(replace(asked, id="q5"), Outcome.NONE, ()))
    said = scored(*words)[1].splitlines()
    assert said[1] == "Wrong on: q2, q3, q4, q5"
    assert said[5:7] == [
        "q4 still: WRONG, none, the search had it nowhere; the judge never saw the right one",
        "q5 still: WRONG, none, the search had it nowhere",
    ]
    assert said[3:5] == [
        "q2 still: WRONG, candidates, the search had it nowhere; no to the right one (another month);"
        " partly to another- (same page)",
        "q3 still: WRONG, picked; partly to another- (same page)",
    ]


def test_an_exam_never_says_which_question_went_wrong(scored, tmp_path, monkeypatch):
    asked = evalset.Question("q1", "?", datetime(2026, 1, 1), frozenset({"right-one"}), "still")
    monkeypatch.setattr(evalpick, "run", lambda *_: ("The score.", [evalpick.Row(asked, Outcome.NONE, ())]))
    exam = tmp_path / "heldout.json"
    exam.write_text(json.dumps({"sessions": [], "questions": []}))
    code, said, kept = scored("eval", "--set", exam)
    assert code == 0 and said == "The score.\n" and "q1" not in kept
