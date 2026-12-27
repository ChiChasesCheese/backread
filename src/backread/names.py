"""Find files by the words in their names.

"The flour order book" may be mills/flour/BOOK.md, and nothing in it says so. A search in
the texts alone answers "no matches", and whoever reads that says there is no such thing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

ALL, MOST = "with these words", "with most of these words, but not all,"
MAX_SEARCHES = 12  # what stands between | in a pattern; more than that is not compared with names
_HEAD = re.compile(rf"\d+ (?:{ALL}|{MOST}) in the name or the folder:")
_ONE_LETTER = re.compile(r"\[(\w)(\w)\]")  # [Ff]lour
_NOT_WORDS = re.compile(r"\\[A-Za-z]|\[[^\]]*\]|\{[^}]*\}")  # \b, [a-z] and {2,3}
_SMALL = {"an", "and", "for", "in", "my", "of", "on", "our", "the", "to"}
_WORD = re.compile(r"[^\W_]{2,}")
_LETTERS = re.compile(r"[^\W_]+")
_PARTS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[^\W_A-Z]+")  # parseHTMLPage is three words
_NO_SPACES = re.compile(r"[\u2e80-\ua4cf\uac00-\ud7af\uf900-\ufaff]")  # languages that leave no space between words


@dataclass(frozen=True, slots=True)
class Names:
    just: list[str]  # LEDGER.md is *the* ledger of its folder
    others: list[str]
    all_words: bool  # or only more than half of them, when no name has all

    def __len__(self) -> int:
        return len(self.just) + len(self.others)

    @property
    def head(self) -> str:
        return f"{len(self)} {ALL if self.all_words else MOST} in the name or the folder:"


def is_head(line: str) -> bool:
    return bool(_HEAD.fullmatch(line))


def searches(pattern: str) -> list[tuple[str, ...]]:
    """The words of each alternative, once."""
    one = _ONE_LETTER.sub(lambda m: m[1] if m[1].casefold() == m[2].casefold() else " ", pattern)
    return list(dict.fromkeys(words for part in one.split("|") if (words := _words(part))))


def named(paths: Iterable[str], pattern: str) -> Names:
    """The paths that have the words of the pattern, or of one of its alternatives."""
    wanted = searches(pattern)[:MAX_SEARCHES]
    full: list[tuple[str, bool]] = []
    most: list[str] = []
    for path in paths if wanted else ():
        name = _Name.of(path)
        share = max(name.has(words) for words in wanted)
        if share == 1:
            full.append((path, name.is_just(wanted)))
        elif share > 0.5:
            most.append(path)
    if full:
        return Names([path for path, just in full if just], [path for path, just in full if not just], True)
    return Names([], most, False)


def _words(text: str) -> tuple[str, ...]:
    found = (word.casefold() for word in _WORD.findall(_NOT_WORDS.sub(" ", text)))
    return tuple(dict.fromkeys(_stem(word) for word in found if word not in _SMALL))


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3]
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


@dataclass(frozen=True, slots=True)
class _Name:
    starts: str  # every word and every part between two slashes, each behind a line break
    whole: str  # without anything between the letters
    kind: str  # py, md
    last: frozenset[str]  # the words of the file's own name

    @classmethod
    def of(cls, path: str) -> _Name:
        folder, _, name = path.rpartition("/")
        name, _, kind = name.rpartition(".") if "." in name[1:] else (name, "", "")
        parts = [part.casefold() for part in _PARTS.findall(f"{folder}/{name}")]
        solid = ["".join(_LETTERS.findall(one)).casefold() for one in f"{folder}/{name}".split("/")]
        last = frozenset(_stem(part.casefold()) for part in _PARTS.findall(name)) - _SMALL
        return cls("\n" + "\n".join(parts + solid), "".join(solid), _stem(kind.casefold()), last | {_stem(solid[-1])})

    def has(self, words: tuple[str, ...]) -> float:
        """How many of the words are there. The kind of file alone is no hit: "json" does not mean every .json."""
        if len(words) > 1 and "\n" + "".join(words) in self.starts:  # "order book" is orderbook.py, too
            return 1
        found = sum(self._has(word) for word in words)
        return (found + (found > 0 and self.kind in words and not self._has(self.kind))) / len(words)

    def _has(self, word: str) -> bool:
        return "\n" + word in self.starts or (word in self.whole and bool(_NO_SPACES.search(word)))

    def is_just(self, wanted: list[tuple[str, ...]]) -> bool:
        return any(self.last - {"".join(words)} <= set(words) for words in wanted)
