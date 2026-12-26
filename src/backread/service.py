"""Keep `backread slack` running in the background, and keep its two tokens out of sight.

macOS starts and restarts it through launchd, Linux through systemd, both as the person
themselves. The tokens are never an argument of a command, because every account on the
machine can read those.
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Protocol

from .files import put

NAME = "backread.slack"
SECURITY, LAUNCHCTL, SYSTEMCTL = "/usr/bin/security", "/bin/launchctl", "systemctl"
TOKENS = {"bot": "xoxb-", "app": "xapp-"}  # name -> how it begins
PASSED_ON = ("PATH", "BACKREAD_HOME", "CLAUDE_CONFIG_DIR")  # `claude` and `git` are found through PATH
MAC = sys.platform == "darwin"
_PAUSE = 60  # seconds before it is started again


def surroundings() -> dict[str, str]:
    """What the program will find when the system starts it: far less than a terminal has."""
    given = (*PASSED_ON, "HOME", "USER", "LOGNAME", "SHELL", "LANG", "TMPDIR")
    return {name: os.environ[name] for name in given if os.environ.get(name)}


class NotDone(Exception):
    """A step was refused. The text says which, and what the system said."""


class NoAnswer(NotDone):
    """It was asked, and said nothing for a minute. It may have done it all the same."""


class HalfDone(NotDone):
    """And it is not as it was before, or not as it was asked for. The text says how it is."""


_KEPT = "so its settings and tokens are still there. Try again with: backread service remove"


def _run(*command: str, given: str | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, input=given, text=True, capture_output=True, timeout=60, check=False)
    except subprocess.TimeoutExpired as slow:
        raise NoAnswer(f"{Path(command[0]).name} did not answer within a minute") from slow
    except OSError as problem:
        raise NotDone(f"{Path(command[0]).name} could not be run: {type(problem).__name__}") from problem


# Where the tokens are


class Tokens(Protocol):
    where: str

    def save(self, tokens: dict[str, str]) -> None: ...
    def load(self) -> dict[str, str]: ...
    def forget(self) -> None: ...


class Keychain:
    """The login keychain. It keeps other accounts and backups out, not programs you run yourself."""

    where = "your login keychain"

    def __init__(self, home: Path) -> None:
        self.account = str(home.resolve())

    def _item(self, name: str) -> list[str]:
        return ["-s", f"{NAME}.{name}", "-a", self.account]

    def save(self, tokens: dict[str, str]) -> None:
        for name, value in tokens.items():
            command = shlex.join(["add-generic-password", "-U", *self._item(name), "-w", value])
            done = _run(SECURITY, "-i", given=command + "\n")  # read from its input, so not an argument
            if self.load().get(name) != value:
                said = done.stderr.replace(value, "…").strip()
                raise NotDone(
                    f"the keychain did not take the token: {said or 'no reason given'}. "
                    "Over SSH the keychain is often locked; run this in Terminal on the Mac itself."
                )

    def load(self) -> dict[str, str]:
        found = {name: _run(SECURITY, "find-generic-password", *self._item(name), "-w") for name in TOKENS}
        return {name: done.stdout.strip() for name, done in found.items() if done.returncode == 0}

    def forget(self) -> None:
        for name in TOKENS:
            _run(SECURITY, "delete-generic-password", *self._item(name))


class TokenFile:
    def __init__(self, home: Path) -> None:
        self.path = home / "slack-tokens.json"
        self.where = f"{self.path}, which only you can read"

    def save(self, tokens: dict[str, str]) -> None:
        put(self.path, json.dumps(tokens).encode())

    def load(self) -> dict[str, str]:
        try:
            return dict(json.loads(self.path.read_text(encoding="utf-8")))
        except (FileNotFoundError, ValueError, TypeError):  # none, or damaged: then they are asked for again
            return {}

    def forget(self) -> None:
        self.path.unlink(missing_ok=True)


# Who keeps it running


class Launchd:
    def __init__(self) -> None:
        self.path = Path.home() / "Library" / "LaunchAgents" / f"{NAME}.plist"
        self.domain = f"gui/{os.getuid()}"

    def describe(self, command: list[str], env: dict[str, str], home: Path, log: Path) -> bytes:
        return plistlib.dumps({
            "Label": NAME, "ProgramArguments": command, "EnvironmentVariables": env, "WorkingDirectory": str(home),
            "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": _PAUSE, "Umask": 0o077,
            "StandardOutPath": str(log), "StandardErrorPath": str(log),
        })  # fmt: skip

    def start(self) -> None:
        done = _run(LAUNCHCTL, "bootstrap", self.domain, str(self.path))
        if done.returncode:
            raise NotDone(
                f"launchctl said: {done.stderr.strip() or done.returncode}. It needs you to be logged in "
                "on the Mac's own screen; over SSH alone it cannot start."
            )

    def stop(self) -> None:
        _run(LAUNCHCTL, "bootout", f"{self.domain}/{NAME}")
        for _ in range(100):  # it answers before the program has ended
            if not self.state():
                return
            time.sleep(0.1)
        raise NotDone("launchctl did not stop it within ten seconds")

    def state(self) -> str:
        done = _run(LAUNCHCTL, "print", f"{self.domain}/{NAME}")
        found = re.search(r"^\s*state = (.+)$", done.stdout, re.M)
        return "" if done.returncode else found[1].strip() if found else "loaded"


class Systemd:
    def __init__(self) -> None:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        self.path = base / "systemd" / "user" / f"{NAME}.service"

    def describe(self, command: list[str], env: dict[str, str], home: Path, log: Path) -> bytes:
        def quoted(text: str, dollar: str = "$$") -> str:
            """A quote ends a word, a percent sign and a dollar stand for something."""
            safe = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", dollar)
            safe = safe.replace("\n", "\\n")
            return f'"{safe}"'

        lines = [
            "[Unit]", "Description=backread answers mentions in Slack", "StartLimitIntervalSec=0",
            "[Service]", f"ExecStart={' '.join(quoted(part) for part in command)}",
            *(f"Environment={quoted(f'{name}={value}', '$')}" for name, value in env.items()),
            f"WorkingDirectory={str(home).replace('%', '%%')}", "Restart=always", f"RestartSec={_PAUSE}", "UMask=0077",
            f"StandardOutput=append:{str(log).replace('%', '%%')}", "StandardError=inherit",
            "[Install]", "WantedBy=default.target",
        ]  # fmt: skip
        return ("\n".join(lines) + "\n").encode()

    def _ask(self, *words: str) -> subprocess.CompletedProcess[str]:
        return _run(SYSTEMCTL, "--user", *words)

    def start(self) -> None:
        for words in (["daemon-reload"], ["enable", "--now", self.path.name]):
            done = self._ask(*words)
            if done.returncode:
                raise NotDone(f"systemctl said: {done.stderr.strip() or done.returncode}")

    def stop(self) -> None:
        if self.path.exists():
            done = self._ask("disable", "--now", self.path.name)
            if done.returncode and self._active() not in _DOWN:  # "": it cannot be asked either
                raise NotDone(f"systemctl did not stop it: {done.stderr.strip() or done.returncode}")

    def _active(self) -> str:
        return self._ask("is-active", self.path.name).stdout.strip()

    def state(self) -> str:
        done = self._ask("is-active", self.path.name)
        said = done.stdout.strip()
        if not said and self.path.exists():
            raise NotDone(f"systemctl does not say whether it runs: {done.stderr.strip() or done.returncode}")
        return "running" if said == "active" else "" if said in ("inactive", "unknown", "") else said


_DOWN = ("inactive", "unknown", "failed")  # what systemd calls a service that does not run


def system(home: Path) -> tuple[Launchd | Systemd, Tokens]:
    return (Launchd(), Keychain(home)) if MAC else (Systemd(), TokenFile(home))


def log_file(home: Path) -> Path:
    return home / "service.log"


# Whether it is connected. The system only knows that a program runs.

BEAT = 15  # seconds
_SILENT = 180


def _state_file(home: Path) -> Path:
    return home / "slack.state"


def beat(home: Path) -> Callable[[bool], None]:
    """Called every few seconds with whether there is a connection. A change is written down; else only the time."""
    path, last = _state_file(home), None

    def tell(connected: bool) -> None:
        nonlocal last
        if connected == last and path.is_file():
            os.utime(path)
            return
        put(path, json.dumps({"connected": connected, "since": f"{datetime.now():%Y-%m-%d %H:%M}"}).encode())
        last = connected

    return tell


def heard(home: Path) -> tuple[str, bool]:
    """What the running program last said about its connection, and whether that is as it should be."""
    try:
        silent = time.time() - _state_file(home).stat().st_mtime
        state = json.loads(_state_file(home).read_text(encoding="utf-8"))
        connected, since = state["connected"], state["since"]
    except (OSError, ValueError, KeyError, TypeError):
        return "but it has not said yet whether it is connected to Slack", False
    if silent > _SILENT:
        return f"but nothing was heard of it for {silent // 60:.0f} minutes", False
    if not connected:
        return f"but not connected to Slack since {since}. It keeps trying by itself", False
    return f"and connected to Slack since {since}", True


def install(home: Path, command: list[str], tokens: dict[str, str]) -> None:
    """Start it now and at every login. If a step is refused, everything is as it was before.
    Where that cannot be had, `HalfDone` says how things are."""
    keeper, safe = system(home)
    before = keeper.path.read_bytes() if keeper.path.is_file() else None
    tokens_before = safe.load()
    keeper.stop()
    _state_file(home).unlink(missing_ok=True)
    env = {name: os.environ[name] for name in PASSED_ON if os.environ.get(name)}
    try:
        safe.save(tokens)
        put(keeper.path, keeper.describe(command, env, home, log_file(home)))
        keeper.start()
    except (NotDone, OSError) as why:
        if before is not None:
            try:
                safe.save(tokens_before)
                put(keeper.path, before)
                keeper.start()
            except (NotDone, OSError) as again:
                raise HalfDone(f"{why}. What ran before is stopped now, and could not be started: {again}") from why
            raise
        with suppress(NotDone):  # what is told is why it did not start
            keeper.stop()
        try:
            now = keeper.state()
            how = "" if now in ("", *_DOWN) else f"The system says it is {now} all the same"
        except NotDone:  # nothing can be asked, so nothing was started either, unless there was no answer to that
            how = "It may be running all the same" if isinstance(why, NoAnswer) else ""
        if how:
            raise HalfDone(f"{why}. {how}, {_KEPT}") from why
        _take_away(keeper, safe)
        raise


def remove(home: Path) -> None:
    keeper, safe = system(home)
    try:
        keeper.stop()
    except NotDone as why:
        raise HalfDone(f"{why}. It may still be running, {_KEPT}") from why
    _take_away(keeper, safe)


def _take_away(keeper: Launchd | Systemd, safe: Tokens) -> None:
    keeper.path.unlink(missing_ok=True)
    safe.forget()
