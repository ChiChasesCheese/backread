"""The index keeps itself up to date: one test per requirement in changes/006, specs/fresh-index."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from backread.cli import main, show
from backread.index import connect, refresh
from backread.look import Look, freshen, update
from backread.model import Outcome
from backread.pick import pick

NOW = datetime.now(UTC)


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(mode=0o700)
    return tmp_path / "home"


@pytest.fixture
def look(home, desk, play) -> Look:
    return Look(home, desk.root, play.claude, play.claude, show)


def titles(home: Path) -> list[str]:
    db = connect(home / "index.db")
    try:
        return [title for (title,) in db.execute("SELECT id FROM sessions ORDER BY id")]
    finally:
        db.close()


def test_IX_1_a_session_made_a_moment_ago_is_found(look, home, desk, play, shop):
    play.will(claims=[], sentences=[])
    desk.session("old", NOW - timedelta(days=9), ("user", "tangerine outage"), ("assistant", "Full disk."))
    look("quince outage QX-77", None)  # the service has been running for a while
    desk.session("new", NOW - timedelta(minutes=5), ("user", "quince outage QX-77"), ("assistant", "A bad deploy."))
    look("quince outage QX-77", None)
    assert titles(home) == ["new", "old"]
    asked = [run["prompt"] for run in play.runs]
    assert "bad deploy" not in asked[0] and "bad deploy" in asked[-1]


@pytest.mark.parametrize("words", [["pick", "quince QX-77"], ["check", "quince QX-77"], ["draft", "quince QX-77"]])
def test_IX_1_every_command_does_it(home, desk, play, shop, words, capsys):
    shop.commit("start", app_py="x = 1\n")
    play.will(claims=[], findings=[], sentences=[])
    desk.session("new", NOW, ("user", "quince outage QX-77"), ("assistant", "A bad deploy."), cwd=str(shop.root))
    where = [] if words[0] == "pick" else ["--repo", str(shop.root)]
    main([*words, "--root", str(desk.root), *where])
    assert titles(home) == ["new"]


def test_IX_2_an_old_index_is_said_to_be_old(look, home, desk, play, monkeypatch):
    play.will()
    desk.session("old", NOW, ("user", "tangerine outage"), ("assistant", "Full disk."))
    assert freshen(home, desk.root) == ""
    desk.root.rename(desk.root.with_name("moved"))
    said = freshen(home, desk.root)
    assert "could not be brought up to date: no session folder at" in said
    assert f"list of past sessions is from {datetime.now().astimezone():%Y-%m-%d}" in said
    found = look("anything else", None)
    assert found.report is None and said[:60] in found.aside


def test_IX_2_an_unreadable_file_is_no_reason_to_stop(home, desk):
    desk.session("good", NOW, ("user", "tangerine outage"), ("assistant", "Full disk."))
    gone = desk.session("gone", NOW, ("user", "quince"), ("assistant", "Deploy."))
    listed = sorted(desk.root.glob("*/*.jsonl"))
    gone.unlink()  # between the listing and the reading
    assert refresh(home / "index.db", listed).read == 1


def test_IX_3_an_automatic_update_keeps_what_the_person_chose_to_keep(home, desk):
    long_ago = NOW - timedelta(days=400)
    desk.session("old", long_ago, ("user", "tangerine outage QX-77"), ("assistant", "Full disk."))
    main(["index", "--root", str(desk.root), "--keep-days", "3650"])
    freshen(home, desk.root)
    main(["index", "--root", str(desk.root)])
    assert titles(home) == ["old"]
    main(["index", "--root", str(desk.root), "--keep-days", "30"])
    assert titles(home) == []
    desk.session("week", NOW - timedelta(days=7), ("user", "quince"), ("assistant", "Deploy."))
    update(home, desk.root)
    assert titles(home) == ["week"]


def test_IX_4_two_programs_at_once(home, desk):
    for n in range(40):
        desk.session(
            f"s{n:02}", NOW - timedelta(days=n), ("user", f"outage QX-{n + 100}"), ("assistant", "Deploy. " * 200)
        )
    code = "import sys; from pathlib import Path; from backread.look import update; update(*map(Path, sys.argv[1:]))"
    env = os.environ | {"PYTHONPATH": str(Path(__file__).parents[2] / "src")}
    command = [sys.executable, "-c", code, str(home), str(desk.root)]
    both = [subprocess.Popen(command, stderr=subprocess.PIPE, env=env) for _ in range(4)]
    for one in both:
        _, said = one.communicate(timeout=60)
        assert one.returncode == 0, said.decode()
    assert len(titles(home)) == 40
    assert pick(home / "index.db", "outage QX-107", NOW).outcome is Outcome.PICKED
