"""Which "now" was looked at: a commit, and how far that is from what the others have.

Nothing is fetched. A check goes by the owner's own copy, so the owner has to hear how old that copy is.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import PurePosixPath

from .probes import Refused, Repo

NAMED = 5
PATIENCE = 20  # seconds for all of it; git may hang on a slow disk, and the check itself must not wait for this


@dataclass(frozen=True, slots=True)
class Other:
    """A branch of the others, as this copy last saw it."""

    name: str  # like origin/main
    behind: int  # commits it has and the one looked at has not
    seen: str  # when this copy last saw it, in words
    main: bool  # the branch everybody shares, and not the remote side of the owner's own


@dataclass(frozen=True, slots=True)
class Standing:
    commit: str
    day: date | None = None
    branch: str | None = None  # "" when it is on none
    remotes: bool | None = None
    others: tuple[Other, ...] = ()
    unclear: tuple[str, ...] = ()  # branches of the others that git could not compare
    shallow: bool = False  # the history was cut off, so commits cannot be counted exactly
    uncommitted: tuple[str, ...] | None = None  # None, here and above: git did not say

    def _count(self, n: int, words: bool = True) -> str:
        return f"{'at least ' if self.shallow else ''}{n}{f' commit{"s" * (n > 1)}' if words else ''}"

    def missed(self, chinese: bool = False) -> str:
        """For the public reply: only what makes "now" older than it sounds. The owner's own branch is not named."""
        for one in sorted(self.others, key=lambda o: not o.main):
            if one.behind:
                if chinese:
                    n = f"{'至少 ' if self.shallow else ''}{one.behind}"
                    return f"，比 {one.name if one.main else '这个分支的远端'} 少 {n} 个 commit"
                return f", {self._count(one.behind)} behind {one.name if one.main else 'the remote side of its branch'}"
        return ""

    def text(self, rests: Collection[str]) -> str:
        """For the owner. `rests`: the files that the answer rests on."""
        unsure = []
        at = self.commit[:10]
        what = f"{self.branch} at {at}" if self.branch else at
        when = f", a commit of {self.day:%Y-%m-%d}" if self.day else ""
        said = [f"What I looked at: {what}{when}{', on no branch' if self.branch == '' else ''}."]
        if self.branch is None:
            unsure.append("which branch that is")
        if self.day is None:
            unsure.append("how old it is")
        late = [one for one in self.others if one.behind]
        if late:
            each = [f"{self._count(one.behind, not n)} behind {one.name}, {one.seen}" for n, one in enumerate(late)]
            one_only = sum(one.behind for one in late) == 1 and not self.shallow
            said.append(f"It is {'; and '.join(each)}. I did not look at {'that one' if one_only else 'those'}.")
        said += [f"It has all of {one.name}, {one.seen}." for one in self.others if not one.behind]
        if self.remotes is False:
            said.append("There is no remote to compare it with.")
        elif self.unclear or not self.others:
            unsure.append(f"whether {' and '.join(self.unclear) or 'its remote'} is ahead of it")
        if self.uncommitted:
            left = len(self.uncommitted) - NAMED
            names = ", ".join(self.uncommitted[:NAMED]) + (f" and {left} more" if left > 0 else "")
            said.append(f"Changed but not committed, so I did not look at it: {names}.")
            if both := [name for name in self.uncommitted if name in rests]:
                said.append(f"This rests on {', '.join(both[:NAMED])} as it was before that change.")
        elif self.uncommitted is None:
            unsure.append("what is not committed")
        if unsure:
            said.append(f"I could not tell {', or '.join(unsure)}.")
        return " ".join(said)


def files(places: Collection[str]) -> set[str]:
    """The files among the places that something rests on: "src/app.py:12" is one, a commit is none."""
    return {str(PurePosixPath(name)) for place in places if (name := place.rpartition(":")[0])}


def _others(repo: Repo, branch: str) -> list[tuple[str, bool]]:
    """What to compare with, by full name: the main branch of each remote that matters, and the one this one follows.

    Remotes that matter: the one the branch follows, origin and upstream. A colleague's fork is not "the others"."""

    def there_is(ref: str) -> bool:
        return bool(ref and repo.git("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", fine=(0, 1, 128)).strip())

    mine = repo.git("for-each-ref", "--format=%(upstream)", f"refs/heads/{branch}").strip() if branch else ""
    there = repo.git("remote").split("\n")
    known = [name for name in ("origin", "upstream", *there) if name and name in there]
    remotes = [name for name in known if name in ("origin", "upstream") or mine.startswith(f"refs/remotes/{name}/")]
    names = {}
    for remote in dict.fromkeys(remotes or known[:1]):
        root = f"refs/remotes/{remote}"
        main = repo.git("symbolic-ref", "-q", f"{root}/HEAD", fine=(0, 1)).strip()
        for name in filter(there_is, [main, f"{root}/main", f"{root}/master"]):
            names[name] = True
            break
    if mine.startswith("refs/remotes/") and there_is(mine):  # else it is gone there, as after a merge
        names.setdefault(mine, False)
    return list(names.items())


def _seen(repo: Repo, ref: str) -> str:
    """When this copy last saw that branch. A day only when git's own note of a fetch names it as it is now."""
    [common] = repo.git("rev-parse", "--git-common-dir").splitlines()
    home = repo.root / common
    now = repo.git("rev-parse", "--verify", f"{ref}^{{commit}}").strip()
    short = ref.removeprefix("refs/remotes/")
    remote = next((name for name in repo.git("remote").split("\n") if name and short.startswith(f"{name}/")), "")
    branch = short.removeprefix(f"{remote}/")
    notes = [note for note in (home / "FETCH_HEAD", *home.glob("worktrees/*/FETCH_HEAD")) if note.is_file()]
    days = []
    for note in notes:
        rows = [row.split("\t") for row in note.read_text(errors="replace").splitlines()]
        if any(row[0] == now and row[-1].startswith(f"branch '{branch}' of ") for row in rows):
            days.append(note.stat().st_mtime)
    if days and len(repo.git("remote").split()) == 1:  # of several, the note does not say which one it means
        return f"as fetched on {datetime.fromtimestamp(max(days)).astimezone():%Y-%m-%d}"
    log = home / "logs"
    if not notes and not (log / ref).exists() and (log / "HEAD").is_file():
        with (log / "HEAD").open(errors="replace") as lines:
            if "\tclone: from " in lines.readline():
                return "as it was when this was cloned"
    return "as I last saw it, but I cannot tell when that was"


def standing(repo: Repo) -> Standing:
    """Every part by itself: what git does not say, or not in time, is said to be missing, and the rest stays."""
    until = time.monotonic() + PATIENCE

    def ask[T](what: Callable[[], T]) -> T | None:
        if time.monotonic() > until:
            return None
        try:
            return what()
        except (Refused, OSError, ValueError):
            return None

    head = ask(lambda: repo.git("symbolic-ref", "-q", "HEAD", fine=(0, 1)).strip())
    branch = head and head.removeprefix("refs/heads/")
    day = ask(lambda: datetime.fromisoformat(repo.git("log", "-1", "--format=%cI", repo.commit).strip()).date())
    remotes = ask(lambda: bool(repo.git("remote").strip()))
    shallow = ask(lambda: repo.git("rev-parse", "--is-shallow-repository").strip()) == "true"
    others, unclear = [], []
    for ref, main in ask(lambda: _others(repo, branch or "")) or ():
        name = ref.removeprefix("refs/remotes/")
        behind = ask(lambda ref=ref: int(repo.git("rev-list", "--count", f"{repo.commit}..{ref}")))
        if behind is None:
            unclear.append(name)
        else:
            seen = ask(lambda ref=ref: _seen(repo, ref)) or "as I last saw it, but I cannot tell when that was"
            others.append(Other(name, behind, seen, main))
    return Standing(
        repo.commit, day, branch, remotes, tuple(others), tuple(unclear), shallow, ask(repo.uncommitted)
    )  # fmt: skip
