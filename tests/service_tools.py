"""Stand-ins for the programs that keep something running and keep a secret, and for Slack's socket."""

from __future__ import annotations

import base64
import functools
import hashlib
import json
import socket
import struct
import sys
import threading
from pathlib import Path

import pytest
from evidence_tools import Shop

from backread import cli, service, slack
from backread.cli import main

BOT, APP = "xoxb-1111-invented", "xapp-1-invented"

# Every stand-in writes down how it was called, since that is what other accounts on the machine could see.
SECURITY = """
import shlex
def do(words):
    kept = json.load(open(state)) if os.path.exists(state) else {}
    given = dict(zip(words[1::1], words[2::1]))
    key = given["-s"] + "|" + given["-a"]
    if words[0] == "add-generic-password":
        kept[key] = given["-w"]
    elif words[0] == "find-generic-password":
        if key not in kept: sys.exit("could not be found")
        print(kept[key] if "-w" in words else f'class: "genp" "acct"="{key}"')
    else:
        kept.pop(key, None)
    json.dump(kept, open(state, "w"))
if os.path.exists(state + ".locked"): sys.exit("User interaction is not allowed.")
if args == ["-i"]:
    for line in sys.stdin: do(shlex.split(line))
else:
    do(args)
"""
LAUNCHCTL = """
import plistlib
if args[0] == "bootstrap":
    if os.path.exists(state + ".broken"): sys.exit("Bootstrap failed: 125: Domain does not support specified action")
    plist = plistlib.load(open(args[2], "rb"))
    json.dump({"at": args[1] + "/" + plist["Label"]}, open(state, "w"))
    said = "2026-12-22 Listening. Anything that waits for you stays when this stops.\\n"
    open(plist["StandardOutPath"], "a").write(said)
elif not os.path.exists(state) or json.load(open(state))["at"] != args[1]:
    sys.exit(113)
elif args[0] == "bootout":
    os.remove(state)
else:
    print("backread.slack = {\\n\\tstate = running\\n\\tpid = 4711\\n}")
"""
SYSTEMCTL = """
folder = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ["HOME"], ".config"), "systemd/user")
known = json.load(open(state)) if os.path.exists(state) else {"read": {}, "on": []}
def text(name): return open(os.path.join(folder, name)).read()
def keep(): json.dump(known, open(state, "w"))
if args[0] != "--user": sys.exit("Interactive authentication required.")
verb, words = args[1], args[2:]
names = [word for word in words if word != "--now"]
if os.path.exists(state + ".broken"):  # empty: there is no bus, so nothing can be asked. Else what `is-active` says
    known = open(state + ".broken").read()
    if known and verb == "is-active": print(known); sys.exit(3)
    sys.exit("Access denied" if known else "Failed to connect to bus: No medium found")
if verb == "is-active":
    on = names[0] in known["on"]
    print("active" if on else "inactive"); sys.exit(0 if on else 3)
if verb == "daemon-reload" and not words:
    known["read"] = {name: text(name) for name in os.listdir(folder)}; keep()
elif verb == "enable" and "--now" in words:
    # The real one reads the file again by itself here. Not relying on that costs one call.
    if known["read"].get(names[0]) != text(names[0]): sys.exit("The unit file changed on disk. Run daemon-reload.")
    known["on"].append(names[0]); keep()
elif verb == "disable" and "--now" in words:
    text(names[0]); known["on"] = [one for one in known["on"] if one != names[0]]; keep()
else:
    sys.exit("Unknown command verb, or only half of it")
"""
HEAD = "#!{python}\nimport json, os, sys\nargs, state = sys.argv[1:], {state!r}\n"
HEAD += "open({calls!r}, 'a').write(json.dumps([os.path.basename(sys.argv[0]), *args]) + '\\n')\n"


class Machine:
    def __init__(self, folder: Path, monkeypatch, mac: bool) -> None:
        self.folder, self.mac = folder, mac
        folder.mkdir()
        for name, body in (("security", SECURITY), ("launchctl", LAUNCHCTL), ("systemctl", SYSTEMCTL)):
            script = folder / name
            head = HEAD.format(python=sys.executable, state=str(self.state(name)), calls=str(folder / "calls"))
            script.write_text(head + body)
            script.chmod(0o755)
            monkeypatch.setattr(service, name.upper(), str(script))
        monkeypatch.setattr(service, "MAC", mac)

    def breaks(self, says: str = "") -> Path:
        """While this file is there, the system refuses. `says`: what systemd still answers to how it is."""
        broken = self.folder / f"{'launchctl' if self.mac else 'systemctl'}.state.broken"
        broken.write_text(says)
        return broken

    def state(self, name: str) -> Path:
        return self.folder / f"{name}.state"

    @property
    def calls(self) -> str:
        path = self.folder / "calls"
        return path.read_text() if path.exists() else ""


@pytest.fixture(params=["mac", "linux"])
def machine(request, tmp_path, monkeypatch) -> Machine:
    return Machine(tmp_path / "machine", monkeypatch, request.param == "mac")


class Line:
    """The other end of Socket Mode: takes a connection, sends what the test gives it, keeps the answers."""

    def __init__(self) -> None:
        # Slack's library speaks plainly to any port but 443, so no certificate is needed.
        self._door = socket.create_server(("localhost", 0))
        self.url = f"ws://localhost:{self._door.getsockname()[1]}/link"
        self.connections: list[socket.socket] = []
        self.answers: list[dict] = []
        self.changed = threading.Condition()
        threading.Thread(target=self._take, daemon=True).start()

    def _take(self) -> None:
        while True:
            try:
                one, _ = self._door.accept()
            except OSError:
                return
            asked = b""
            while b"\r\n\r\n" not in asked:
                asked += one.recv(4096)
            [key] = [
                line.split(": ")[1] for line in asked.decode().split("\r\n") if line.startswith("Sec-WebSocket-Key")
            ]
            sign = hashlib.sha1(f"{key.strip()}258EAFA5-E914-47DA-95CA-C5AB0DC85B11".encode()).digest()
            accept = base64.b64encode(sign).decode()
            one.sendall(
                "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n".encode()
            )
            with self.changed:
                self.connections.append(one)
                self.changed.notify_all()
            threading.Thread(target=self._listen, args=(one,), daemon=True).start()

    def _listen(self, one: socket.socket) -> None:
        def take(count: int) -> bytes:
            data = b""
            while len(data) < count:
                more = one.recv(count - len(data))
                if not more:
                    raise OSError
                data += more
            return data

        try:
            while True:
                first, second = take(2)
                size = second & 127
                size = struct.unpack("!H", take(2))[0] if size == 126 else size
                mask, data = take(4), take(size)
                data = bytes(b ^ mask[n % 4] for n, b in enumerate(data))
                if first & 15 == 9:
                    one.sendall(bytes([0x8A, len(data)]) + data)  # a pong for its ping
                elif first & 15 == 1:
                    with self.changed:
                        self.answers.append(json.loads(data))
                        self.changed.notify_all()
        except OSError:
            return

    def send(self, message: dict) -> None:
        data = json.dumps(message).encode()
        size = bytes([len(data)]) if len(data) < 126 else b"\x7e" + struct.pack("!H", len(data))
        self.connections[-1].sendall(b"\x81" + size + data)

    def wait(self, for_what, seconds: float = 20) -> bool:
        with self.changed:
            return self.changed.wait_for(for_what, seconds)

    def cut(self) -> None:
        self.connections[-1].shutdown(socket.SHUT_RDWR)

    def close(self) -> None:
        self._door.close()


@pytest.fixture
def line(server, monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    made = Line()
    server.socket_url = made.url
    yield made
    made.close()


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def typed(monkeypatch) -> list[str]:
    """What the person was asked for."""
    asked: list[str] = []

    def answer(prompt: str) -> str:
        asked.append(prompt)
        return BOT if "bot" in prompt else APP

    monkeypatch.setattr(cli.getpass, "getpass", answer)
    return asked


@pytest.fixture
def install(home, machine, play, server, typed, monkeypatch, tmp_path):
    """`backread service install`, with a repository, a folder of sessions and a Claude that answers."""
    play.will()
    monkeypatch.setattr(slack, "client", functools.partial(slack.client, base_url=server.url))
    Shop(tmp_path / "code").commit("start", app_py="retries = 5\n")
    (tmp_path / "sessions").mkdir()
    monkeypatch.chdir(tmp_path)

    def run(*more: str) -> int:
        start = ["service", "install", "--owner", "U1", "--default-repo", "code", "--root", "sessions", "--wait", "1"]
        return main([*start, *more])

    return run
