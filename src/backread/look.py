"""From a question to a checked report: what every command does with a question.

The index is brought up to date first, so a session that ended a minute ago can be found.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import ledger
from .claude import ClaudeCode
from .files import SettingsBroken, plain, put, sweep
from .flow import Looked
from .index import IndexBroken, Refresh, Say, built_at, refresh, stored
from .investigate import Start, investigate
from .judge import by_model
from .model import Outcome, PickResult, Session
from .note import write_note
from .pick import pick
from .probes import Refused, Repo
from .redact import redact
from .sessions import find_files, read_session
from .store import Store, only_sender
from .terminal import tidy
from .where import worked_in

KEEP_DAYS, AT_LEAST, AT_MOST = 365, 30, 36500


def _settings(home: Path) -> Path:
    return home / "settings.json"


def keep_for(home: Path) -> timedelta:
    """One value for every command. If each had its own, the shortest would delete for all."""
    path = _settings(home)
    if not path.exists():
        return timedelta(days=KEEP_DAYS)
    try:
        return timedelta(days=max(int(json.loads(path.read_text(encoding="utf-8"))["keep_days"]), AT_LEAST))
    except (ValueError, KeyError, TypeError, OverflowError) as why:
        raise SettingsBroken(
            f"{path} cannot be read. It only says how many days to keep things, and until I know, I delete nothing and "
            f"read nothing new. Write it again, with your own number: backread index --keep-days {KEEP_DAYS}"
        ) from why


def set_keep(home: Path, days: int) -> None:
    put(_settings(home), json.dumps({"keep_days": days}).encode())


def is_own(home: Path) -> Callable[[object], bool]:
    """Sessions this tool started itself run inside its own folder."""
    root = str(home.resolve())
    return lambda session: isinstance(session, Session) and (session.project + "/").startswith(root + "/")


def _nobody(text: str) -> None:
    """Nobody is waiting in front of a screen."""


def update(home: Path, root: Path, say: Say = _nobody) -> Refresh:
    """Read what is new, and drop what is too old, everywhere."""
    keep = keep_for(home)
    done = refresh(home / "index.db", find_files(root), is_own=is_own(home), keep=keep, say=say)
    before = datetime.now(UTC) - keep
    ledger.expire(home / "ledger.db", before)
    for name in ("flow.db", "slack.db"):
        if (home / name).is_file():
            Store(home / name).expire(before)
    if (home / "thread.jsonl").is_file():
        with only_sender(home / "flow.db"):
            tidy(home / "thread.jsonl", before)
    sweep(home)
    return done


def freshen(home: Path, root: Path, say: Say = _nobody) -> str:
    """Update, or say why not and how old the index is that has to do."""
    try:
        update(home, root, say)
    except (OSError, ValueError, KeyError, sqlite3.Error) as why:
        said = plain(why, home) or f"{why}."
        try:
            old = built_at(home / "index.db").astimezone()
        except IndexBroken as broken:  # whoever looks into it next will say so as well
            return "" if str(broken) == said else f"Past sessions could not be read: {said}"
        return f"The list of past sessions is from {old:%Y-%m-%d %H:%M}. It could not be brought up to date: {said}"
    return ""


def _unusable(folder: Path) -> str:
    try:
        Repo.open(folder)
    except Refused as why:
        another = (
            "" if shutil.which("git") is None else " Name another one with --repo, or with --default-repo for Slack."
        )
        return f"{why}, so I did not look.{another}"
    return ""


def _only_there(repo: Path, worktrees: tuple[Path, ...]) -> str:
    """A worktree can be ahead of what was looked at. Then an old conclusion may hold in one and not in the other."""
    said, unsure = [], ""
    try:
        here = Repo.open(repo) if worktrees else None
        for one in worktrees:
            try:
                there = Repo.open(one).commit
            except Refused:  # it is gone, or git has forgotten it
                continue
            if ahead := int(here.git("rev-list", "--count", f"{here.commit}..{there}")):
                some = "1 commit that is" if ahead == 1 else f"{ahead} commits that are"
                said.append(f" {one} has {some} not in what I looked at, so this may not be true there.")
    except Refused:
        unsure = " I could not tell whether its other worktrees have commits that are not in what I looked at."
    more = f" The same goes for {len(said) - 4} more of its worktrees." if len(said) > 4 else ""
    return "".join(said[:4]) + more + unsure


@dataclass(frozen=True)
class Look:
    """Called with a question and a session: None means find one, "" means use none."""

    home: Path
    root: Path  # where Claude Code keeps its sessions
    claude: ClaudeCode  # for the short calls
    checker: ClaudeCode  # the same, with the limits for the check itself
    show: Callable[[PickResult], str]
    start: Start = Start.NOTE
    repo: Path | None = None  # look here, wherever the past session worked
    otherwise: Path | None = None  # look here only when no past session says where
    max_calls: int = 30
    say: Say = _nobody

    def _session(self, name: str) -> Session:
        found = [path for path in self.root.glob("*/*.jsonl") if path.stem == name]
        old = read_session(found[0]) if found else None
        if old is None and self.start is not Start.FORK and (self.home / "index.db").is_file():
            old = stored(self.home / "index.db", name)  # Claude Code has deleted the file by now
        if old is None:
            raise FileNotFoundError(f"there is no session {name} under {self.root}")
        return old

    def _where(self, old: Session | None) -> tuple[Path | None, str]:
        """The repository to look in, and how it was found. The owner is told both, every time."""
        if self.repo:
            return self.repo, f"I looked in {self.repo}."
        if old is None:
            why = "I was not told which repository to look in"
        else:
            found = worked_in(old)
            also = "; ".join(f"{times} in {repo}" for repo, times in found.opened[:4] if repo != found.repo)
            if found.repo:
                if found.began is None:
                    there = f"{found.repo}{' or its worktrees' if found.worktrees else ''}"
                    how = (
                        "Where it was started does not show which repository it was about. It opened something "
                        f"{found.of} times, {dict(found.opened)[found.repo]} of them in {there}, "
                        f"so I looked in {found.repo}.{f' The others: {also}.' if also else ''}"
                    )
                elif found.began != found.repo:
                    how = f"It was started in {found.began}, a worktree of {found.repo}, so I looked in {found.repo}."
                elif not os.path.isdir(old.project):
                    how = (
                        f"It was started in {old.project}, which is gone. That was in {found.repo}, so I looked there."
                    )
                else:
                    how = f"I looked in {found.repo}, where it was started."
                return found.repo, how + _only_there(found.repo, found.worktrees)
            seen = f" (it opened something {found.of} times: {also})" if also else ""
            why = f"That session does not show which repository it was about{seen}"
        if self.otherwise:
            return self.otherwise, f"{f'{why}, so ' if old else ''}I looked in {self.otherwise}."
        return None, f"{why}, so I did not look. Start me with --default-repo."

    def __call__(self, question: str, session: str | None) -> Looked:
        if self.repo and (problem := _unusable(self.repo)):
            return Looked(aside=problem)  # said before anything is spent on it
        asides, near = [], ()
        if session is None and self.start is not Start.FRESH:
            asides.append(freshen(self.home, self.root, self.say))
            self.say("Looking for the past session.")
            found = pick(self.home / "index.db", question, datetime.now(UTC), by_model(self.claude, needed=True))
            asides.append(found.note or "")
            if found.outcome is Outcome.CANDIDATES:
                return Looked(options=found.candidates, aside="\n".join(filter(None, asides)))
            if found.outcome is Outcome.PICKED:
                session = found.candidates[0].session_id
            else:
                asides.append(self.show(replace(found, near=(), note=None)))  # they are offered, not only named
                near = found.near
        old = self._session(session) if session else None
        repo, how = self._where(old)
        if old:
            asides.append(
                f'It goes by the past session "{redact(old.title)}" of {old.last_active.astimezone():%Y-%m-%d}.'
            )
        if repo and (problem := _unusable(repo)):
            repo, how = None, problem
        aside = "\n".join(filter(None, [*asides, how] if old else [how, *asides]))  # what is offered comes right after
        if repo is None:
            return Looked(near=near, aside=aside)
        self.say(f"Checking against the code in {repo}. This can take some minutes.")
        report = investigate(
            question, repo, start=self.start if old else Start.FRESH, claude=self.checker,
            ledger_path=self.home / "ledger.db", note=write_note(self.claude, old) if old else None, session=old,
            max_calls=self.max_calls,
        )  # fmt: skip
        return Looked(report, str(repo), near=near, aside=aside)
