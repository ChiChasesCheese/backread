"""The four things the model may do: read a file, search, read a history, read a commit.

Everything is read from git's own storage at one fixed commit, never from the working
folder. So there is no path that leads outside the repository, a link is only a link,
and the same question at the same commit gives the same answer next year.

ADR-005 says why this is not a shell with a list of allowed commands.
"""

from __future__ import annotations

import os
import posixpath
import re
import shutil
import subprocess
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path, PurePosixPath

from .names import MAX_SEARCHES, named, searches
from .places import Place, places
from .redact import MASK, redact

MAX_LINES = 400
MAX_MATCHES = 60
MAX_FOLDERS = 40
MAX_NAMES = 20
MAX_NAME = 400  # a path longer than that is cut, or 20 of them could push the matches out
MAX_COMMITS = 50
MAX_LINKS = 50
MAX_CHARS = 24_000
MAX_READ = 6_000_000  # characters of files, for one search; masking them takes a second for every two million
_HIT = re.compile(r"([^\0]*)\0(\d+)\0([^\n]*)\n?")  # name, line number, line; a name may have line breaks
_NOTHING = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # what git calls a tree without files
_HASH = re.compile(r"[0-9a-f]{7,40}")
_CAPITAL = re.compile(r"(?<!\\)(?:\\\\)*[A-Z]")  # but not the one in \W
_KEY_BODY = re.compile(r"^([+\- ]?)(?=.*[G-Zg-z+/])[A-Za-z0-9+/]{64}$", re.M)  # a key shown without its first line
# A repository's own git settings can name programs to run. None of them may.
_SAFE = [
    "--no-pager", "--no-replace-objects", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
    "-c", "log.showSignature=false", "-c", "core.quotePath=false",
]  # fmt: skip


class Refused(Exception):
    """The question cannot be asked. The text goes back to the model."""


@dataclass(frozen=True, slots=True)
class Repo:
    root: Path
    commit: str

    @classmethod
    def open(cls, folder: str | Path) -> Repo:
        try:
            root = Path(_git(Path(folder), "rev-parse", "--show-toplevel").strip())
            return cls(root, _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip())
        except (Refused, OSError) as problem:
            if shutil.which("git") is None:
                raise Refused("git was not found") from problem
            raise Refused(f"{folder} is not a git repository with a commit") from problem

    def git(self, *args: str, fine: tuple[int, ...] = (0,)) -> str:
        return _git(self.root, *args, fine=fine)

    def uncommitted(self) -> tuple[str, ...]:
        """Tracked files whose working copy differs. The probes do not see those changes."""
        off = []
        for key in self.git("config", "-z", "--name-only", "--get-regexp", r"^filter\.", fine=(0, 1)).split("\0"):
            if "=" in key or "\n" in key:  # it cannot be named on the command line, so it cannot be switched off
                raise Refused("a filter in this repository's settings has a strange name")
            if key.endswith((".clean", ".process")):  # comparing a file would run these
                off += ["-c", f"{key}="]
        out = self.git(
            *off, "status", "--porcelain", "-z", "--untracked-files=no", "--no-renames", "--ignore-submodules=dirty"
        )
        return tuple(row[3:] for row in out.split("\0") if row)


def _git(root: Path, *args: str, fine: tuple[int, ...] = (0,)) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C",
    }  # fmt: skip
    try:
        done = subprocess.run(
            ["git", *_SAFE, *args], cwd=root, env=env, capture_output=True, timeout=20, check=False,
            stdin=subprocess.DEVNULL,
        )  # fmt: skip
    except subprocess.TimeoutExpired as slow:
        raise Refused("that took too long; ask for less") from slow
    if done.returncode not in fine:
        raise Refused(done.stderr.decode(errors="replace").strip().splitlines()[-1][:200] if done.stderr else "failed")
    return done.stdout.decode(errors="replace")


def _inside(path: str) -> str:
    clean = PurePosixPath(path)
    if not path or clean.is_absolute() or ".." in clean.parts or path[0] in ":~" or re.search(r"[\0\n\\]", path):
        raise Refused("give a path inside the repository, like src/app.py")
    return str(clean)


def _blob(repo: Repo, path: str) -> list[str] | None:
    """The file's lines with secrets masked over the whole file, or None for something that is not text."""
    text = repo.git("cat-file", "blob", f"{repo.commit}:{path}")
    return None if "\0" in text else redact(text).split("\n")


def _cut(text: str, after: str = "") -> str:
    """Not longer than fits. What comes after says what is missing, so it is never what gets cut."""
    room = max(MAX_CHARS - len(after), 0)
    return (text if len(text) <= room else text[:room] + "\n… cut here; ask for a smaller part") + after


def read_file(repo: Repo, path: str, first: int = 1, last: int | None = None) -> str:
    path = _inside(path)
    if path == ".":
        kind = "tree"
    else:
        listed = repo.git("ls-tree", "-z", repo.commit, "--", path)
        if not listed:
            raise Refused("no such file at this commit")
        mode, kind = listed.split()[:2]
        if mode == "120000":
            raise Refused("that is a link, not a file; links are not followed")
    if kind == "tree":
        listed = repo.git("ls-tree", "-z", repo.commit if path == "." else f"{repo.commit}:{path}").split("\0")
        names = [f"{n.split(chr(9))[1]}{'/' * (' tree ' in n)}" for n in listed if n]
        first, last = _part(len(names), first, last)
        if names and first > last:
            raise Refused(f"the folder has {len(names)} names")
        more = f"\n… names {last + 1} to {len(names)} not shown" if last < len(names) else ""
        return _cut("a folder:\n" + "\n".join(names[first - 1 : last]), more)
    if kind != "blob":
        raise Refused("that is another repository inside this one")
    lines = _blob(repo, path)
    if lines is None:
        raise Refused("not a text file")
    if lines[-1] == "":
        lines.pop()
    first, last = _part(len(lines), first, last)
    if first > last:
        raise Refused(f"the file has {len(lines)} lines")
    shown = "\n".join(f"{n}| {lines[n - 1]}" for n in range(first, last + 1))
    return _cut(shown + (f"\n… lines {last + 1} to {len(lines)} not shown" if last < len(lines) else ""))


def _part(many: int, first: int, last: int | None) -> tuple[int, int]:
    first = max(first, 1)
    most = min(first + MAX_LINES - 1, many)
    return first, most if last is None else min(last, most)


def search_code(repo: Repo, pattern: str, glob: str = "") -> str:
    if not pattern or "\n" in pattern or "\0" in pattern:
        raise Refused("give one line to search for")
    if glob.startswith(":"):
        raise Refused("give a plain file pattern, like *.py or src/")
    any_case = [] if _CAPITAL.search(pattern) else ["-i"]
    args = ["grep", "-z", "-n", "-I", "--full-name", "--no-color", "-E", *any_case, "-e", pattern, repo.commit]
    found = repo.git(*args, "--", *([glob] if glob else []), fine=(0, 1))
    hits: dict[str, list[int]] = {}
    for name, number, _ in _HIT.findall(found):
        hits.setdefault(name.split(":", 1)[1], []).append(int(number))
    names = _named(repo, pattern, glob)
    if not hits:  # the pattern is not repeated here: an answer must not contain the model's own words
        return f"no matches in the text{names}" if names else "no matches"
    rows = _Rows(repo)
    if sum(map(len, hits.values())) <= MAX_MATCHES:
        return _cut("\n".join(rows.row(path, number) for path in hits for number in hits[path]), names)
    where = places(hits, MAX_FOLDERS)
    given: dict[tuple[str, int], str] = {}
    room = (
        MAX_CHARS + 1 - len(_left_out(where, hits, {})) - len(names)
    )  # each row brings a line break, but for the first
    for path, number in _turns(where, hits):
        if len(given) == MAX_MATCHES:
            break
        if rows.read > MAX_READ and path not in rows.files:
            continue  # its place is named all the same
        row = rows.row(path, number)
        room -= len(row) + 1
        if room < 0:
            break
        given[path, number] = row
    in_order = [given[path, number] for path in hits for number in hits[path] if (path, number) in given]
    return _cut("\n".join(in_order) + _left_out(where, hits, given), names)


def _named(repo: Repo, pattern: str, glob: str) -> str:
    """The files whose names have these words. Nothing in a file has to say what the file is called."""
    found = named(paths(repo, glob), pattern)
    if not len(found):
        return ""
    if len(found) <= MAX_NAMES:
        told = [*found.just, *found.others]
    else:
        told = found.just[: MAX_NAMES // 2]
        more = " more" if told else ""
        rest = places([*found.just[len(told) :], *found.others], MAX_NAMES - len(told))
        told += [
            f"{place.name}: {len(place.files)}{more}" if len(place.files) > 1 else place.files[0] for place in rest
        ]
        told.append("To see their names, search for more words, or give one of these as glob.")
    told = [line if len(line) <= MAX_NAME else line[:MAX_NAME] + " … cut here" for line in map(_one_line, told)]
    if (many := len(searches(pattern))) > MAX_SEARCHES:
        told.append(f"Only the first {MAX_SEARCHES} of the {many} alternatives were compared with names.")
    return "\n".join(["", found.head, *map(redact, told)])


@dataclass(slots=True)
class _Rows:
    """Lines of files as they are shown. Each file is read once, and secrets are masked over the whole of it."""

    repo: Repo
    files: dict[str, list[str]] = field(default_factory=dict)
    read: int = 0

    def row(self, path: str, number: int) -> str:
        if path not in self.files:
            try:
                self.files[path] = _blob(self.repo, path) or []
            except Refused:  # a name that is not text cannot be asked for
                self.files[path] = []
            self.read += sum(map(len, self.files[path]))
        lines = self.files[path]
        text = lines[number - 1].strip() if number <= len(lines) else MASK
        return f"{_one_line(path)}:{number}| {text[:300]}"


def _one_line(path: str) -> str:
    return path.replace("\n", "\\n")  # or a file name could look like a row of its own


def _turns(where: list[Place], hits: dict[str, list[int]]) -> Iterator[tuple[str, int]]:
    """First every place has its turn, then every file, then every match.

    Without that, one long file whose name begins with an A takes all the room.
    """
    files = [path for nth in zip_longest(*(place.files for place in where)) for path in nth if path]
    for nth in range(max(map(len, hits.values()))):
        yield from ((path, hits[path][nth]) for path in files if nth < len(hits[path]))


def _left_out(where: list[Place], hits: dict[str, list[int]], given: Collection[tuple[str, int]]) -> str:
    many = sum(map(len, hits.values()))
    more = f"\n… {many - len(given)} more matches not shown"
    if len({path for path, _ in given}) == len(hits):
        return f"{more}, all in the files above"
    told = [f"{more}. All {many} are in:"]
    for place in where:
        inside, files = sum(len(hits[path]) for path in place.files), len(place.files)
        told.append(f"{_one_line(place.name)}: {inside} in {files} file{'s' * (files > 1)}")
    return "\n".join([*told, "To see more, search for more words, or give one of these as glob."])


def paths(repo: Repo, glob: str = "") -> list[str]:
    """Every file at this commit. Compared with nothing at all, so that git itself reads the glob."""
    where = ["--", glob] if glob else []
    out = repo.git("diff-tree", "-r", "-z", "--name-only", "--no-renames", _NOTHING, repo.commit, *where)
    return out.split("\0")[:-1]


def size(repo: Repo, path: str) -> int | None:
    """How many lines a file has, or None when it is not text."""
    text = repo.git("cat-file", "blob", f"{repo.commit}:{path}")
    return None if "\0" in text else text.count("\n") + (text[-1:] not in ("", "\n"))


def links(repo: Repo) -> dict[str, str]:
    """Links to files and folders of the same repository, and where they lead. Not more than the first few."""
    rows = [row.partition("\t") for row in repo.git("ls-tree", "-r", "-z", repo.commit).split("\0")]
    found = {path: repo.git("cat-file", "blob", kind.split()[2]) for kind, _, path in
             [row for row in rows if row[0].startswith("120000 ")][:MAX_LINKS]}  # fmt: skip
    return {path: posixpath.normpath(posixpath.join(posixpath.dirname(path), to)) for path, to in found.items()}


def lines_with(repo: Repo, texts: Iterable[str]) -> list[tuple[str, int, str]]:
    """Every line that has one of these texts in it, whatever stands around it: file, number, line."""
    either = [part for text in texts for part in ("-e", text)]
    found = repo.git("grep", "-z", "-n", "-I", "--full-name", "--no-color", "-F", *either, repo.commit, fine=(0, 1))
    return [(name.split(":", 1)[1], int(number), line) for name, number, line in _HIT.findall(found)]


def still_named(repo: Repo, path: str) -> bool:
    """Whether there is a file of exactly this name."""
    try:
        listed = repo.git("ls-tree", "-z", repo.commit, "--", _inside(path))
    except Refused:
        return False
    return " blob " in listed.partition("\t")[0]


def still_says(repo: Repo, path: str, quote: str) -> bool:
    """Whether every line of the quote is in this file, wherever it stands there now."""
    try:
        lines = _blob(repo, path) or []
    except Refused:
        return False
    return all(any(part in line for line in lines) for part in quote.split("\n"))


def file_history(repo: Repo, path: str, limit: int = 20) -> str:
    path = _inside(path)
    limit = min(max(limit, 1), MAX_COMMITS)
    out = repo.git(
        "log", "--follow", f"-n{limit + 1}", "--format=%H%x09%cs%x09%s", "--no-color", repo.commit, "--", path
    )  # fmt: skip
    if not out:
        raise Refused("no commit in the current history touched that path")
    rows = [row.split("\t", 2) for row in out.splitlines()]
    more = "\n… older commits not shown" if len(rows) > limit else ""
    if more and limit < MAX_COMMITS:
        more += f"; limit can be up to {MAX_COMMITS}"
    return _cut(redact("\n".join(f"{full[:12]} {day} {subject}" for full, day, subject in rows[:limit])), more)


def show_commit(repo: Repo, commit: str, path: str = "") -> str:
    if not _HASH.fullmatch(commit):
        raise Refused("give a commit hash from file_history")
    full = repo.git("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}", fine=(0, 1)).strip()
    if not full:
        raise Refused("no such commit in this repository")
    known = _works(repo, "merge-base", "--is-ancestor", full, repo.commit)
    where = [":(literal)" + _inside(path)] if path else []
    out = repo.git(
        "show", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--full-index", "-U3",
        "--diff-algorithm=histogram", "--src-prefix=a/", "--dst-prefix=b/", "--format=%H%n%cs%n%B", "--patch", full,
        "--", *where,
    )  # fmt: skip
    body = "\n".join(line for line in out.split("\n") if not line.startswith("index "))
    body = _KEY_BODY.sub(lambda m: m.group(1) + MASK, redact(body))
    return _cut(f"{'in' if known else 'NOT in'} the history of the code being checked\n{body}".rstrip())


def _works(repo: Repo, *args: str) -> bool:
    try:
        repo.git(*args)
    except Refused:
        return False
    return True


PROBES: dict[str, Callable[..., str]] = {f.__name__: f for f in (read_file, search_code, file_history, show_commit)}


def run(repo: Repo, probe: str, args: dict) -> str:
    """One look-up. Bad names, bad arguments and secrets in arguments are refused, not guessed at."""
    if probe not in PROBES:
        raise Refused(f"there is no {probe}")
    if any(isinstance(v, str) and redact(v) != v for v in args.values()):
        raise Refused("that looks like a secret")
    try:
        return PROBES[probe](repo, **args)
    except (TypeError, ValueError, AttributeError, OSError) as problem:  # the last: longer than a command may be
        raise Refused(f"wrong arguments: {problem}") from problem
