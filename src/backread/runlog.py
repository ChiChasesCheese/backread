"""Leave a record of every scored run, the failed ones too.

A score means little when nobody can see the runs that are not shown. So the record is made
before the first question, and it is not up to anyone to remember it.
"""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

from .claude import Meter

_HERE = Path(__file__).resolve().parents[2]


def _said(*command: str, cwd: Path | None = None) -> str | None:
    try:
        done = subprocess.run(
            command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _new(root: Path, name: str) -> Path:
    """A folder of its own, also for a second run in the same second."""
    root.mkdir(parents=True, exist_ok=True)
    for folder in (root / (name if n == 1 else f"{name}-{n}") for n in count(1)):
        with suppress(FileExistsError):
            folder.mkdir()
            return folder
    raise AssertionError("count does not end")


def is_tuning(questions: Path) -> bool:
    return "tune" in questions.stem


@contextmanager
def recorded(
    root: Path, what: str, questions: Path, how_many: int, argv: Sequence[str], meter: Meter
) -> Iterator[Callable[[str], None]]:
    """Gives a `print` that also keeps what it prints."""
    begun = datetime.now(UTC)
    folder = _new(root, f"{begun:%Y-%m-%dT%H%M%SZ}-{what}-{questions.stem}")
    changed = _said("git", "status", "--porcelain", "--", "src", "evals", "pyproject.toml", cwd=_HERE)
    facts = {
        "started": begun.isoformat(timespec="seconds"),
        "ended": None,
        "finished": False,
        "stopped_by": None,
        "commit": _said("git", "rev-parse", "HEAD", cwd=_HERE),
        "uncommitted_changes": None if changed is None else bool(changed),
        "command": " ".join(["backread", *argv]).replace(str(Path.home()), "~"),
        "questions": questions.name,
        "questions_sha256": hashlib.sha256(questions.read_bytes()).hexdigest(),
        "set": "tuning" if is_tuning(questions) else "held-out",
        "count": how_many,
        "claude_code": _said("claude", "--version") if meter.calls else None,
        "python": platform.python_version(),
        "system": platform.platform(),
    }

    def write() -> None:
        whole = json.dumps(facts | meter.totals(), ensure_ascii=False, indent=2)
        (folder / "run.json").write_text(whole + "\n", encoding="utf-8")

    def say(text: str) -> None:
        print(text)
        with (folder / "output.txt").open("a", encoding="utf-8") as out:
            out.write(text + "\n")

    write()
    try:
        yield say
        facts["finished"] = True
    except BaseException as problem:
        facts["stopped_by"] = type(problem).__name__  # not its text, which could quote a held-out question
        raise
    finally:
        facts["ended"] = _now()
        write()
