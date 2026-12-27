"""Say where many files are, in a few lines, without leaving one out.

A search in a large repository finds more than can be shown. "1864 more" helps nobody:
whoever reads only the first part takes what is in there for the answer. So the rest is
told by folder. The fullest folder is taken apart first, as long as it fits.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

FEW = 3  # files that lie beside folders are named one by one, up to this many


@dataclass(frozen=True, slots=True)
class Place:
    name: str
    files: tuple[str, ...]
    folder: str | None = None  # set when there are folders in it, so that it can be taken apart


def places(files: Iterable[str], most: int) -> list[Place]:
    """At most `most` places that together hold every file once."""
    found = [Place("the top folder", tuple(files), "")]
    while closed := [place for place in found if place.folder is not None]:
        place = max(closed, key=lambda p: len(p.files))
        parts = _apart(place.folder, place.files)
        if len(parts) > most:  # fits only when it is all there is: else nobody would ever see what is in it
            parts = _fullest(parts, most, place.name)
        if len(found) - 1 + len(parts) > most:  # and never will, since the others only become more
            parts = [Place(place.name, place.files)]
        found = [p for p in found if p is not place] + parts
    return sorted(found, key=lambda p: p.name)


def _apart(folder: str, files: tuple[str, ...]) -> list[Place]:
    inside: dict[str, list[str]] = {}
    beside = []
    for path in files:
        first, deeper, _ = path[len(folder) :].partition("/")
        if deeper:
            inside.setdefault(f"{folder}{first}/", []).append(path)
        else:
            beside.append(path)
    parts = [
        Place(name, tuple(paths), name if any("/" in p[len(name) :] for p in paths) else None)
        for name, paths in inside.items()
    ]
    if len(beside) > FEW:
        return [*parts, Place(f"files right in {folder or 'the top folder'}", tuple(beside))]
    return parts + [Place(path, (path,)) for path in beside]


def _fullest(parts: list[Place], most: int, name: str) -> list[Place]:
    in_order = sorted(parts, key=lambda p: -len(p.files))
    kept, rest = in_order[: most - 1], in_order[most - 1 :]
    return [*kept, Place(f"{len(rest)} other places in {name}", tuple(path for part in rest for path in part.files))]
