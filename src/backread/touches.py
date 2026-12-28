"""What the advice in a draft would touch, for the owner to look at before it goes out.

"You can drop the old price list" may be right and still do harm, when a script reads that list
every night. Whether the advice is good, code cannot tell. It can count how much of a file was
seen, and look where else its name stands. A line that has the name may mean another thing, and
something may depend on a file and never name it. So what is certain and what only may be are
told apart, and the owner reads "I found", never "there is none".
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import PurePosixPath

from .advice import advises
from .imports import OPENS, Loaded, can_read, family, module, with_imports
from .ledger import Entry
from .probes import Refused, Repo, lines_with, links, paths, size
from .redact import redact

THINGS, PLACES = 3, 3  # how many things are looked at, and how many places are shown for each
TRIED = 12  # names that are searched for, since not everything that looks like one is there
SHORT = 80  # so long a piece of text without spaces is searched for a name letter by letter
LONG = 20_000  # a line is looked at up to here
WIDE = 160  # and a path is shown up to here
HEAD = "The draft tells somebody to change something."
FOOT = "What does not name it can still depend on it."
_ROW = re.compile(r"^(\d+)\| ", re.M)
_HIT = re.compile(r"^(.+?):(\d+)\| ", re.M)
_CUT = "\n… cut here"
_SENTENCES = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])|\n+")
_BASED_ON = re.compile(r"^(?:Based on |依据：)")
_QUOTED = re.compile(r"`([^`\n]+)`")
# what stands around a name when somebody writes a path: not a space, a bracket, a quote or a comma
_WRITTEN = re.compile(r"[^\s`\"'“”‘’()<>\[\]{}|,;，。；：、（）《》「」！？]+")
_ENDS = re.compile(r"(?:#L\d.*|::\w.*|:\d+(?:[-:]\d+)*|\(\)|[.:!?*]+)$")
_LIKE_A_FILE = re.compile(r"[\w@+-]{2,}(?:\.[\w-]+)*\.[A-Za-z][A-Za-z0-9]{0,11}|[\w.@+-]+(?:/[\w.@+-]+)+/?")
_GOES_ON = re.compile(r"[^/]*\.\w")  # "docs/" is not meant in "docs/说明.md"
_CODE_NAME = re.compile(r"[A-Za-z_][\w.]{2,}", re.A)
_SNAKE = re.compile(r"(?<![\w./-])[A-Za-z]\w*_\w+(?![\w/-]|\.\w)|(?<![\w./-])[A-Za-z_]\w{2,}(?=\(\))", re.A)
_VALUES = frozenset("true false none null nil yes no on off self this def class return import from".split())  # noqa: SIM905
_NO_ENDING = re.compile(
    r"(?:Make|Docker|Rake|Gem|Proc|Jenkins|Vagrant|Brew|Pod)file|LICEN[CS]E|README|CODEOWNERS|NOTICE"
)
_FROM_HERE = r"(?<![\w./-])(?:\.{0,2}/)*"  # nothing in front of it but ./ and ../ and the like
_LOADS = re.compile(r"\b(?:import|from|require(?:_relative)?|include|source|use|mod|export)\b")


class _Kind(Enum):
    FILE = "a file"
    FOLDER = "a folder, with a slash at its end"
    MANY = "a name that many of them have"
    GONE = "written like a file, and not there"
    CODE = "perhaps a name in the code"


_Name = tuple[_Kind, str]


@dataclass(slots=True)
class _Seen:
    """What the look-ups showed. A line that was cut short was not all seen."""

    lines: dict[str, set[int]] = field(default_factory=dict)
    parts: set[str] = field(default_factory=set)

    @classmethod
    def of(cls, entries: Mapping[str, Entry]) -> _Seen:
        seen = cls()
        for entry in entries.values():
            if entry.refused:
                continue
            if entry.probe == "read_file":
                path = posixpath.normpath(str(entry.args.get("path")))
                numbers = [int(n) for n in _ROW.findall(entry.output)]
                if _CUT in entry.output:
                    numbers = numbers[:-1]
                    seen.parts.add(path)
                seen.lines.setdefault(path, set()).update(numbers)
            elif entry.probe == "search_code":
                for path, number in _HIT.findall(entry.output):
                    seen.lines.setdefault(path, set()).add(int(number))
        return seen

    def anything_of(self, path: str) -> bool:
        return bool(self.lines.get(path)) or path in self.parts


def warning(text: str, folder: str, commit: str, entries: Mapping[str, Entry] | None) -> str:
    """Nothing when the draft gives no advice. `entries`: what the check looked at, or None if nobody knows any more."""
    said = [one for one in _SENTENCES.split(text) if not _BASED_ON.match(one)]
    advice = [one for one in said if advises(one)]
    if not advice:
        return ""
    try:
        repo = replace(Repo.open(folder), commit=commit)  # the one the draft was checked against
        every = paths(repo)
        names, other = _names(advice, every), ""
        if not names:
            names, other = _names(said, every), " That sentence names nothing I know; the draft does in another one."
            names = [one for one in names if one[0] is not _Kind.GONE]
        rows, more = _rows(names, repo, every, None if entries is None else _Seen.of(entries))
    except (Refused, OSError, ValueError):  # it took too long, or the repository is gone, or a name cannot be written
        return f"{HEAD} I could not look at what depends on that."
    if not rows:
        return f"{HEAD} I did not see what, so nobody has looked at what depends on it."
    lines = [f"   {_line(row)}" for row in rows]
    if more:
        lines.append(f"   and {more} more, not looked at")
    return "\n".join([f"{HEAD}{other} Look at this before you send it:", *lines, FOOT])


def without(note: str) -> str:
    """The note without what `warning` said."""
    kept, inside = [], False
    for line in note.split("\n"):
        if line.startswith(HEAD):
            inside = line.endswith(":")
        elif inside:
            inside = line != FOOT
        else:
            kept.append(line)
    return "\n".join(kept)


# ---- what the sentences name


def _names(sentences: Sequence[str], every: list[str]) -> list[_Name]:
    """Each once, in the order in which they are said."""
    known = _Known.of(every)
    return list(dict.fromkeys(name for one in sentences for _, name in sorted(_said(one, known), key=lambda n: n[0])))


@dataclass(frozen=True, slots=True)
class _Known:
    files: frozenset[str]
    folders: frozenset[str]  # with a slash at the end
    by_end: dict[str, list[str]]  # the last part of a path -> all files and folders that end so
    spaced: list[str]  # paths with a space in them, or a sign that ends a path when somebody writes it
    endings: frozenset[str]

    @classmethod
    def of(cls, every: list[str]) -> _Known:
        folders = {path[: n + 1] for path in every for n, one in enumerate(path) if one == "/"}
        by_end: dict[str, list[str]] = {}
        for path in [*every, *sorted(folders)]:
            by_end.setdefault(path.rstrip("/").rpartition("/")[2], []).append(path)
        return cls(frozenset(every), frozenset(folders), by_end, [p for p in every if not _WRITTEN.fullmatch(p)],
                   frozenset(end.rpartition(".")[2] for end in by_end if "." in end))  # fmt: skip

    def called(self, word: str) -> list[str]:
        """The files or folders that somebody may mean with this, written whole or from the middle on."""
        word = word.removeprefix("./").lstrip("/")
        inside = word.endswith("/")
        word = word.rstrip("/")
        found = [
            path for path in self.by_end.get(word.rpartition("/")[2], [])
            if (bare := path.rstrip("/")) == word or bare.endswith(f"/{word}")
        ]  # fmt: skip
        if inside:
            found = [path for path in found if path.endswith("/")]
        if "/" in word and word in {path.rstrip("/") for path in found}:  # said from the top, so it is that one
            found = [path for path in found if path.rstrip("/") == word]
        return sorted(found, key=lambda path: path.rstrip("/").count("/"))


def _said(sentence: str, known: _Known) -> Iterator[tuple[int, _Name]]:
    """Each name with where it stands."""
    rest = sentence
    for path in known.spaced:
        for name in (path, path.rpartition("/")[2]):
            if not _WRITTEN.fullmatch(name) and (at := rest.find(name)) >= 0:
                yield at, (_Kind.FILE, path)
                rest = rest.replace(name, " " * len(name))
                break
    for quoted in _QUOTED.finditer(rest):
        words = quoted[1].split()
        for word in words:
            yield from ((quoted.start(), one) for one in _meant(word, known, sure=len(words) == 1))
    rest = _QUOTED.sub(lambda found: " " * len(found[0]), rest)
    for found in _WRITTEN.finditer(rest):
        for word in [found[0]] if found[0].isascii() else _in_chinese(found[0], known):
            if "/" in word or "." in word.strip(".") or _NO_ENDING.fullmatch(_bare(word)):
                yield from ((found.start(), one) for one in _meant(word, known, sure=False))
    for found in _SNAKE.finditer(rest):
        yield from ((found.start(), one) for one in _meant(found[0], known, sure=True))


def _in_chinese(text: str, known: _Known) -> list[str]:
    """The names in a piece of text without spaces. The longest that are there, or else what is not Chinese."""
    ends = [*range(len(text), 0, -1)]
    if len(text) > SHORT:  # only where Chinese and other letters meet
        meet = [n for n in range(1, len(text)) if text[n].isascii() != text[n - 1].isascii()]
        ends = [len(text), *reversed(meet[:TRIED])]
    found, begin = [], 0
    for start in [0, *reversed(ends)]:
        for end in ends if start >= begin else ():
            piece, rest = text[start:end], text[end:]
            like_a_path = ("/" in piece or "." in piece) and not (piece.endswith("/") and _GOES_ON.match(rest))
            if like_a_path and known.called(_bare(piece)):
                found.append(piece)
                begin = end
                break
    return found or [one for one in re.findall(r"[!-~]+", text) if not one.endswith("/")]


def _bare(word: str) -> str:
    word = word.lstrip("*")
    while (less := _ENDS.sub("", word)) != word:
        word = less
    return word


def _meant(word: str, known: _Known, *, sure: bool) -> Iterator[_Name]:
    """`sure`: it stands alone between backticks, so it is a name of something."""
    bare = _bare(word)
    found = known.called(bare)
    if not sure and "/" not in word:  # "tests" is a word, `tests` and tests/ are a folder
        found = [path for path in found if not path.endswith("/")]
    if len(found) > THINGS:
        yield _Kind.MANY, bare
    elif found:
        yield from ((_Kind.FOLDER if path.endswith("/") else _Kind.FILE, path) for path in found)
    elif _LIKE_A_FILE.fullmatch(bare) and ("/" in bare or (sure and bare.rpartition(".")[2] in known.endings)):
        yield _Kind.GONE, bare
    elif sure and _CODE_NAME.fullmatch(bare) and bare.lower() not in _VALUES:
        yield _Kind.CODE, bare


# ---- what there is to say about them


def _rows(names: list[_Name], repo: Repo, every: list[str], seen: _Seen | None) -> tuple[list[str], int]:
    """What there is to say about the first few, and how many are left."""
    known = _Known.of(every)
    looked = {one: _Look.of(*one, known) for one in names[:TRIED] if one[0] not in (_Kind.MANY, _Kind.GONE)}
    texts = [OPENS, *(text for look in looked.values() for text in look.texts)]
    found = ((path, number, line[:LONG]) for path, number, line in lines_with(repo, dict.fromkeys(texts)))
    for row in with_imports(found):
        for look in looked.values():
            look.look_at(*row)
    pointing = links(repo)
    rows: list[str] = []
    for n, (kind, name) in enumerate(names):
        if len(rows) == THINGS or n == TRIED:
            return rows, len(names) - n
        look = looked.get((kind, name))
        if kind is _Kind.GONE:
            rows.append(f"{_short(name)}: not in this commit")
        elif look is None:
            same = known.called(name)
            folders = sum(path.endswith("/") for path in same)
            rows.append(f"{_short(name)}: {len(same)} {_kinds(len(same) - folders, folders)} are called that")
        elif kind is _Kind.CODE:
            if where := look.where(certain=True):
                rows.append(f"`{name}`: in {_some(where)}")
        else:
            here = [_short(link) for link, to in pointing.items() if to == name.rstrip("/")]
            linked = (
                f" {', '.join(here[:PLACES])} {'is a link' if len(here) == 1 else 'are links'} to it." if here else ""
            )
            what = f"a link to {_short(pointing[name])}" if name in pointing else _size(name, repo, every, seen)
            rows.append(f"{_short(name)}: {what}.{linked} {look.told()}")
    return rows, 0


def _kinds(files: int, folders: int) -> str:
    return "files and folders" if files and folders else "folders" if folders else "files"


def _size(name: str, repo: Repo, every: list[str], seen: _Seen | None) -> str:
    if name.endswith("/"):
        files = [path for path in every if path.startswith(name)]
        some = 0 if seen is None else sum(map(seen.anything_of, files))
        many = f"{len(files)} file{'s' * (len(files) != 1)}"
        return many if seen is None else f"{many}, the check looked into {_share(some, len(files))}"
    try:
        lines = size(repo, name)
    except Refused:  # the name of another repository inside this one, or not a name that can be asked for
        return "I could not read it"
    if not lines:
        return "not a text file" if lines is None else "empty"
    many = f"{lines} line{'s' * (lines != 1)}"
    if seen is None:
        return many
    some = len(seen.lines.get(name, ()))
    return f"{many}, the check saw {_share(some, lines) if some or name not in seen.parts else 'a part'}"


def _share(some: int, many: int) -> str:
    if some < many:
        return f"{some} of them" if some else "none of it" if many == 1 else "none of them"
    return "it" if many == 1 else "all of them"


@dataclass(slots=True)
class _Look:
    """One name, the texts to search for, and where it was found."""

    name: str
    texts: tuple[str, ...]
    certain: re.Pattern[str]  # a line that has this names just this thing
    perhaps: re.Pattern[str] | None = None  # and one that has this may mean another that is called the same
    module: str = ""  # what a line of code calls it that loads it
    whole: bool = False  # it is loaded with anything inside its folder
    found: dict[str, tuple[int, str]] = field(default_factory=dict)  # file -> line, and the word if it only may be

    @classmethod
    def of(cls, kind: _Kind, name: str, known: _Known) -> _Look:
        if kind is _Kind.CODE:
            return cls(name, (name,), re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.A))
        folder = kind is _Kind.FOLDER
        parts = name.rstrip("/").split("/")
        loaded = parts if folder else module(name)
        same = [path for path in known.by_end[parts[-1]] if path.endswith("/") == folder]
        written = _written(parts, same, folder=folder)
        if len(loaded) > 1 and (folder or family(name)):  # shop/cli.py is shop.cli in Python, and ./shop/cli elsewhere
            written += rf"|(?<![\w-]){re.escape(loaded[-2])}[./]{re.escape(loaded[-1])}(?![\w-])"
        perhaps = None if folder else re.compile(_from_any(parts), re.A)
        whole = folder or parts[-1] == "__init__.py"
        return cls(name, (parts[-1], loaded[-1]), re.compile(written, re.A), perhaps, "/".join(loaded), whole)

    def look_at(self, path: str, number: int, line: str, loads: list[Loaded]) -> None:
        """The first line of each file that names it for certain, or else the first that may."""
        itself = path == self.name or (self.name.endswith("/") and path.startswith(self.name))
        if itself or not any(text in line for text in self.texts) or not self.found.get(path, (0, "?"))[1]:
            return
        sure = self._loaded_by(path, line, loads)
        if sure or self.certain.search(line):
            self.found[path] = number, ""
        elif path in self.found:
            return
        elif self.perhaps and self.perhaps.search(line):
            self.found[path] = number, self.texts[0]
        elif sure is False:
            self.found[path] = number, self.texts[1]

    def _loaded_by(self, path: str, line: str, loads: list[Loaded]) -> bool | None:
        """True for certain, False for perhaps, None for no."""
        if not can_read(path):  # there is only the word
            same = family(path) and (self.whole or family(path) is family(self.name))
            word = rf"(?<![\w-]){re.escape(self.texts[-1])}(?![\w-])"
            return False if same and _LOADS.search(line) and re.search(word, line, re.A) else None
        found = [
            (one, from_top)
            for path, from_top in loads
            for one in (path, *(map(str, PurePosixPath(path).parents) if self.whole else ()))
        ]
        if any(one == self.module for one, _ in found):
            return True
        inside = [one for one, from_top in found if not from_top and self.module.endswith(f"/{one}")]
        return any("/" in one for one in inside) if inside else None

    def where(self, *, certain: bool) -> list[str]:
        """Code first: a script that reads a file matters more than a text that speaks of it. Then what is near."""

        def order(path: str) -> tuple[bool, int]:
            return not family(path), -len(posixpath.commonprefix([self.name.split("/"), path.split("/")]))

        places = [path for path, (_, word) in self.found.items() if (not word) is certain]
        return [f"{path}:{self.found[path][0]}" for path in sorted(places, key=order)]

    def told(self) -> str:
        sure, maybe = self.where(certain=True), self.where(certain=False)
        if sure:
            also = f" It may also be meant in {_some(maybe)}." if maybe else ""
            return f"I found its name in {_some(sure)}.{also}"
        if maybe:
            words = " or ".join(dict.fromkeys(f"`{word}`" for _, word in self.found.values()))
            return f"Nothing names it for certain, but {words} may mean it in {_some(maybe)}."
        return "I found its name in no other text file."


def _written(parts: list[str], same: list[str], *, folder: bool) -> str:
    """How a line has to look that names it for certain: the end of its path that no other has, or the whole path."""
    after = r"(?![\w-]|\.\w)"
    if folder and (len(same) == 1 or len(parts) == 1):  # "docs" is a word like any other, "docs/" is not
        return rf"{_FROM_HERE}{re.escape(parts[-1])}/"
    for n in range(1, len(parts) + 1):
        tail = "/".join(parts[-n:])
        if sum(f"/{path.rstrip('/')}".endswith(f"/{tail}") for path in same) == 1:
            return rf"(?<![\w.-]){re.escape(tail)}{after}"
    return rf"{_FROM_HERE}{re.escape('/'.join(parts))}{after}"


def _from_any(parts: list[str]) -> str:
    """How it looks from the top, or from a folder it is in. With another folder in front it is another one."""
    folders = ""
    for one in parts[:-1]:
        folders = f"(?:{folders}{re.escape(one)}/)?"
    return rf"{_FROM_HERE}{folders}{re.escape(parts[-1])}(?![\w-]|\.\w)"


def _some(where: list[str]) -> str:
    more = len(where) - PLACES
    return ", ".join(map(_short, where[:PLACES])) + (f" and {more} more file{'s' * (more > 1)}" if more > 0 else "")


def _short(path: str) -> str:
    return path if len(path) <= WIDE else f"{path[: WIDE // 2]} … {path[-WIDE // 2 :]}"


def _line(text: str) -> str:
    """On one line, secrets masked, and nothing in it that moves the cursor."""
    return "".join(one if one.isprintable() else "\ufffd" for one in " ".join(redact(text).split()))
