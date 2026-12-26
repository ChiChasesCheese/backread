"""Text from old sessions, code and other people goes to a terminal. There, some characters do things."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from io import TextIOWrapper
from typing import TextIO

# Everything that moves the cursor, clears the screen or turns the reading direction. Or cannot be seen
# at all. Not a line's end or a tab, and not the two joiners that emoji and some scripts are made with.
_ACTS = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff\U000e0000-\U000e007f]"
)


def visible(text: str) -> str:
    """The same text, with those characters written out. The way JSON does it, so that JSON stays JSON."""
    return _ACTS.sub(lambda found: json.dumps(found[0])[1:-1], text)


class _Visible:
    def __init__(self, to: TextIO) -> None:
        self._to = to

    def write(self, text: str) -> int:
        self._to.write(visible(text.replace("\r\n", "\n")))
        return len(text)

    def __getattr__(self, name: str) -> object:
        return getattr(self._to, name)


@contextmanager
def visibly() -> Iterator[None]:
    """Whatever is printed inside this can be seen, and does nothing."""
    with ExitStack() as before:
        for out, redirect in ((sys.stdout, redirect_stdout), (sys.stderr, redirect_stderr)):
            if out is None:  # closed by whoever started this; print says nothing then
                continue
            if isinstance(out, TextIOWrapper):
                out.reconfigure(errors="backslashreplace")  # what this terminal has no letter for
            before.enter_context(redirect(_Visible(out)))
        yield
