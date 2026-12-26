"""An owner's phone, a checked report about a small shop, and a flow over them."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from backread import flow
from backread.check import Claim, ClaimNow, Evidence, Finding, Now
from backread.cli import main
from backread.flow import Flow, Looked
from backread.investigate import Report, Start
from backread.ledger import Ledger
from backread.probes import run
from backread.store import Store
from backread.terminal import Terminal

THREAD = {"channel": "C1", "thread": "17.1"}
OLD = Claim("C1", "No index on site_id", "there is no index", "")


class Phone(Terminal):
    """The terminal channel, which also remembers what the owner was shown."""

    def __init__(self, thread: Path) -> None:
        super().__init__(thread)
        self.shown, self.told, self.asked = [], [], []

    def show(self, draft):
        self.shown.append(draft)

    def tell(self, event, text):
        self.told.append(text)

    def choose(self, event):
        self.asked.append(event.options)

    def sent(self) -> list[dict]:
        return [json.loads(line) for line in self.thread.read_text().splitlines()] if self.thread.exists() else []


@pytest.fixture
def report(shop, ledger: Ledger) -> Report:
    shop.commit("start", db__schema_ini="table lockers\nindex lockers site_id\nowner Sam\n")
    repo = shop.open()
    entry = ledger.add(
        "read_file", {"path": "db/schema.ini"}, repo.commit, run(repo, "read_file", {"path": "db/schema.ini"})
    )
    proof = (Evidence(entry.id, "index lockers site_id"),)
    return Report(
        "Why is the locker page slow?", repo.commit, Start.NOTE,
        (ClaimNow(OLD, Now.CHANGED, "An index is there now.", proof),
         ClaimNow(Claim("C2", "The supplier was down", "supplier down", ""), Now.CANNOT_CHECK, "Not in the code.")),
        (Finding("Sam owns the table.", (Evidence(entry.id, "owner Sam"),)),), entries=ledger.entries(), turns=2,
    )  # fmt: skip


def run_and_kill(home: Path, action: str, point: str, what: str) -> subprocess.CompletedProcess:
    """One step in a process of its own, which dies at the named point."""
    crash = Path(__file__).with_name("draft_approval") / "crash.py"
    where = [str(p) for p in (Path(flow.__file__).parent.parent, crash.parent)]
    return subprocess.run(
        [sys.executable, str(crash), str(home), action, point, what],
        env={"PYTHONPATH": ":".join(where), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
    )  # fmt: skip


def says(*sentences: tuple[str, list[str]]):
    return lambda system, prompt, schema: {"sentences": [{"text": t, "facts": f} for t, f in sentences]}


GOOD = says(("The index is there now, so that cause is gone.", ["F1"]))


@pytest.fixture
def make(tmp_path, shop, report):
    """A flow over the same files every time, as after a restart."""

    def one(ask=GOOD, look=None, **options) -> Flow:
        found = look or (lambda question, session: Looked(report, str(shop.root)))
        phone = Phone(tmp_path / "thread.jsonl")
        return Flow(Store(tmp_path / "flow.db"), phone, "chi", found, ask, settle=0, **options)

    return one


@pytest.fixture
def terminal(play, shop, desk, tmp_path, monkeypatch):
    """`backread draft` in a folder, with a person who types and a played Claude. `run.then` is any other command."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("BACKREAD_HOME", str(home))
    monkeypatch.setattr("backread.cli._somebody", lambda: True)
    shop.commit("start", app_py="retries = 5\n")
    desk.root.mkdir()
    monkeypatch.chdir(shop.root)
    proof = [{"entry": "E1", "quote": "retries = 5"}]
    play.will(
        ("read_file", {"path": "app.py"}), findings=[{"text": "It tries five times", "evidence": proof}],
        sentences=[{"text": "It retries five times.", "facts": ["F1"]}],
    )  # fmt: skip

    def then(command: list[str], *typed) -> int:
        left = iter(typed)

        def answer(prompt=""):
            print(prompt)
            one = next(left)
            return one() if callable(one) else one

        monkeypatch.setattr("builtins.input", answer)
        return main([*command, "--root", str(desk.root)])

    def run(*typed, question="how often does it retry?", session=None) -> int:
        return then(["draft", question, *(["--session", session] if session else [])], *typed)

    run.then, run.home, run.file = then, home, home / "thread.jsonl"
    return run
