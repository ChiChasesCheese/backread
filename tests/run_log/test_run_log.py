"""A run that nobody can see is a run that can be left out."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

from backread import cli, evalcheck, evalpick, runlog
from backread.cli import main

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "evals" / "check-tune.json"


@pytest.fixture(autouse=True)
def at_home(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)


def few(source: Path, to: Path, how_many: int = 2) -> Path:
    """The first few questions, under another name."""
    data = json.loads(source.read_text(encoding="utf-8"))
    if isinstance(data, list):
        data = data[:how_many]
    else:
        data["questions"] = data["questions"][:how_many]
    to.write_text(json.dumps(data), encoding="utf-8")
    return to


def only(runs: Path) -> tuple[dict, str]:
    [folder] = runs.iterdir()
    output = folder / "output.txt"
    return json.loads((folder / "run.json").read_text()), output.read_text() if output.exists() else ""


def test_RL_1_a_scored_run_leaves_everything_needed_to_repeat_it(play, tmp_path, capsys):
    play.will()
    cases = few(CHECK, tmp_path / "check-tune.json")
    assert main(["eval-check", "--set", str(cases), "--starts", "note", "--runs", "runs"]) == 0
    run, output = only(tmp_path / "runs")
    assert output == capsys.readouterr().out and "old claim labelled right" in output
    for case in evalcheck.load(cases):  # the right ones too: a list of the wrong ones cannot be checked
        assert f"{case.id} note: WRONG, wanted {case.now}, got claim not in the note" in output
    assert datetime.fromisoformat(run["started"]) <= datetime.fromisoformat(run["ended"]) and run["finished"]
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
    assert run["commit"] == head.stdout.strip() and run["uncommitted_changes"] in (True, False)
    assert run["command"] == "backread eval-check --set ~/check-tune.json --starts note --runs runs"
    assert (run["questions"], run["set"], run["count"]) == ("check-tune.json", "tuning", 2)
    assert len(run["questions_sha256"]) == 64
    assert run["claude_code"] == "9.9.9 (Claude Code)" and run["models"] == ["sonnet-1-2-3"]
    assert run["calls"] == len(play.runs) == 5  # is it signed in, then a note and a check for each
    assert run["usd"] == 0.05 and run["failed_calls"] == 0
    assert run["python"] and run["system"]


def test_RL_1_a_call_that_fails_is_counted(play, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_signed_in", lambda claude: True)
    play.will(error={"is_error": True, "result": "the limit is reached", "total_cost_usd": 0.02})
    cases = few(CHECK, tmp_path / "check-tune.json")
    main(["eval-check", "--set", str(cases), "--starts", "note", "--runs", "runs"])
    run, _ = only(tmp_path / "runs")
    assert (run["calls"], run["failed_calls"], run["usd"], run["models"]) == (2, 2, 0.04, None)


def test_RL_1_the_rules_are_recorded_on_an_exam_and_not_while_tuning(tmp_path):
    for name in ("tune.json", "fresh-exam.json"):
        main(["eval", "--set", str(few(ROOT / "evals" / "tune.json", tmp_path / name, 5)), "--runs", "runs"])
    run, output = only(tmp_path / "runs")
    assert (run["questions"], run["set"], run["calls"], run["claude_code"]) == ("fresh-exam.json", "held-out", 0, None)
    assert "Picking a past session" in output


def test_RL_1_what_cannot_be_found_out_is_left_open(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))  # no git here
    main(["eval", "--set", str(few(ROOT / "evals" / "tune.json", tmp_path / "exam.json", 5)), "--runs", "runs"])
    run, _ = only(tmp_path / "runs")
    assert run["finished"] and run["commit"] is None and run["uncommitted_changes"] is None


def test_RL_1_two_runs_in_one_second_do_not_get_in_each_others_way(tmp_path, monkeypatch):
    class Stopped(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 22, 23, 21, 52, tzinfo=tz)

    monkeypatch.setattr(runlog, "datetime", Stopped)
    exam = few(ROOT / "evals" / "tune.json", tmp_path / "exam.json", 5)
    for _ in range(3):
        assert main(["eval", "--set", str(exam), "--runs", "runs"]) == 0
    names = sorted(path.name for path in (tmp_path / "runs").iterdir())
    first = "2026-12-22T232152Z-pick-exam"
    assert names == [first, f"{first}-2", f"{first}-3"]
    assert all((tmp_path / "runs" / name / "output.txt").is_file() for name in names)


def test_RL_2_a_run_that_breaks_is_on_record(tmp_path, monkeypatch):
    monkeypatch.setattr(evalpick, "run", lambda *a: [][0])
    exam = few(ROOT / "evals" / "tune.json", tmp_path / "exam.json")
    with pytest.raises(IndexError):
        main(["eval", "--set", str(exam), "--runs", "runs"])
    run, _ = only(tmp_path / "runs")
    assert not run["finished"] and run["stopped_by"] == "IndexError" and run["ended"]


def test_RL_2_a_run_that_is_killed_is_on_record(tmp_path):
    exam = few(ROOT / "evals" / "tune.json", tmp_path / "exam.json")
    stuck = (
        "import sys, time; from backread import cli, evalpick; evalpick.run = lambda *a: time.sleep(60); "
        f"cli.main(['eval', '--set', {str(exam)!r}, '--runs', 'runs'])"
    )
    child = subprocess.Popen([sys.executable, "-c", stuck], env=os.environ | {"PYTHONPATH": str(ROOT / "src")})
    try:
        for _ in range(200):
            if list(tmp_path.glob("runs/*/run.json")):
                break
            time.sleep(0.05)
        time.sleep(0.2)
    finally:
        child.send_signal(signal.SIGKILL)
        child.wait()
    run, _ = only(tmp_path / "runs")
    assert not run["finished"] and run["ended"] is None


def test_RL_3_an_exam_leaves_totals_only(play, tmp_path, monkeypatch, capsys):
    play.will()
    exam = few(CHECK, tmp_path / "exam.json")
    cases = evalcheck.load(exam)
    main(["eval-check", "--set", str(exam), "--starts", "note", "--threads", "--attack", "--runs", "runs"])
    picks = few(ROOT / "evals" / "tune.json", tmp_path / "exam-picks.json", 9)
    main(["eval", "--set", str(picks), "--judge", "claude", "--runs", "runs"])

    def breaks(*_):
        raise ValueError(f"no answer for {cases[0].id}: {cases[0].question}")

    monkeypatch.setattr(evalcheck, "summary", breaks)
    with pytest.raises(ValueError, match="no answer"):
        main(["eval-check", "--set", str(exam), "--starts", "fresh", "--runs", "runs"])
    kept = [path.read_text() for path in (tmp_path / "runs").rglob("*") if path.is_file()]
    assert len(kept) == 5  # the broken one printed nothing
    secret = [one for case in cases for one in (case.id, case.question, case.mention)]
    secret += [one for q in json.loads(picks.read_text())["questions"] for one in (q["id"], q["text"])]
    assert not [one for one in secret if any(one in text for text in kept)]


def test_RL_4_every_run_is_in_the_log_and_every_link_works():
    runs = ROOT / "docs" / "runs"
    log = (runs / "README.md").read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)#]+)", log)
    assert not [link for link in links if not link.startswith("https:") and not (runs / link).exists()]
    folders = {path.name for path in runs.iterdir() if path.is_dir()}
    assert folders and folders == {link.split("/")[0] for link in links if link.split("/")[0] in folders}
    for folder in folders:
        assert (runs / folder / "output.txt").stat().st_size or not json.loads(
            (runs / folder / "run.json").read_text(encoding="utf-8")
        )["finished"]
