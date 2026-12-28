"""What a line of code loads, as paths in its repository.

Only the words on the line are read. `from .store import x` in shop/cart.py is shop/store, and only that.
`import store` may be any store there is, since where a program looks first is not in the line.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable, Iterator

_FAMILIES = [
    frozenset(one.split())
    for one in (
        "py pyi", "js jsx mjs cjs ts tsx vue svelte", "css scss sass less", "h hpp c cc cpp", "rb", "go", "rs",
        "java kt", "sh bash zsh", "php", "swift",
    )
]  # fmt: skip
_FOLDERS = frozenset({"__init__.py", "__init__.pyi", "mod.rs"})  # a line that loads this one has its folder's name
OPENS = "import ("  # the names stand on the next lines
_FAR = 60  # and not further below than this
_FROM = re.compile(r"\s*from\s+(\.*)([\w.]*)\s+import\b(.*)")
_IMPORT = re.compile(r"\s*import\s+(.+)")
_NAMES = re.compile(r"[\w\s,]*\)?\s*(?:#.*)?")
_NEAR = re.compile(r"""["'](\.{1,2}(?:/[^"']*)?)["']""")
_NAMED = re.compile(r"""(?:\bfrom|\bimport|\brequire|@import|@use|@forward)\s*\(?\s*["']([^"'.][^"']*)["']""")

Loaded = tuple[str, bool]  # and whether it is said from the top, or may begin in any folder


def family(path: str) -> frozenset[str] | None:
    """The endings of the files that can load this one, and be loaded by it."""
    stem, point, ending = path.rpartition("/")[2].rpartition(".")
    return next((one for one in _FAMILIES if stem and point and ending in one), None)


def can_read(path: str) -> bool:
    """Whether what a line of this file loads can be read here. In the others there is only the word."""
    return family(path) in _FAMILIES[:3]


def with_imports(rows: Iterable[tuple[str, int, str]]) -> Iterator[tuple[str, int, str, list[Loaded]]]:
    """Each line with what it loads. They come file by file, from top to bottom."""
    begun: tuple[str, int, str] = "", 0, ""
    for path, number, line in rows:
        if family(path) is _FAMILIES[0]:
            if begun[0] == path and number - begun[1] <= _FAR and _NAMES.fullmatch(line):
                yield path, number, line, list(_python(path, f"{begun[2]} {line}"))
                continue
            start, opened, rest = line.partition(OPENS)
            begun = (path, number, f"{start}import") if opened and ")" not in rest.partition("#")[0] else ("", 0, "")
            yield path, number, line, list(_python(path, line))
        else:
            yield path, number, line, list(_quoted(path, line))


def _python(path: str, line: str) -> Iterator[Loaded]:
    if found := _FROM.match(line):
        up, name = len(found[1]), found[2].replace(".", "/")
        base = posixpath.normpath(posixpath.join(posixpath.dirname(path), *[".."] * (up - 1), name)) if up else name
        yield base, bool(up)
        yield from ((posixpath.normpath(f"{base}/{one}"), bool(up)) for one in _listed(found[3]))
    elif found := _IMPORT.match(line):
        yield from ((one.replace(".", "/"), False) for one in _listed(found[1]))


def _listed(names: str) -> list[str]:
    return [words[0] for one in names.partition("#")[0].split(",") if (words := one.strip(" \t()").split())]


def _quoted(path: str, line: str) -> Iterator[Loaded]:
    for found in _NEAR.finditer(line):
        yield _module(posixpath.normpath(posixpath.join(posixpath.dirname(path), found[1]))), True
    for found in _NAMED.finditer(line):
        yield _module(found[1].removeprefix("@/").removeprefix("~/")), False


def _module(path: str) -> str:
    return "/".join(module(path))


def module(path: str) -> list[str]:
    """What a line that loads this file calls it: without its ending, and as its folder when the folder has the name."""
    *folders, name = path.split("/")
    stem = name.rpartition(".")[0] if family(path) else name
    if folders and (name in _FOLDERS or (stem == "index" and family(path) in (None, *_FAMILIES[1:3]))):
        return folders
    return [*folders, stem]
