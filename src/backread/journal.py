"""The log of the background service. It is read when something is wrong, so one line for each kind of trouble."""

from __future__ import annotations

import logging
import os
import re
import sys
import time
import traceback
from datetime import datetime
from http.client import HTTPException
from pathlib import Path

from .files import plain

AGAIN = 3600  # seconds before the same trouble is worth another line
MOST, KEPT = 1_000_000, 200_000  # bytes
_VARIES = re.compile(r"[0-9a-f]{8,}|\d+")


class Brief(logging.Handler):
    def __init__(self, home: Path, file: Path | None = None) -> None:
        super().__init__(logging.WARNING)
        self.home, self.file = home, file
        self._said: dict[str, tuple[float, int]] = {}  # a kind of trouble -> when it was last said, and how often since

    def emit(self, record: logging.LogRecord) -> None:
        why = record.exc_info[1] if record.exc_info else None
        line, trace = " ".join(record.getMessage().split()), ""
        if why is not None:
            known = plain(why, self.home)
            said = known or f"{type(why).__name__}: {why}"
            line = f"{line}: {' '.join(said.split())}"
            if known is None and not isinstance(why, HTTPException) and type(why).__name__ != "SlackApiError":
                trace = "".join(
                    traceback.format_exception(why)
                ).rstrip()  # a mistake of ours, and this is how to find it
        kind, now = _VARIES.sub("#", line), time.monotonic()
        if trace and why is not None:  # the same words from another place are another mistake
            kind += f" at {traceback.extract_tb(why.__traceback__)[-1:]}"
        last, more = self._said.get(kind, (-AGAIN, 0))
        if now - last < AGAIN:
            self._said[kind] = last, more + 1
            return
        often = f" ({more} more times since the last line about this)" if more else ""
        print(
            f"{datetime.now():%Y-%m-%d %H:%M} {line}{often}",
            *filter(None, [trace]),
            sep="\n",
            file=sys.stderr,
            flush=True,
        )
        if self.file:
            cut(self.file)
        self._said[kind] = now, 0

    def handle(self, record: logging.LogRecord) -> bool:
        """The log is on the same disk as the rest. If that is full, whoever wanted to say so must go on."""
        try:
            return bool(super().handle(record))
        except OSError:
            return False


def ours(file: Path) -> Path | None:
    """The log, if that is where our own output goes. It is opened anew for adding at the end: whoever started us may
    have opened it otherwise, and then a file that was cut would be filled up with nothing."""
    found = None
    for fd in (1, 2):
        try:
            if os.path.samestat(os.fstat(fd), file.stat()):
                again = os.open(file, os.O_WRONLY | os.O_APPEND)
                os.dup2(again, fd)
                os.close(again)
                found = file
        except OSError:
            pass
    return found


def cut(file: Path) -> None:
    """Keep the end. In place, because it is open."""
    if not file.is_file() or file.stat().st_size <= MOST:
        return
    with file.open("r+b") as log:
        log.seek(-KEPT, os.SEEK_END)
        log.readline()  # the rest of a line
        end = log.read()
        log.truncate(0)
        log.seek(0)
        log.write(end)
