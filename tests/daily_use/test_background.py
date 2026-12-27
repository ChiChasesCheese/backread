"""Running in the background: one test per requirement in changes/006, specs/background.

These use stand-ins. test_real_service.py does the same with the real launchd, keychain and systemd.
"""

from __future__ import annotations

import functools
import json
import os
import plistlib
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from service_tools import APP, BOT
from slack_tools import buttons, mention, press

from backread import cli, service, slack
from backread.cli import main
from backread.slack import Listener
from backread.store import Store


def settings(machine, home) -> tuple[list[str], dict[str, str], bytes]:
    """The command and the environment that the system was told to use."""
    keeper, _ = service.system(home)
    raw = keeper.path.read_bytes()
    if machine.mac:
        plist = plistlib.loads(raw)
        return plist["ProgramArguments"], plist["EnvironmentVariables"], raw
    lines = raw.decode().splitlines()
    unquoted = [line.split("=", 1)[1] for line in lines if line.startswith(("ExecStart=", "Environment="))]
    words = json.loads("[" + unquoted[0].replace('" "', '", "') + "]")
    return words, dict(json.loads(one).split("=", 1) for one in unquoted[1:]), raw


def test_BG_1_it_starts_at_login_and_again_after_a_crash(install, machine, home, tmp_path, capsys):
    assert install("--per-day", "7") == 0
    command, env, raw = settings(machine, home)
    if machine.mac:
        plist = plistlib.loads(raw)
        assert plist["RunAtLoad"] is plist["KeepAlive"] is True and plist["ThrottleInterval"] <= 60
        assert "Library/LaunchAgents" in str(service.system(home)[0].path)
    else:
        assert b"Restart=always" in raw and b"WantedBy=default.target" in raw and b"StartLimitIntervalSec=0" in raw
    assert command[:5] == [sys.executable, "-P", "-m", "backread.cli", "slack"]
    assert command[command.index("--default-repo") + 1] == str(tmp_path / "code")  # it starts in another folder
    assert command[command.index("--per-day") + 1] == "7"
    assert env["BACKREAD_HOME"] == str(home) and str(tmp_path / "bin") in env["PATH"]  # to find `claude`
    starts_in = plistlib.loads(raw)["WorkingDirectory"] if machine.mac else raw.decode()
    assert starts_in == str(home) if machine.mac else f"\nWorkingDirectory={home}\n" in starts_in
    if machine.mac:
        assert "listening in Invented Inc" in capsys.readouterr().out
    service.beat(home)(True)  # what it runs says this; test_plain_words.py has the rest
    assert main(["service", "status"]) == 0
    assert "backread in the background: running" in capsys.readouterr().out


def test_BG_1_what_the_owner_reads_after_it(install, machine, home, monkeypatch, capsys):
    keeper, tokens = service.system(home)
    rest = (
        "It sent you a message in Slack just now. If you did not get it, --owner is somebody else, and they would see "
        "your drafts: take it away, and install it again with your own member ID.\n"
        f"Its settings are in {keeper.path}\nThe tokens are in {tokens.where}\n"
        "Take it away with: backread service remove\n"
    )
    yet = "Started, but not connected to Invented Inc yet. `backread service status` shows what it says.\n"
    monkeypatch.setattr(cli, "LISTENING", "it never says this")
    assert install("--wait", "0") == 0 and capsys.readouterr().out == yet + rest
    log = home / "service.log"
    assert log.stat().st_mode & 0o777 == 0o600
    start = service.install

    def says_so_later(*given) -> None:
        start(*given)
        threading.Timer(0.3, lambda: log.write_bytes(b"\xff odd\nit never says this\n")).start()

    monkeypatch.setattr(service, "install", says_so_later)
    assert install("--wait", "9") == 0
    now = "Running, and listening in Invented Inc. It starts again by itself after a crash and when you log in.\n"
    said = capsys.readouterr()
    assert said.out == now + rest
    assert "Asking Claude one short question, to see whether it answers here." in said.err


def test_BG_1_what_it_is_told_to_run_is_a_command_that_works(install, machine, home, monkeypatch):
    install("--minutes", "3")
    command, _, _ = settings(machine, home)
    ran = []
    monkeypatch.setattr(cli, "_slack", lambda args, home: ran.append(args) or 0)
    assert main(command[4:]) == 0
    assert (ran[0].owner, ran[0].minutes, ran[0].per_day) == ("U1", 3.0, 20)


def test_BG_2_the_tokens_are_nowhere_to_be_seen(install, machine, home, capsys):
    install()
    _, _, raw = settings(machine, home)
    shown = capsys.readouterr()
    everywhere = raw.decode() + machine.calls + shown.out + shown.err + (home / "service.log").read_text()
    assert BOT not in everywhere and APP not in everywhere
    assert service.system(home)[1].load() == {"bot": BOT, "app": APP}
    if not machine.mac:
        assert (home / "slack-tokens.json").stat().st_mode & 0o077 == 0


def test_BG_2_a_locked_keychain_is_explained_without_the_token(install, machine, home, capsys):
    if not machine.mac:
        pytest.skip("only macOS has one")
    machine.state("security.state").with_name("security.state.locked").touch()
    assert install() == 2
    said = capsys.readouterr().err
    assert "User interaction is not allowed" in said and "run this in Terminal on the Mac itself" in said
    assert BOT not in said and not service.system(home)[0].path.exists()


def test_BG_3_one_command_takes_all_of_it_away(install, machine, home, desk, capsys):
    install()
    main(["index", "--root", str(desk.root.parent)])
    assert main(["service", "remove"]) == 0
    keeper, tokens = service.system(home)
    assert not keeper.path.exists() and tokens.load() == {} and keeper.state() == ""
    assert (home / "index.db").exists() and f"still in {home}" in capsys.readouterr().out
    assert main(["service", "status"]) == 3
    assert "not installed" in capsys.readouterr().out
    assert main(["service", "remove"]) == 0  # nothing there is fine too


def test_BG_3_installing_again_replaces_it_and_does_not_ask_twice(install, machine, home, typed):
    install("--per-day", "3")
    install("--per-day", "9")
    command, _, _ = settings(machine, home)
    assert command[command.index("--per-day") + 1] == "9"
    assert len(typed) == 2


def test_BG_4_only_one_listens(home, monkeypatch, server, capsys):
    monkeypatch.setenv("SLACK_BOT_TOKEN", BOT)
    monkeypatch.setenv("SLACK_APP_TOKEN", APP)
    second = []

    def serve(*args, **options):
        second.append(main(["slack", "--owner", "U1"]))

    monkeypatch.setattr(slack, "serve", serve)
    assert main(["slack", "--owner", "U1"]) == 0
    assert second == [2]
    assert "already listening" in capsys.readouterr().err
    assert main(["slack", "--owner", "U1"]) == 0  # the first one has ended
    assert not [path.name for path in home.iterdir() if path.is_file() and path.stat().st_mode & 0o077]


def test_BG_4_what_is_missing_is_said(machine, home, monkeypatch, capsys):
    assert main(["slack", "--owner", "U1"]) == 2
    assert "Set SLACK_BOT_TOKEN and SLACK_APP_TOKEN first" in capsys.readouterr().err
    monkeypatch.setenv("SLACK_BOT_TOKEN", BOT)
    monkeypatch.setenv("SLACK_APP_TOKEN", APP)
    monkeypatch.setitem(sys.modules, "slack_sdk", None)  # as if it were not installed
    monkeypatch.delitem(sys.modules, "backread.slack")
    monkeypatch.delattr("backread.slack")
    assert main(["slack", "--owner", "U1"]) == 2
    assert "pip install 'backread[slack]'" in capsys.readouterr().err


def test_BG_4_a_terminal_leaves_what_belongs_to_slack_alone(home, play, monkeypatch, tmp_path):
    play.will(claims=[], findings=[], sentences=[])
    home.mkdir()
    store = Store(home / "slack.db")
    store.take("Ev1", "from Slack", {"channel": "C1", "thread": "1"}, 20)
    main(["draft", "mine", "--start", "fresh", "--repo", str(tmp_path)])
    assert [event.question for event in store.events("new")] == ["from Slack"]
    assert [event.question for event in Store(home / "flow.db").events("done")] == ["mine"]


class Ran(Exception):
    pass


@pytest.fixture
def background(home, desk, play, server, monkeypatch):
    """`backread slack` as the service starts it, up to the point where it would connect."""
    monkeypatch.setenv("SLACK_BOT_TOKEN", BOT)
    monkeypatch.setenv("SLACK_APP_TOKEN", APP)
    monkeypatch.setattr(slack, "client", functools.partial(slack.client, base_url=server.url))

    def one(*more: str, question: str) -> str:
        def serve(flow, web, *_):
            Listener(flow, web).handle("events_api", mention(question, event_id=question))
            flow.work()

        monkeypatch.setattr(slack, "serve", serve)
        assert main(["slack", "--owner", "U1", "--root", str(desk.root), *more]) == 0
        return json.dumps(server.to_owner()[-1])

    return one


def test_BG_5_an_unknown_repository_is_said(background, desk, play, shop, tmp_path, monkeypatch):
    shop.commit("start", app_py="retries = 5\n")
    desk.session("css", datetime.now(UTC), ("user", "footer"), ("assistant", "Sticky."), cwd=str(tmp_path / "gone"))
    proof = {"entry": "E1", "quote": "retries = 5"}
    play.will(
        ("read_file", {"path": "app.py"}), findings=[{"text": "Five times.", "evidence": [proof]}],
        sentences=[{"text": "It retries five times.", "facts": ["F1"]}],
    )  # fmt: skip
    monkeypatch.chdir(shop.root)  # where it was started says nothing
    said = background(question="how often does the kiosk retry?")
    assert "I was not told which repository to look in" in said and "No past session covers this" in said
    [only] = play.runs
    assert "<list>" in only["prompt"]  # it looked over the past sessions, and into no code

    said = background("--default-repo", str(shop.root), question="how often does the kiosk retry, again?")
    assert "It retries five times." in said
    assert "No past session covers this" in said  # the owner should know that it started from nothing


def test_BG_5_a_past_session_goes_before_the_default(background, desk, play, shop, tmp_path):
    shop.commit("start", app_py="retries = 5\n")
    desk.session(
        "kiosk", datetime(2026, 3, 4, tzinfo=UTC), ("user", "kiosk QX-77"),
        ("assistant", "It fails because retries = 1."), cwd=str(shop.root),
    )  # fmt: skip
    proof = {"entry": "E1", "quote": "retries = 5"}
    claim = {"text": "It tries once", "quote": "because retries = 1", "recheck": "", "claim": "C1", "now": "changed"}
    play.will(
        ("read_file", {"path": "app.py"}), claims=[claim | {"evidence": [proof]}],
        sentences=[{"text": "It retries five times.", "facts": ["F1"]}],
        verdicts=[{"candidate": "A", "answers": "yes", "quote": "It fails because retries = 1.", "reason": "same"}],
    )  # fmt: skip
    (tmp_path / "other").mkdir()
    said = background("--default-repo", str(tmp_path / "other"), question="kiosk QX-77 again?")
    assert "which repository" not in said and "app.py:1" in said


@pytest.mark.parametrize(
    ("wrong", "said"),
    [
        ({"scopes": "chat:write,im:write,app_mentions:read"}, "Add channels:history, groups:history"),
        ({"refused": {"auth.test": "invalid_auth"}}, "does not accept the bot token: invalid_auth"),
        ({"refused": {"apps.connections.open": "not_allowed_token_type"}}, "does not accept the app token"),
        ({}, "`claude` was not found"),
    ],
)
def test_BG_6_what_would_not_work_is_not_installed(install, machine, home, server, monkeypatch, wrong, said, capsys):
    if not wrong:
        monkeypatch.setattr(cli.shutil, "which", lambda name: None if name == "claude" else name)
    for name, value in wrong.items():
        setattr(server, name, value)
    assert install() == 2
    error = capsys.readouterr().err
    assert "Nothing was installed: " in error and said in error
    keeper, tokens = service.system(home)
    assert not keeper.path.exists() and tokens.load() == {} and keeper.state() == ""


def test_BG_6_a_swapped_token_is_noticed_before_it_is_sent_anywhere(install, home, server, monkeypatch, capsys):
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: APP if "bot" in prompt else BOT)
    assert install() == 2
    assert "the bot token should start with xoxb-" in capsys.readouterr().err
    assert server.calls == []


def test_BG_6_a_token_is_never_typed_where_it_would_show(home, play, tmp_path):
    play.will()
    ran = subprocess.run(
        [sys.executable, "-m", "backread.cli", "service", "install", "--owner", "U1", "--root", str(tmp_path)],
        input=f"{BOT}\n{APP}\n",
        text=True, capture_output=True, start_new_session=True, check=False,
        env=os.environ | {"PYTHONPATH": str(Path(__file__).parents[2] / "src")},
    )  # fmt: skip
    assert ran.returncode == 2 and "can only be typed in a terminal" in ran.stderr


def test_BG_6_nothing_stays_when_the_system_refuses(install, machine, home, capsys):
    machine.breaks()
    assert install() == 2
    keeper, tokens = service.system(home)
    assert ("Bootstrap failed: 125" if machine.mac else "Failed to connect to bus") in capsys.readouterr().err
    assert not keeper.path.exists() and tokens.load() == {}


def test_BG_6_a_program_that_is_not_there_is_named(install, machine, home, monkeypatch, capsys):
    name = "launchctl" if machine.mac else "systemctl"
    monkeypatch.setattr(service, name.upper(), str(machine.folder / "gone" / name))
    assert install() == 2
    assert f"Nothing was installed: {name} could not be run: FileNotFoundError" in capsys.readouterr().err
    keeper, tokens = service.system(home)
    assert not keeper.path.exists() and tokens.load() == {}


def test_BG_3_what_was_not_stopped_is_not_called_removed(install, machine, home, monkeypatch, capsys):
    assert install() == 0
    keeper, tokens = service.system(home)
    if machine.mac:  # it says yes, and nothing happens
        monkeypatch.setattr(service.time, "sleep", lambda seconds: None)
        monkeypatch.setattr(service, "LAUNCHCTL", str(machine.folder / "deaf"))
        (machine.folder / "deaf").write_text("#!/bin/sh\n[ $1 = bootout ] || echo ' state = running'\n")
        (machine.folder / "deaf").chmod(0o755)
    else:
        machine.breaks()
    capsys.readouterr()
    assert main(["service", "remove"]) == 2
    said = capsys.readouterr()
    assert "did not stop it" in said.err and "its settings and tokens are still there. Try again with" in said.err
    assert keeper.path.exists() and tokens.load() == {"bot": BOT, "app": APP} and said.out == ""


@pytest.mark.parametrize("machine", ["linux"], indirect=True)
def test_BG_3_not_being_able_to_ask_is_not_called_stopped(install, machine, home, capsys):
    assert install() == 0
    machine.breaks()
    capsys.readouterr()
    assert main(["service", "status"]) == 2
    said = capsys.readouterr()
    assert said.out == "" and "systemctl does not say whether it runs: Failed to connect to bus" in said.err


@pytest.mark.parametrize("machine", ["linux"], indirect=True)
@pytest.mark.parametrize(
    ("says", "stopped"), [("inactive", True), ("unknown", True), ("failed", True), ("activating", False)]
)
def test_BG_3_stopped_is_what_systemd_says_it_is(install, machine, home, capsys, says, stopped):
    assert install() == 0
    machine.breaks(says)
    assert main(["service", "remove"]) == (0 if stopped else 2)
    assert service.system(home)[0].path.exists() is not stopped


@pytest.mark.parametrize("machine", ["linux"], indirect=True)
def test_BG_3_what_may_run_all_the_same_can_still_be_taken_away(install, machine, home, capsys):
    """Neither the start nor the stop got through, and the system says that it is starting."""
    broken = machine.breaks("activating")
    assert install() == 2
    said = capsys.readouterr().err
    assert "It did not start: systemctl said: Access denied. The system says it is activating all the same" in said
    keeper, tokens = service.system(home)
    assert keeper.path.exists() and tokens.load() == {"bot": BOT, "app": APP}
    broken.unlink()
    assert main(["service", "remove"]) == 0
    assert not keeper.path.exists() and tokens.load() == {}


def test_BG_3_no_answer_is_not_a_no(install, machine, home, monkeypatch, capsys):
    """It did what it was asked, but too late to say so, and says nothing more."""
    real, late = subprocess.run, []

    def run(command, **how):
        if late and command[0] != service.SECURITY:
            raise subprocess.TimeoutExpired(command, 60)
        done = real(command, **how)
        if {"bootstrap", "enable"} & {*command}:
            late.append(command)
            raise subprocess.TimeoutExpired(command, 60)
        return done

    monkeypatch.setattr(subprocess, "run", run)
    assert install() == 2
    said = capsys.readouterr().err
    assert "It did not start:" in said and "It may be running all the same, so its settings and tokens" in said
    keeper, tokens = service.system(home)
    assert keeper.path.exists() and tokens.load() == {"bot": BOT, "app": APP}


def test_BG_3_the_one_from_before_may_not_come_back_either(install, machine, home, capsys):
    assert install() == 0
    keeper, tokens = service.system(home)
    before = keeper.path.read_bytes()
    machine.breaks("" if machine.mac else "inactive")
    assert install("--per-day", "8") == 2
    said = capsys.readouterr().err
    assert "Nothing was installed" not in said and "What ran before is stopped now, and could not be started" in said
    assert keeper.path.read_bytes() == before and tokens.load() == {"bot": BOT, "app": APP}


@pytest.mark.parametrize("machine", ["linux"], indirect=True)
@pytest.mark.parametrize("says", ["inactive", "failed"])
def test_BG_3_what_never_started_leaves_nothing_behind(install, machine, home, capsys, says):
    machine.breaks(says)
    assert install() == 2
    keeper, tokens = service.system(home)
    assert not keeper.path.exists() and tokens.load() == {}
    assert "Nothing was installed: systemctl said: Access denied" in capsys.readouterr().err


def test_BG_1_what_the_system_is_told_word_for_word(monkeypatch, tmp_path):
    """A percent sign, a dollar and a quote mean something to systemd. test_real_service.py asks the real ones."""
    monkeypatch.setattr(service, "_PAUSE", 30)
    command, env = ["/usr/bin/python3", "-m", "x y", '50% "$1"'], {"PATH": "/a b:/c", "KEY": "1$2%"}
    home, log = Path("/home/me/100%"), Path("/home/me/100%/slack.log")
    assert plistlib.loads(service.Launchd().describe(command, env, home, log)) == {
        "Label": "backread.slack", "ProgramArguments": command, "EnvironmentVariables": env,
        "WorkingDirectory": "/home/me/100%", "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30,
        "Umask": 0o77, "StandardOutPath": "/home/me/100%/slack.log", "StandardErrorPath": "/home/me/100%/slack.log",
    }  # fmt: skip
    assert service.Systemd().describe(command, env, home, log).decode().splitlines() == [
        "[Unit]", "Description=backread answers mentions in Slack", "StartLimitIntervalSec=0",
        "[Service]", 'ExecStart="/usr/bin/python3" "-m" "x y" "50%% \\"$$1\\""',
        'Environment="PATH=/a b:/c"', 'Environment="KEY=1$2%%"',
        "WorkingDirectory=/home/me/100%%", "Restart=always", "RestartSec=30", "UMask=0077",
        "StandardOutput=append:/home/me/100%%/slack.log", "StandardError=inherit",
        "[Install]", "WantedBy=default.target",
    ]  # fmt: skip


# Over a live line, with the library that Slack provides


@pytest.fixture
def live(bot, server, line, make, monkeypatch):
    """`slack.serve` in a thread, connected to the stand-in."""
    listener = bot()
    web = slack.client(BOT, base_url=server.url)
    ended: list[BaseException] = []

    def run() -> None:
        try:
            slack.serve(listener.flow, web, APP)
        except BaseException as why:
            ended.append(why)

    # A store belongs to several threads here, as it does in the real program.
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert line.wait(lambda: line.connections)
    return ended


def until(what, seconds: float = 20) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.05)
    return False


def envelope(number: int, kind: str, payload: dict) -> dict:
    return {"envelope_id": f"E{number}", "type": kind, "payload": payload, "accepts_response_payload": False}


def test_from_a_mention_to_a_reply_over_a_live_line(live, line, server):
    line.send(envelope(1, "events_api", mention()))
    assert line.wait(lambda: {"envelope_id": "E1"} in [{"envelope_id": a.get("envelope_id")} for a in line.answers])
    assert until(server.to_owner)
    line.send(envelope(2, "interactive", press("send", buttons(server.to_owner()[-1])["send"])))
    assert until(lambda: server.messages)
    assert server.messages[0]["text"].startswith("The index is there now")


def test_BG_1_a_line_that_drops_is_taken_up_again(live, line, server):
    line.cut()
    assert line.wait(lambda: len(line.connections) == 2, 60)
    line.send(envelope(1, "events_api", mention()))
    assert until(server.to_owner)


def test_BG_1_it_ends_when_the_line_stays_down_so_that_it_is_started_afresh(bot, monkeypatch):
    monkeypatch.setattr(slack, "OFFLINE", 0.2)
    listener = bot()
    listener.wake.wait = lambda seconds: time.sleep(0.05)
    with pytest.raises(ConnectionError):
        listener.work_forever(threading.Event(), lambda: False)


def test_BG_1_it_asks_the_line_itself_whether_it_is_up(line, server, monkeypatch):
    given = []
    monkeypatch.setattr(
        slack.Listener, "work_forever", lambda self, stop, connected: given.extend([connected, connected()])
    )
    slack.serve(SimpleNamespace(write_on_cards=lambda: None), slack.client(BOT, base_url=server.url), APP)
    connected, while_it_was_up = given
    assert while_it_was_up is True and not connected()  # it is over now


class Away:
    """Plays Slack's own client while there is no way to Slack: it says so, and tries again by itself."""

    def __init__(self, *, seconds: float, **_) -> None:
        self.left, self.socket_mode_request_listeners, self.closed = seconds, [], False

    def connect(self) -> None:
        pass

    def is_connected(self) -> bool:
        return self.left <= 0

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(("seconds", "comes_back"), [(3, True), (599, True), (601, False)])
def test_BG_1_at_the_start_too_slack_may_be_away_for_ten_minutes(server, monkeypatch, seconds, comes_back):
    away, order = Away(seconds=seconds), []

    def sleep(this_long: float) -> None:
        away.left -= this_long

    monkeypatch.setattr("slack_sdk.socket_mode.builtin.SocketModeClient", lambda **_: away)
    monkeypatch.setattr(slack.time, "sleep", sleep)
    monkeypatch.setattr(slack.Listener, "work_forever", lambda *_: order.append("works"))
    flow, web = SimpleNamespace(write_on_cards=lambda: None), slack.client(BOT, base_url=server.url)
    if comes_back:
        slack.serve(flow, web, APP, lambda: order.append(f"ready, with {away.left:.0f} s to wait"))
        assert order == ["ready, with 0 s to wait", "works"]
    else:
        with pytest.raises(ConnectionError, match="no connection to Slack for ten minutes"):
            slack.serve(flow, web, APP, lambda: order.append("ready"))
        assert order == []
    assert away.closed


def test_BG_1_the_ten_minutes_count_from_the_last_time_it_was_connected(bot, monkeypatch):
    now, seen = [1000.0], []
    monkeypatch.setattr(slack.time, "monotonic", lambda: now[0])
    listener = bot()

    def connected() -> bool:
        """An hour connected, nine minutes away, back for a moment, and then away for good."""
        minute = len(seen)
        seen.append(minute)
        now[0] += 60
        return minute < 60 or minute == 69

    listener.wake.wait = lambda seconds: None
    with pytest.raises(ConnectionError, match="no connection to Slack for ten minutes"):
        listener.work_forever(threading.Event(), connected)
    assert len(seen) == 69 + 1 + 11


# The command itself, as the system starts it: nothing in it is replaced but the address of Slack

AS_IT_IS = """
import functools, sys
from backread import cli, slack
slack.client = functools.partial(slack.client, base_url=sys.argv[1])
sys.exit(cli.main(["slack", *sys.argv[2:]]))
"""


@pytest.fixture
def command(home, desk, play, server, line, tmp_path):
    """Start it, and see what it prints while it runs."""
    started: list[subprocess.Popen] = []
    src = str(Path(cli.__file__).parents[1])
    env = os.environ | {"PYTHONPATH": src, "PYTHONUNBUFFERED": ""}
    if sys.platform == "darwin":  # not into a real keychain
        env |= {"SLACK_BOT_TOKEN": BOT, "SLACK_APP_TOKEN": APP}
    else:
        service.system(home)[1].save({"bot": BOT, "app": APP})

    def start(*options: object) -> tuple[subprocess.Popen, Path, Path]:
        said, errors = tmp_path / "said", tmp_path / "errors"
        words = [sys.executable, "-c", AS_IT_IS, server.url, "--owner", "U1", *map(str, options)]
        with said.open("w") as out, errors.open("w") as err:
            started.append(subprocess.Popen(words, stdout=out, stderr=err, cwd=tmp_path, env=env))
        return started[-1], said, errors

    yield start
    for one in started:
        one.kill()
        one.wait()


def test_BG_1_the_whole_command_from_a_mention_to_a_reply(command, home, desk, shop, play, server, line):
    shop.commit("start", app_py="retries = 5\n")
    desk.root.mkdir()
    play.will(
        ("read_file", {"path": "app.py"}),
        findings=[{"text": "It tries five times", "evidence": [{"entry": "E1", "quote": "retries = 5"}]}],
        sentences=[{"text": "It retries five times.", "facts": ["F1"]}], pick="none",
    )  # fmt: skip
    server.refused["chat.update"] = "internal_error"  # so that there is something for the log
    running, said, errors = command(
        "--root", desk.root, "--default-repo", shop.root, "--per-day", "1", "--model", "haiku"
    )
    assert until(lambda: "Listening. Anything that waits for you stays when this stops." in said.read_text())
    assert until(lambda: service.heard(home)[1], 5)
    line.send(envelope(1, "events_api", mention()))
    assert until(server.to_owner)
    [draft] = server.to_owner()
    assert "It retries five times." in json.dumps(draft)
    line.send(envelope(2, "interactive", press("send", buttons(draft)["send"], user="U2")))  # not the owner
    line.send(envelope(3, "events_api", mention(event_id="Ev2")))  # one more than the day allows
    assert until(lambda: len(server.to_owner()) == 2)
    assert "More than 1 questions in a day" in json.dumps(server.to_owner()[1]) and not server.messages
    line.send(envelope(4, "interactive", press("send", buttons(draft)["send"])))
    assert until(lambda: "internal_error" in errors.read_text())
    running.send_signal(signal.SIGINT)
    assert running.wait(30) == 0
    assert [message["text"].split("\n")[0] for message in server.messages] == ["It retries five times."]
    assert "this round failed" in errors.read_text() and "Traceback" not in errors.read_text()
    assert {run["args"][run["args"].index("--model") + 1] for run in play.runs} == {"haiku"}


def test_BG_1_what_slack_does_not_accept_ends_it_with_the_reason(command, server):
    server.refused["apps.connections.open"] = "invalid_auth"
    running, said, errors = command()
    assert running.wait(30) == 1
    assert errors.read_text().rstrip().endswith("Stopped: invalid_auth") and "Traceback" not in errors.read_text()
    assert said.read_text() == ""
