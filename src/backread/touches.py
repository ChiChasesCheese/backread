"""What the advice in a draft would touch, for the owner to look at before it goes out.

"You can drop the old price list" may be right and still do harm, when a script reads that list
every night. Whether the advice is good, code cannot tell. It can count how much of a file was
opened, and where else its name stands.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from enum import Enum
from pathlib import PurePosixPath

from .advice import advises
from .ledger import Entry
from .probes import Refused, Repo, length, lines_with, paths
from .redact import redact

THINGS, PLACES = 3, 3  # how many things are looked at, and how many places are shown for each
TRIED = 12  # names that are searched for, since not everything that looks like one is there
ALIKE = 3  # so many files of one name are looked at one by one
_QUOTED = re.compile(r"`([^`\n]+)`")
_BARE = re.compile(  # a path, a file name, snake_case, camelCase
    r"\.?[\w@+-][\w.@+-]*(?:/[\w.@+-]+)+/?|[\w@+-]+/|\.?[\w@+-]+(?:\.[\w-]+)*\.[a-z]\w{0,5}\b|\b[a-z]\w*_\w+"
    r"|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+|\b[a-z]+[A-Z]\w+",
    re.A,
)
_PLAIN_FILE = re.compile(r"\b[A-Z][A-Za-z]+\b")  # Makefile, LICENSE: names only when there is such a file
_TAIL = re.compile(r"(?:\(\)|:\d+(?:-\d+)?|[.,;:!?'\"]+)$")
_NAME = re.compile(r"[A-Za-z_][\w.-]{2,}", re.A)
_ROW = re.compile(r"^(\d+)\| ", re.M)
_CODE = re.compile(r"\.(?:py|jsx?|mjs|cjs|tsx?|vue|rb|go|rs|java|kt|c|h|cc|cpp|hpp|sh|s?css|less)$")


def warning(sentences: Sequence[str], folder: str, commit: str, entries: Mapping[str, Entry]) -> str:
    """Nothing when the draft gives no advice."""
    advice = [one for one in sentences if advises(one)]
    if not advice:
        return ""
    head = "The draft tells somebody to change something."
    try:
        repo = replace(Repo.open(folder), commit=commit)  # the one the draft was checked against
        every = paths(repo)
        rows, more = _rows(_names(advice, every) or _names(sentences, every), repo, every, entries)
    except (Refused, OSError):  # it took too long, or the repository is gone
        return f"{head} I could not look at what depends on that."
    if not rows:
        return f"{head} I did not see what, so nobody has looked at what depends on it."
    lines = [f"   {_line(row)}" for row in rows]
    if more:
        lines.append(f"   and {more} more, not looked at")
    return "\n".join([f"{head} Look at this before you send it:", *lines, "Something can depend on it without a name."])


class _Kind(Enum):
    FILE = "a file, or a folder with a slash at its end"
    MANY = "a name that many files have"
    CODE = "perhaps a name in the code"


def _names(sentences: Sequence[str], every: list[str]) -> list[tuple[_Kind, str]]:
    """What the sentences name, each once."""
    found: dict[tuple[_Kind, str], None] = {}
    for word, alone in (pair for one in sentences for pair in _words(one)):
        files = _files(word, every)
        if len(files) > ALIKE:
            found[_Kind.MANY, word] = None
        elif files:
            found.update({(_Kind.FILE, file): None for file in files})
        elif alone and _NAME.fullmatch(word):
            found[_Kind.CODE, word] = None
    return list(found)


def _words(sentence: str) -> Iterator[tuple[str, bool]]:
    """Each with whether it may be a name in the code, and not only a file."""
    for quoted in _QUOTED.findall(sentence):
        parts = quoted.split()
        yield from ((_bare(part), len(parts) == 1) for part in parts)
    rest = _QUOTED.sub(" ", sentence)
    yield from ((_bare(word), True) for word in _BARE.findall(rest))
    yield from ((word, False) for word in _PLAIN_FILE.findall(rest))


def _bare(word: str) -> str:
    while (less := _TAIL.sub("", word)) != word:
        word = less
    return word.removeprefix("./")


def _files(word: str, every: list[str]) -> list[str]:
    """The file of this name, or the folder with a slash at its end, or every file whose path ends like that."""
    if not word.strip("/."):
        return []
    if word in every:
        return [word]
    folder = word.rstrip("/") + "/"
    if any(path.startswith(folder) for path in every):
        return [folder]
    if "/" in word:
        inside = {path[: path.index(f"/{folder}") + len(folder) + 1] for path in every if f"/{folder}" in path}
        if inside:
            return sorted(inside)
    return [path for path in every if path.endswith(f"/{word}")]


def _rows(
    names: list[tuple[_Kind, str]], repo: Repo, every: list[str], entries: Mapping[str, Entry]
) -> tuple[list[str], int]:
    """What there is to say about the first few, and how many are left."""
    places = _places(names[:TRIED], repo, every)
    rows: list[str] = []
    for n, (kind, name) in enumerate(names):
        if len(rows) == THINGS or n == TRIED:
            return rows, len(names) - n
        where = places.get((kind, name), [])
        if kind is _Kind.MANY:
            rows.append(f"{name}: {len(_files(name, every))} files are called that")
        elif kind is _Kind.FILE:
            named = f"its name is also in {_some(where)}" if where else "no other file has its name"
            rows.append(f"{name}: {_size(name, repo, every, entries)}; {named}")
        elif where:
            rows.append(f"`{name}`: in {_some(where)}")
    return rows, 0


def _places(names: list[tuple[_Kind, str]], repo: Repo, every: list[str]) -> dict[tuple[_Kind, str], list[str]]:
    """Where each name stands: the first line of every file that has it, but for the file itself."""
    looks = {one: _looks(*one, every) for one in names if one[0] is not _Kind.MANY}
    found: dict[tuple[_Kind, str], dict[str, int]] = {one: {} for one in looks}
    if looks:
        for path, number, line in lines_with(repo, dict.fromkeys(text for text, _ in looks.values())):
            for (kind, name), (text, pattern) in looks.items():
                itself = kind is _Kind.FILE and (path == name or (name.endswith("/") and path.startswith(name)))
                if text in line and path not in found[kind, name] and not itself and pattern.search(line):
                    found[kind, name][path] = number
    return {one: [f"{path}:{number}" for path, number in where.items()] for one, where in found.items()}


def _looks(kind: _Kind, name: str, every: list[str]) -> tuple[str, re.Pattern[str]]:
    """What to search for, and how the line has to look so that it really is this name."""
    whole = rf"(?<![\w-]){re.escape(name.rstrip('/'))}(?![\w-])"
    if kind is _Kind.CODE:
        return name, re.compile(whole, re.A)
    if name.endswith("/"):  # "docs" is a word like any other, "docs/" is not
        deep = "/" in name[:-1]
        return (
            (name[:-1], re.compile(whole, re.A)) if deep else (name, re.compile(rf"(?<![\w-]){re.escape(name)}", re.A))
        )
    end = name.rpartition("/")[2]  # and as much of its path as it takes to tell it from others
    while end != name and sum(f"/{path}".endswith(f"/{end}") for path in every) > 1:
        end = "/".join(name.split("/")[-end.count("/") - 2 :])
    as_file = rf"(?<![\w-]){re.escape(end)}(?![\w-])"
    if not _CODE.search(name):
        return end, re.compile(as_file, re.A)
    parts = _CODE.sub("", end).split("/")  # app/store.py is app.store in Python and ./store in JavaScript
    imported = "[./]".join(map(re.escape, parts))
    either = rf"{as_file}|\b(?:import|from|require|include|source|use)\b.{{0,300}}(?<![\w-]){imported}(?![\w-])"
    return parts[-1], re.compile(either, re.A)


def _size(name: str, repo: Repo, every: list[str], entries: Mapping[str, Entry]) -> str:
    reads = [e for e in entries.values() if e.probe == "read_file" and not e.refused]
    opened = {(str(PurePosixPath(e.args["path"])), n) for e in reads for n in _ROW.findall(e.output)}
    if name.endswith("/"):
        files = [path for path in every if path.startswith(name)]
        return _share(len({path for path, _ in opened if path in files}), len(files), "file")
    many = length(repo, name)
    if not many:
        return "not a text file" if many is None else "empty"
    return _share(len({n for path, n in opened if path == name}), many, "line")


def _share(some: int, many: int, what: str) -> str:
    seen = "all of it" if some >= many else f"{some} of them" if some else "none of it"
    return f"{many} {what}{'s' * (many != 1)}, the check opened {seen}"


def _some(where: list[str]) -> str:
    more = len(where) - PLACES
    return ", ".join(where[:PLACES]) + (f" and {more} more file{'s' * (more > 1)}" if more > 0 else "")


def _line(text: str) -> str:
    """On one line, secrets masked, and nothing in it that moves the cursor."""
    return "".join(one if one.isprintable() else "\ufffd" for one in " ".join(redact(text).split()))
