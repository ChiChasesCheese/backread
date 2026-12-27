"""A small stand-in for Slack's web API on this machine, and what Slack sends for a mention or a press."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest
from approval_tools import GOOD

from backread import slack
from backread.flow import Flow
from backread.slack import Listener, Slack


def _whole(value) -> object:
    """Slack's library sends some parts as JSON inside a form."""
    return json.loads(value) if isinstance(value, str) else value


def _fits(text: object, most: int) -> bool:
    return isinstance(text, str) and 1 <= len(text) <= most


def _button_is_fine(one: dict) -> bool:
    return (
        _fits(one["text"].get("text"), 75) and _fits(one.get("action_id"), 255) and _fits(one.get("value"), 2000)
        and isinstance(json.loads(one["value"]), dict) and one.get("style", "primary") in ("primary", "danger")
    )  # fmt: skip


def complaint(method: str, given: dict) -> str | None:
    """What Slack documents that it refuses, as far as backread could run into it."""
    blocks = _whole(given.get("blocks") or [])
    for block in blocks:
        elements = block["elements"] if block["type"] == "actions" else []
        buttons = [*elements, *([block["accessory"]] if "accessory" in block else [])]
        names = [one.get("action_id") for one in elements]
        if (
            (block["type"] == "section" and not _fits(block["text"].get("text"), 3000))
            or (block["type"] == "actions" and not 1 <= len(elements) <= 25)
            or (block["type"] == "context" and not all(_fits(e["text"], 3000) for e in block["elements"]))
            or len(set(names)) < len(names)
            or not all(map(_button_is_fine, buttons))
        ):
            return "invalid_blocks"
    if len(blocks) > 50:
        return "invalid_blocks"
    if method in ("chat.postMessage", "chat.update", "chat.postEphemeral"):
        if not given.get("channel"):
            return "channel_not_found"
        if not given.get("text"):  # with blocks Slack takes it, but then the notification says nothing
            return "no_text"
    if method == "chat.getPermalink" and not (given.get("channel") and given.get("message_ts")):
        return "message_not_found" if given.get("channel") else "channel_not_found"
    if method == "chat.postEphemeral" and not given.get("user"):
        return "user_not_in_channel"
    if method == "views.open":
        view = _whole(given["view"])
        fits = _fits(view["title"]["text"], 24) and _fits(view["submit"]["text"], 24)
        fits = fits and _fits(view["private_metadata"], 3000) and 1 <= len(view["blocks"]) <= 100
        for one in view["blocks"]:
            fits = fits and _fits(one["label"]["text"], 2000) and len(one["element"]["initial_value"]) <= 3000
        if not fits or not given.get("trigger_id"):
            return "invalid_arguments"
    return None


def no_entry(method: str, shown: str) -> str | None:
    """The app's token opens the line, and the bot's token does everything else."""
    if shown.startswith("Bearer xapp-" if method == "apps.connections.open" else "Bearer xoxb-"):
        return None
    return "not_allowed_token_type" if shown.startswith("Bearer ") else "not_authed"


class FakeSlack:
    def __init__(self) -> None:
        self.messages: list[dict] = []
        self.cards: dict[str, dict] = {}  # what the owner sees now, by its time
        self.thread: list[dict] = [{"ts": "17.1", "user": "U7", "text": "the first message"}]
        self.scopes = "app_mentions:read,chat:write,im:write,channels:history,groups:history"
        self.refused: dict[str, str] = {}  # method -> the error it answers with
        self.slow: dict[str, float] = {}  # method -> seconds
        self.socket_url = ""
        self.closed = ""  # an error that every read of the thread gets. Or "cut": the line breaks
        self.first_again = True  # does a thread's first message come with every page? Slack does not say
        self.calls: list[tuple[str, dict]] = []
        self.mode = "ok"  # or: "cut" (kept, then the line breaks), "error" (a clear no), "500", "busy"
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
                if "json" in self.headers.get("Content-Type", ""):
                    given = json.loads(raw)
                else:
                    given = {k: v[0] for k, v in parse_qs(raw).items()}
                method = self.path.rsplit("/", 1)[1]
                fake.calls.append((method, given))
                time.sleep(fake.slow.get(method, 0))
                if wrong := no_entry(method, self.headers.get("Authorization") or ""):
                    status, body = 200, {"ok": False, "error": wrong}
                else:
                    status, body = fake.answer(method, given)
                if body is None:
                    self.connection.close()
                    return
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-OAuth-Scopes", fake.scopes)
                if status == 429:
                    self.send_header("Retry-After", "0")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/"

    def answer(self, method: str, given: dict) -> tuple[int, dict | None]:
        if method in self.refused:
            return 200, {"ok": False, "error": self.refused[method]}
        if wrong := complaint(method, given):
            return 200, {"ok": False, "error": wrong}
        if method == "auth.test":
            return 200, {"ok": True, "team": "Invented Inc", "user_id": "UB"}
        if method == "apps.connections.open":
            return 200, {"ok": True, "url": self.socket_url}
        public = method == "chat.postMessage" and given.get("channel") == "C1"
        if method == "chat.postMessage" and given.get("channel") == "U1":
            self.cards[ts := f"20.{len(self.cards)}"] = given
            return 200, {"ok": True, "ts": ts, "channel": "D1"}
        if method == "chat.update":
            if given["channel"] != "D1" or given["ts"] not in self.cards:
                return 200, {"ok": False, "error": "message_not_found"}
            self.cards[given["ts"]] = given
            return 200, {"ok": True, "ts": given["ts"], "channel": "D1"}
        if method == "conversations.replies":
            return self.page(given)
        if public and self.mode == "error":
            return 200, {"ok": False, "error": "is_archived"}
        if public and self.mode == "busy":
            self.mode = "ok"
            return 429, {"ok": False, "error": "ratelimited"}
        if public:
            meta = given["metadata"]
            meta = json.loads(meta) if isinstance(meta, str) else meta
            self.messages.append({"ts": f"18.{len(self.messages)}", "text": given["text"], "metadata": meta})
            if self.mode == "cut":
                return 0, None
            if self.mode == "500":
                return 500, {"ok": False, "error": "internal_error"}
        return 200, {"ok": True, "ts": "18.0", "channel": given.get("channel")}

    def page(self, given: dict) -> tuple[int, dict | None]:
        """At most two messages at a time, so that reading only the first page is noticed."""
        if self.closed:
            return 200, None if self.closed == "cut" else {"ok": False, "error": self.closed}
        root, *rest = [*self.thread, *self.messages]
        if given.get("channel") != "C1" or given.get("ts") != root["ts"]:
            return 200, {"ok": False, "error": "thread_not_found"}
        if str(given.get("include_all_metadata")).lower() not in ("true", "1"):  # not given unless asked for
            root, *rest = [{k: v for k, v in one.items() if k != "metadata"} for one in (root, *rest)]
        if latest := given.get("latest"):
            rest = [m for m in rest if float(m["ts"]) < float(latest)]
        start = int(given.get("cursor") or 0)
        more = {"next_cursor": str(start + 1)} if start + 1 < len(rest) else {}
        top = [root] if self.first_again or not start else []
        return 200, {"ok": True, "messages": [*top, *rest[start : start + 1]], "response_metadata": more}

    def to_owner(self) -> list[dict]:
        return [given for method, given in self.calls if method == "chat.postMessage" and given["channel"] == "U1"]


@pytest.fixture
def server():
    fake = FakeSlack()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()
    for method, given in fake.calls:  # Slack would open the link, and whoever wrote it could learn something
        if method == "chat.postMessage" and not given["text"].startswith("Backread is being set up."):
            assert {str(given.get(f"unfurl_{what}")).lower() for what in ("links", "media")} <= {"false", "0"}


@pytest.fixture
def bot(make, server):
    def one(ask=GOOD) -> Listener:
        flow: Flow = make(ask)
        web = slack.client("xoxb-invented", base_url=server.url)
        flow.channel, flow.owner = Slack(web, "U1"), "U1"
        server.flow = flow
        return Listener(flow, web)

    return one


def mention(text="<@B1> why is the locker page slow?", event_id="Ev1", **more) -> dict:
    event = {"type": "app_mention", "user": "U7", "text": text, "channel": "C1", "ts": "17.1"} | more
    return {"event_id": event_id, "event": event}


def buttons(message: dict) -> dict[str, str]:
    blocks = message["blocks"]
    blocks = json.loads(blocks) if isinstance(blocks, str) else blocks
    return {e["action_id"]: e["value"] for b in blocks if b["type"] == "actions" for e in b["elements"]}


def press(action: str, value: str, user="U1") -> dict:
    return {
        "type": "block_actions", "user": {"id": user}, "channel": {"id": "D1"}, "trigger_id": "t",
        "actions": [{"action_id": action, "value": value}],
    }  # fmt: skip


def beside(message: dict) -> dict[str, tuple[str, str]]:
    """The text of each block with a button beside it -> that button's action and value."""
    blocks = message["blocks"]
    blocks = json.loads(blocks) if isinstance(blocks, str) else blocks
    with_one = [(b["text"]["text"], b["accessory"]) for b in blocks if "accessory" in b]
    return {text: (button["action_id"], button["value"]) for text, button in with_one}


def words(message: dict) -> list[tuple]:
    """A whole card as its owner sees it: each block with its text, its small print or its buttons."""
    blocks = message["blocks"]
    seen = []
    for one in json.loads(blocks) if isinstance(blocks, str) else blocks:
        inside = [
            e["text"] if one["type"] == "context" else (e["text"]["text"], e["action_id"], e.get("style"))
            for e in [*one.get("elements", []), *([one["accessory"]] if "accessory" in one else [])]
        ]
        seen.append((one["type"], *([one["text"]["text"]] if "text" in one else []), *inside))
    return seen


def until(done) -> None:
    for _ in range(500):
        if done():
            return
        time.sleep(0.02)
    raise AssertionError("it did not happen within ten seconds")
