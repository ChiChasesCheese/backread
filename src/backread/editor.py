"""Let the person change a text in the editor they use anyway."""

from __future__ import annotations

import os
import signal
import subprocess
import tempfile
from pathlib import Path


class NoEditor(Exception):
    """There is none, or it could not be started."""


class CutShort(Exception):
    """The editor did not end well. This is what was in the file by then."""


def _program(folder: Path) -> str:
    """The one git would open. Asked from our own folder, so that no repository's settings can name a program."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")}
    try:
        done = subprocess.run(
            ["git", "var", "GIT_EDITOR"], cwd=folder, env=env, capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired) as why:
        raise NoEditor from why
    if done.returncode or not done.stdout.strip():
        raise NoEditor
    return done.stdout.strip()


def edited(text: str, folder: Path) -> str | None:
    """What the person made of it. None if they left it as it was."""
    program = _program(folder)
    handle, name = tempfile.mkstemp(dir=folder, prefix="reply-", suffix=".txt")
    try:
        with open(handle, "w", encoding="utf-8") as file:
            file.write(text)
        # Through a shell, as git does it, because an editor may come with options of its own.
        running = subprocess.Popen(["sh", "-c", f'{program} "$@"', program, name])
        before = signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C is for the editor, not for us. git does the same
        try:
            code = running.wait()
        finally:
            signal.signal(signal.SIGINT, before)
        if code in (126, 127):  # the shell could not start it
            raise NoEditor
        new = Path(name).read_text(encoding="utf-8", errors="replace").rstrip("\n")
    except OSError as why:
        raise NoEditor from why
    finally:
        Path(name).unlink(missing_ok=True)
    if new == text.rstrip("\n"):
        return None
    if code:
        raise CutShort(new)
    return new
