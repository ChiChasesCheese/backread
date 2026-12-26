"""Read Claude Code session files.

The file format is internal to Claude Code and changes between versions, so it is
read in this module only. A file it does not recognise raises UnreadableSession:
guessing here would later look like "nobody has asked this before".
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from .model import Role, Session, Turn

_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
_COMMAND = re.compile(r"\s*<(?:command-name|command-message|local-command-stdout|bash-input|bash-stdout)>")
_TITLES = {"custom-title": "customTitle", "ai-title": "aiTitle", "summary": "summary"}
_MAX_BAD_SHARE = 0.2
_FOLDER = r"""("[^"\n]+"|'[^'\n]+'|[^\s;&|)]+)"""
_WENT_TO = re.compile(rf"(?:^|[;&|(\n]\s*)cd\s+{_FOLDER}|\bgit\s+-C\s+{_FOLDER}")
_NAMED = re.compile(r"(?<![\w./~$:@-])(~?/[\w.@+/-]+)")
_HERE_TEXT = re.compile(r"<<-?\s*[\"']?(\w+)[\"']?[^\n]*\n.*?^\s*\1\s*$", re.S | re.M)  # it is written, not run
_SYSTEM = ("/dev/", "/proc/", "/sys/", "/usr/", "/bin/", "/etc/")  # tools, not what it was about
_PLACES = 500


class UnreadableSession(Exception):
    """The file is not a session this version knows how to read."""


def default_root() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def find_files(root: Path) -> list[Path]:
    if not root.is_dir():
        raise FileNotFoundError(f"no session folder at {root}")
    return sorted(root.glob("*/*.jsonl"))


def _time(raw: object) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        at = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return at if at.tzinfo else None


def _blocks(record: dict) -> Iterator[tuple[int, Role, str]]:
    """The readable parts of one record. Thinking and tool calls are left out."""
    content = record["message"].get("content")
    speaker = Role(record["type"])
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    if not isinstance(content, list):
        return
    for position, block in enumerate(content):
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            yield position, speaker, str(block.get("text") or "")
        elif block.get("type") == "tool_result":
            inner = block.get("content")
            if isinstance(inner, list):
                inner = "\n".join(str(b.get("text") or "") for b in inner if isinstance(b, dict))
            yield position, Role.TOOL, str(inner or "")


def _in_command(command: str) -> Iterator[str]:
    command = _HERE_TEXT.sub("", command)
    for folder in (a or b for a, b in _WENT_TO.findall(command)):
        yield folder.strip("\"'")
    yield from (path for path in _NAMED.findall(command) if not (path + "/").startswith(_SYSTEM))


def _touched(record: dict, began: str) -> Iterator[str]:
    """The folders its tool calls name, each once for a call. What came back from them is not looked at."""
    content = record["message"].get("content")
    now_in = str(record.get("cwd") or "")
    for block in content if isinstance(content, list) else ():
        if not isinstance(block, dict) or block.get("type") != "tool_use" or not isinstance(block.get("input"), dict):
            continue
        given = block["input"]
        named = [str(given[key]) for key in ("file_path", "notebook_path", "path") if given.get(key)]
        if given.get("command"):
            named += _in_command(str(given["command"]))
            named += [now_in] if now_in != began else []  # it went there earlier, and stayed
        folders = set()
        for one in named:
            if one == "-" or set(one) & set("$`*{"):  # only the shell knows where that is
                continue
            full = os.path.normpath(os.path.join(now_in, os.path.expanduser(one)))
            if os.path.isabs(full) and len(full) < 4096 and full.isprintable():
                folders.add(full if os.path.isdir(full) else os.path.dirname(full))
        yield from folders


def read_session(path: str | Path) -> Session | None:
    """Return the session, or None for a file that holds no conversation yet."""
    path = Path(path)
    turns: list[Turn] = []
    titles: dict[str, str] = {}
    places: Counter[str] = Counter()
    session_id, project = path.stem, ""
    lines = bad = known = 0
    with path.open(encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            lines += 1
            try:
                record = json.loads(line)
                kind = record["type"]
            except (ValueError, KeyError, TypeError):
                bad += 1  # a crash can cut the last line short
                continue
            if kind in _TITLES:
                known += 1
                titles[kind] = str(record.get(_TITLES[kind]) or "")
                continue
            if kind not in ("user", "assistant") or not isinstance(record.get("message"), dict):
                continue
            at = _time(record.get("timestamp"))
            if at is None:
                bad += 1
                continue
            known += 1
            project = project or str(record.get("cwd") or "")
            session_id = str(record.get("sessionId") or session_id)
            places.update(_touched(record, project))
            if any(record.get(f) for f in ("isSidechain", "isMeta", "isApiErrorMessage", "isCompactSummary")):
                continue
            for position, role, text in _blocks(record):
                if role is Role.USER and _COMMAND.match(text):
                    continue
                if role is Role.USER:
                    text = _REMINDER.sub(lambda m: " " * len(m.group()), text)  # keep offsets
                if text.strip():
                    turns.append(Turn(role, text, at, number, position))
    if lines and ((known == 0 and bad) or (bad / lines > _MAX_BAD_SHARE and bad > 1)):
        raise UnreadableSession(f"{path}: {bad} of {lines} lines not understood")
    if not turns:
        return None
    first = next((t.text for t in turns if t.role is Role.USER), turns[0].text)
    title = next((titles[k] for k in _TITLES if titles.get(k)), " ".join(first.split())[:120])
    times = [t.at for t in turns]
    where = tuple(places.most_common(_PLACES))
    return Session(session_id, title, project, min(times), max(times), tuple(turns), str(path), where)
