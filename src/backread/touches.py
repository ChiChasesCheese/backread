"""What the advice in a draft would touch, for the owner to look at before it goes out.

"You can drop the old price list" may be right and still do harm, when a script reads that list
every night. Whether the advice is good, code cannot tell. It can count how much of a file was
opened, and where else its name stands.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace

from .advice import advises
from .ledger import Entry
from .probes import Refused, Repo, length, paths, stands
from .redact import redact

THINGS, PLACES = 3, 3  # how many things are looked at, and how many places are shown for each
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
_EDGE = "[^[:alnum:]_-]"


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


def _names(sentences: Sequence[str], every: list[str]) -> list[str]:
    """What the sentences name: files and folders that are there, and names in the code that may be."""
    found: dict[str, None] = {}
    for word, alone in (pair for one in sentences for pair in _words(one)):
        files = _files(word, every)
        if len(files) <= ALIKE:
            found.update(dict.fromkeys(files))
        else:
            found[f"{word}*"] = None
        if not files and alone and _NAME.fullmatch(word):
            found[f"`{word}`"] = None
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


def _rows(names: list[str], repo: Repo, every: list[str], entries: Mapping[str, Entry]) -> tuple[list[str], int]:
    rows: list[str] = []
    for n, name in enumerate(names):
        if len(rows) == THINGS:
            return rows, len(names) - n
        if name.endswith("*"):
            rows.append(f"{name[:-1]}: {len(_files(name[:-1], every))} files are called that")
        elif not name.startswith("`"):
            rows.append(f"{name}: {_size(name, repo, every, entries)}; {_elsewhere(name, repo, every)}")
        elif where := stands(repo, [_word(name.strip("`"))]):
            rows.append(f"{name}: in {_places(where)}")
    return rows, 0


def _size(name: str, repo: Repo, every: list[str], entries: Mapping[str, Entry]) -> str:
    opened = {(e.args.get("path"), n) for e in entries.values() if e.probe == "read_file" and not e.refused
              for n in _ROW.findall(e.output)}  # fmt: skip
    if name.endswith("/"):
        files = [path for path in every if path.startswith(name)]
        return _share(len({path for path, _ in opened if path in files}), len(files), "file")
    many = length(repo, name)
    return "not a text file" if many is None else _share(len({n for path, n in opened if path == name}), many, "line")


def _share(some: int, many: int, what: str) -> str:
    seen = "all of it" if some >= many else f"{some} of them" if some else "none of it"
    return f"{many} {what}{'s' * (many != 1)}, the check opened {seen}"


def _elsewhere(name: str, repo: Repo, every: list[str]) -> str:
    """Where its name stands: the shortest end of its path that no other file has, or an import of it."""
    if name.endswith("/"):  # "docs" is a word like any other, "docs/" is not
        patterns = [_word(name[:-1]) if "/" in name[:-1] else f"(^|{_EDGE}){_plain(name)}"]
    else:
        end = name.rpartition("/")[2]
        while end != name and sum(f"/{path}".endswith(f"/{end}") for path in every) > 1:
            end = "/".join(name.split("/")[-end.count("/") - 2 :])
        patterns = [_word(end)]
        stems = [_CODE.sub("", path.rpartition("/")[2]) for path in every]
        stem = _CODE.sub("", name.rpartition("/")[2])
        if _CODE.search(name) and stems.count(stem) == 1:
            patterns.append(f"(import|from|require|include|source|use).*{_word(stem)}")
    where = stands(repo, patterns, without=name.rstrip("/"))
    return f"its name is also in {_places(where)}" if where else "no other file has its name"


def _places(where: list[str]) -> str:
    more = len(where) - PLACES
    return ", ".join(where[:PLACES]) + (f" and {more} more file{'s' * (more > 1)}" if more > 0 else "")


def _word(text: str) -> str:
    return f"(^|{_EDGE}){_plain(text)}({_EDGE}|$)"


def _plain(text: str) -> str:
    return re.sub(r"([][\\.*+?^${}()|])", r"\\\1", text)


def _line(text: str) -> str:
    """On one line, secrets masked, and nothing in it that moves the cursor."""
    return "".join(one if one.isprintable() else "\ufffd" for one in " ".join(redact(text).split()))
