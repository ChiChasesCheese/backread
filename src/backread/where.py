"""Which repository a past session was about.

Many people start their agent in one folder for everything, so where a session began often says nothing.
What it opened does. Whatever is decided here is told to the owner, with the numbers behind it.
"""

from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .model import Session
from .probes import Refused, Repo


@dataclass(frozen=True, slots=True)
class Where:
    repo: Path | None  # None: it cannot be told
    began: Path | None = None  # it was started here, and that is how it is known; a worktree is named as itself
    opened: tuple[tuple[Path, int], ...] = ()  # repositories, and how often it opened something there
    of: int = 0  # how often it opened anything
    worktrees: tuple[Path, ...] = ()  # of that repository, that it was started in or opened something in


def _root(folder: str) -> Path | None:
    """The nearest repository around a folder. The folder itself may be gone."""
    if not folder:
        return None
    here = Path(os.path.realpath(folder))
    return next((one for one in (here, *here.parents) if os.path.exists(one / ".git")), None)


def _checkout(root: Path) -> Path:
    """The folder a worktree was made from, so that several of them count as the one repository they are.
    Only if there is code to look at in it: a bare repository has none, and then the worktree is all there is."""
    try:
        named = (root / ".git").read_text(encoding="utf-8").removeprefix("gitdir:").strip()
    except (OSError, ValueError):  # a folder, so this is no worktree
        return root
    made = Path(os.path.realpath(root / named))  # shop/.git/worktrees/name
    if made.parent.name != "worktrees" or made.parents[1].name != ".git":
        return root
    try:
        return made.parents[2] if os.path.samefile(Repo.open(made.parents[2]).root, made.parents[2]) else root
    except (Refused, OSError):
        return root


def worked_in(session: Session) -> Where:
    """The repository it was started in, or else the one it opened most. Not if that is a guess: when two are level,
    when most of what it opened is gone by now, or when it hardly looked at any.

    For a worktree this is the repository it was made from. That is named and also looked in: what is wanted is how
    things stand now, and a worktree is a branch of its own, often an old one that nobody took away.
    """
    home = Path.home().resolve()
    whole = (home, *home.parents)  # a home folder that is a repository holds everything, so it says nothing
    began = _root(session.project)
    made_from = {began: _checkout(began)} if began else {}
    opened: Counter[Path] = Counter()
    of = gone = 0
    for folder, times in session.places:
        of += times
        root = _root(folder)
        if root and root not in whole:
            if root not in made_from:
                made_from[root] = _checkout(root)
            opened[made_from[root]] += times
        elif not os.path.isdir(folder):
            gone += times

    def found(repo: Path, **how) -> Where:
        return Where(repo, worktrees=tuple(one for one, its in made_from.items() if its == repo != one), **how)

    if began and began not in whole:
        return found(made_from[began], began=began)
    ranked = tuple(opened.most_common())
    if not ranked:
        there = began and os.path.isdir(session.project)
        return found(made_from[began], began=began, of=of) if there else Where(None, of=of)
    (most, times), second = ranked[0], ranked[1][1] if len(ranked) > 1 else 0
    # A fifth of everything, not of what lies in repositories. Counted that way, 2 openings of 30 were enough to name
    # one, very likely the wrong one. Whoever loosens this needs a least number of openings too: docs/runs, 12-24.
    clear = times > second and times > gone and times * 5 >= of
    return found(most, opened=ranked, of=of) if clear else Where(None, opened=ranked, of=of)
