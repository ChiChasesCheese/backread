"""Slack: a mention starts the work, the draft goes to the owner in private, a press sends it.

Runs over Socket Mode, so nothing on this machine has to be reachable from outside.
Needs `pip install backread[slack]`.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.client import HTTPException

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler

from .flow import BECAME, Flow, NotAccepted, NotNow, Press
from .redact import redact
from .store import Draft, Event
from .terminal import offered, unsure
from .thread import NotRead, Said

log = logging.getLogger(__name__)
_MENTION = re.compile(r"<@[A-Z0-9]+>")
_ROOM = 2900  # a block holds 3000 characters
_REPLY = "backread_reply"  # marks a message as ours
_TAG = re.compile(r"<([^<>|]+)(?:\|([^<>]*))?>")


def plain(text: str) -> str:
    """Text that Slack shows as it is: no mentions, no hidden links, no formatting commands."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def client(token: str, **options) -> WebClient:
    """The library repeats a call when the line breaks. For a message that could mean two, so only
    an explicit "too many requests", which is a clear no, is tried again."""
    return WebClient(token, retry_handlers=[RateLimitErrorRetryHandler(max_retry_count=2)], **options)


NEEDS = frozenset({"app_mentions:read", "chat:write", "im:write", "channels:history", "groups:history"})


class BadToken(ValueError):
    """Slack does not take this token, whatever the app may do."""

    def __init__(self, name: str, why: object) -> None:
        super().__init__(f"Slack does not accept the {name} token: {why}")
        self.name = name


def _about(name: str, problem: SlackApiError) -> ValueError:
    if _later(problem) or not _refused(problem):
        return ValueError(f"Slack could not check the {name} token just now: {problem.response.get('error')}")
    return BadToken(name, problem.response.get("error"))


def check(bot: str, app: str) -> str:
    """Ask Slack whether both tokens work and the app may do what it needs. Returns the workspace's name."""
    web = client(bot)
    try:
        me = web.auth_test()
    except SlackApiError as problem:
        raise _about("bot", problem) from problem
    listed = next((str(value) for name, value in me.headers.items() if name.lower() == "x-oauth-scopes"), "")
    given = {one.strip() for one in listed.split(",")}
    if missing := sorted(NEEDS - given):
        raise ValueError(f"the app may not do everything it needs. Add {', '.join(missing)}, then install it again")
    try:
        web.apps_connections_open(app_token=app)
    except SlackApiError as problem:
        raise _about("app", problem) from problem
    return str(me.get("team") or "your workspace")


_NOBODY = {"channel_not_found", "user_not_found", "user_not_visible", "user_disabled", "cannot_dm_bot"}


def greet(bot: str, owner: str) -> None:
    """A first message to the owner, the way the drafts will come. Only this shows whether they can."""
    try:
        client(bot).chat_postMessage(
            channel=owner,
            text="Backread is being set up. Its drafts will come to you here. Nothing is posted until you press Send.",
        )
    except SlackApiError as problem:
        error = problem.response.get("error")
        if error in _NOBODY:
            raise ValueError(
                f"Slack finds nobody to write to under the member ID {owner}. "
                "In Slack, open your own profile, then Copy member ID"
            ) from problem
        if error == "messages_tab_disabled":
            raise ValueError(
                "the app has no place for messages to you. On its page at api.slack.com, under App Home, turn on the "
                "Messages Tab"
            ) from problem
        raise ValueError(f"Slack did not take a message to you: {error}") from problem


def _block(text: str) -> dict:
    return {"type": "section", "text": {"type": "plain_text", "text": text or " ", "emoji": False}}


def _text(text: str) -> dict:
    """One block, and a word when not everything fits. Not for a reply: of that, everything is shown."""
    return _block(text if len(text) <= _ROOM else text[:_ROOM] + " … (cut here)")


def _parts(text: str) -> list[str]:
    """All of the text, in pieces that each fit a block."""
    parts = []
    while len(text) > _ROOM:
        end = max(text.rfind(" ", 0, _ROOM), text.rfind("\n", 0, _ROOM)) + 1 or _ROOM
        parts.append(text[:end])
        text = text[end:]
    return [*parts, text]


def _button(label: str, action: str, value: dict, style: str | None = None) -> dict:
    button = {
        "type": "button", "text": {"type": "plain_text", "text": label}, "action_id": action,
        "value": json.dumps(value),
    }  # fmt: skip
    return button | ({"style": style} if style else {})


def _without_buttons(blocks: list[dict]) -> list[dict]:
    return [{k: v for k, v in one.items() if k != "accessory"} for one in blocks if one["type"] != "actions"]


def _sessions(event: Event, label: str, action: str) -> list[dict]:
    """The event's past sessions, each with its own button."""
    return [
        _text(f"{one.day}  {one.title}\n{one.reason}")
        | {"accessory": _button(label, action, {"event": event.id, "session": one.session})}
        for one in event.options
    ]


def _readable(text: str, people: dict[str, str]) -> str:
    """Slack's own notation as a person sees it, with a number in place of each name."""

    def one(found: re.Match) -> str:
        target, label = found[1], found[2]
        if target.startswith("@"):
            return "@" + people.get(target[1:], "someone")
        if target.startswith("#"):
            return f"#{label or 'channel'}"
        if target.startswith("!"):
            return label or "@" + target[1:].split("^")[0]
        return f"{label} ({target})" if label and label != target else target

    return _unescape(_TAG.sub(one, text))


def _whole(message: dict) -> str:
    """Alerts from other apps keep most of what they say beside the text. Files are not opened, only named."""
    parts = [message.get("text") or ""]
    for extra in message.get("attachments") or []:
        said = [extra.get(key) for key in ("pretext", "title", "text")]
        parts += [part for part in said if part] or [extra.get("fallback") or ""]
    parts += [
        f"(a file that was not opened: {file.get('filetype') or 'unknown'})" for file in message.get("files") or []
    ]
    return "\n".join(part for part in parts if part)


class Slack:
    def __init__(self, web: WebClient, owner: str) -> None:
        self.web = web
        self.owner = owner

    def tell_owner(self, text: str, blocks: list[dict] | None = None) -> dict | None:
        """A card, or if Slack refuses that, its words without buttons, so that nothing is kept from the owner.

        Gives back what it takes to change the card, if it has buttons."""
        try:
            sent = self.web.chat_postMessage(
                channel=self.owner, text=plain(text), blocks=blocks, unfurl_links=False, unfurl_media=False
            )
            bare = _without_buttons(blocks or [])
            return {"channel": sent["channel"], "ts": sent["ts"], "blocks": bare} if bare != (blocks or []) else None
        except SlackApiError as problem:
            if not blocks or not _refused(problem) or _later(problem):
                raise
            words = [f"Slack did not take this as a card ({problem.response.get('error')}), so there are no buttons:"]
            for block in blocks:
                if block["type"] == "section":
                    words.append(plain(block["text"]["text"]))
                elif block["type"] == "context":  # our own words, with the names and the link in Slack's notation
                    words.append(block["elements"][0]["text"])
            self.web.chat_postMessage(
                channel=self.owner, text="\n\n".join(words), unfurl_links=False, unfurl_media=False
            )
            return None

    def write_on(self, card: dict, text: str) -> None:
        try:
            with _answered():
                self.web.chat_update(
                    channel=card["channel"], ts=card["ts"], text=plain(text), blocks=[*card["blocks"], _block(text)]
                )
        except NotAccepted as why:
            if str(why) in _ABOUT_US:
                raise NotNow(str(why)) from why
            raise

    def _from(self, where: dict) -> dict:
        """Who asked, and the way back to it."""
        who = f"<@{where['by']}> asked in " if where.get("by") else "Asked in "
        link = ""
        try:
            found = self.web.chat_getPermalink(
                channel=where["channel"], message_ts=where.get("mention", where["thread"])
            )
            link = f" · <{found['permalink']}|open it>" if found.get("permalink") else ""
        except (SlackApiError, OSError, HTTPException):
            pass  # it is only a shortcut
        return {"type": "context", "elements": [{"type": "mrkdwn", "text": f"{who}<#{where['channel']}>{link}"}]}

    def show(self, draft: Draft) -> dict | None:
        key = {"id": draft.id, "digest": draft.digest}
        rests = "\n".join(f"{s.place}: {' '.join(s.quote.split())}" for s in draft.evidence)
        where = draft.destination
        blocks = [
            {"type": "header", "text": {"type": "plain_text", "text": f"Draft reply, version {draft.version}"}},
            self._from(where),
            _text(f"They asked: {draft.question}"),
            *map(_block, _parts(draft.text)),
            {"type": "divider"},
            _text(f"What it rests on:\n{rests}"),
            *([_text(draft.note)] if draft.note else []),  # of its own, so that long quotes cannot push it out
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": f"Goes to the thread in <#{where['channel']}>, as this app."}],
            },
            {
                "type": "actions",
                "elements": [
                    _button("Send", "send", key, "primary"), _button("Edit", "edit", key), _button("Drop", "drop", key),
                ],
            },
        ]  # fmt: skip
        return self.tell_owner(f"Draft reply: {draft.text}", blocks)

    def choose(self, event: Event) -> dict | None:
        asked = [_text(f"They asked: {event.for_owner}"), _text(unsure(event))]  # so that no question can push it out
        none = _button("None of them", "choose", {"event": event.id, "session": ""})
        blocks = [
            self._from(event.destination),
            *asked,
            *_sessions(event, "This one", "choose"),
            {"type": "actions", "elements": [none]},
        ]
        return self.tell_owner("Which past session?", blocks)

    def tell(self, event: Event, text: str) -> dict | None:
        blocks = [
            self._from(event.destination),
            _text(f"They asked: {event.for_owner}"),
            *([_text(text)] if text else []),
        ]
        if event.options:  # in a block of its own, so that a long question cannot push it out
            blocks += [_text(offered(event)), *_sessions(event, "Use this", "instead")]
        if event.again:
            blocks.append({"type": "actions", "elements": [_button("Look again", "again", {"event": event.id})]})
        return self.tell_owner(text or offered(event), blocks)

    def post(self, destination: dict, text: str, key: str) -> str:
        with _answered():
            sent = self.web.chat_postMessage(
                channel=destination["channel"], thread_ts=destination["thread"], text=plain(text),
                unfurl_links=False, unfurl_media=False,
                metadata={"event_type": _REPLY, "event_payload": {"key": key}},
            )  # fmt: skip
        return sent["ts"]

    def _replies(self, destination: dict, **limits) -> Iterator[dict]:
        cursor = None
        while True:
            page = self.web.conversations_replies(
                channel=destination["channel"], ts=destination["thread"], include_all_metadata=True, limit=200,
                cursor=cursor, **limits,
            )  # fmt: skip
            for message in page["messages"]:
                if not (cursor and message["ts"] == destination["thread"]):  # the first one may come with every page
                    yield message
            cursor = (page.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                return

    def find(self, destination: dict, key: str) -> str | None:
        for message in self._replies(destination):
            if message.get("metadata", {}).get("event_payload", {}).get("key") == key:
                return message["ts"]
        return None

    def heard(self, destination: dict) -> list[Said]:
        mention = destination.get("mention")
        if not mention or mention == destination["thread"]:
            return []  # it starts a thread, so there is nothing above it
        try:
            above = [m for m in self._replies(destination, latest=mention) if float(m["ts"]) < float(mention)]
        except SlackApiError as problem:
            raise NotRead(str(problem.response.get("error"))) from problem
        except (OSError, HTTPException) as problem:
            raise NotRead(type(problem).__name__) from problem
        people: dict[str, str] = {}
        for message in above:
            if message.get("user") and not message.get("bot_id"):
                people.setdefault(message["user"], f"person {len(people) + 1}")
        said = []
        for message in above:
            ours = message.get("metadata", {}).get("event_type") == _REPLY
            who = "this tool, earlier" if ours else people.get(message.get("user", ""), "an app")
            said.append(Said(who, _readable(_whole(message), people)))
        return said


OFFLINE = 600  # seconds
ROUND = 60  # and after this many everything is tried again, whether or not somebody pressed something
# An app that is not let in: once it is, the card can still be changed.
_ABOUT_US = {
    "token_revoked", "token_expired", "invalid_auth", "not_authed", "account_inactive", "missing_scope",
    "no_permission", "access_denied", "org_login_required", "ekm_access_denied",
}  # fmt: skip
_UNCLEAR = {"internal_error", "fatal_error", "service_unavailable", "request_timeout"}


def _refused(problem: SlackApiError) -> bool:
    """An answer that says "not ok" is a clear no. A broken server may still have kept the message."""
    return problem.response.status_code < 500 and problem.response.get("error") not in _UNCLEAR


def _later(problem: SlackApiError) -> bool:
    """Too many messages for now. Slack's pages have both spellings."""
    return problem.response.status_code == 429 or problem.response.get("error") in ("ratelimited", "rate_limited")


@contextmanager
def _answered() -> Iterator[None]:
    """Tells a clear no and a "later" apart from everything after which nobody knows."""
    try:
        yield
    except SlackApiError as problem:
        if _later(problem):
            raise NotNow(str(problem.response.get("error"))) from problem
        if _refused(problem):
            raise NotAccepted(str(problem.response.get("error"))) from problem
        raise


class Listener:
    """Turn what Slack sends into calls on the flow. Handling is quick; the work happens elsewhere."""

    def __init__(self, flow: Flow, web: WebClient) -> None:
        self.flow = flow
        self.web = web
        self.wake = threading.Event()  # there is something to look into
        self.approved = threading.Event()  # there is something to send
        self.changed = threading.Event()  # a card may say something that is no longer so

    def handle(self, kind: str, payload: dict, received: Callable[[], None] = lambda: None) -> None:
        """Tell Slack "received" at the right moment. A question is stored first, because Slack sends it
        again if we die. A press is answered first: Slack waits three seconds, and a lost press can be
        pressed again."""
        if kind != "events_api":
            received()
        if kind == "events_api":
            self._event(payload)
            received()
        elif kind == "interactive" and payload.get("type") == "block_actions":
            for action in payload["actions"]:
                self._press(action["action_id"], action.get("value"), payload)
            self.changed.set()
        elif kind == "interactive" and payload.get("type") == "view_submission":
            self._edited(payload)
            self.changed.set()

    def _event(self, payload: dict) -> None:
        event = payload["event"]
        if event.get("type") != "app_mention" or event.get("bot_id") or event.get("subtype"):
            return
        question = _readable(_MENTION.sub("", event.get("text", "")), {}).strip()
        thread = event.get("thread_ts")
        if question or thread:
            where = {"channel": event["channel"], "thread": thread or event["ts"], "mention": event["ts"]}
            where |= {"by": event["user"]} if event.get("user") else {}
            self.flow.take(payload["event_id"], question, where)
            self.wake.set()

    def _press(self, action: str, raw: str | None, payload: dict) -> None:
        by, value = payload["user"]["id"], json.loads(raw or "{}")
        if action == "choose":
            problem = self.flow.chosen(value["event"], value["session"], by)
            if problem is None:
                self.wake.set()
            how = "with this session" if value["session"] else "without a past session"
            self._answer(payload, f"Nothing changed: {problem}." if problem else f"Looking, {how}.")
            return
        if action == "instead":
            problem = self.flow.instead(value["event"], value["session"], by)
            if problem is None:
                self.wake.set()
                said = "Looking again, with this session. A draft made without it can no longer be sent."
            elif problem is Press.OVER:
                said = "Nothing changed: I am still looking, or this session is no longer offered."
            else:
                said = f"Nothing changed: {problem}."
            self._answer(payload, said)
            return
        if action == "again":
            problem = self.flow.again(value["event"], by)
            if problem is None:
                self.wake.set()
                said = "Looking again."
            elif problem is Press.OVER:
                said = "Nothing changed: I am looking already, or there is nothing to look at again."
            else:
                said = f"Nothing changed: {problem}."
            self._answer(payload, said)
            return
        if action not in ("send", "edit", "drop"):
            return
        if action == "edit":
            draft, problem = self.flow.open(value["id"], value["digest"], by)
            if draft and not problem:
                self.web.views_open(trigger_id=payload["trigger_id"], view=_form(draft))
            else:
                self._answer(payload, f"Not opened: {problem}.")
                self.flow.show_current(value["id"], by)
            return
        if action == "drop":
            problem = self.flow.drop(value["id"], value["digest"], by)
            self._answer(payload, f"Not dropped: {problem}." if problem else "Dropped.")
            if problem:
                self.flow.show_current(value["id"], by)
            return
        press, draft = self.flow.approve(value["id"], value["digest"], by)
        if press is Press.QUEUED:
            self.approved.set()
            self._answer(payload, "On its way.")
        elif press is Press.ALREADY:
            out = self.flow.store.sending(value["id"])
            self._answer(payload, "You approved this already. " + BECAME.get(out, "It goes out once."))
        elif press is Press.STALE and self.flow.event_of(value["id"]):
            self.flow.tell_owner()  # with the reason and a button
        else:
            self._answer(payload, f"Not sent: {press}.")
            self.flow.show_current(value["id"], by)

    def _answer(self, payload: dict, text: str) -> None:
        self.web.chat_postEphemeral(channel=payload["channel"]["id"], user=payload["user"]["id"], text=plain(text))

    def _edited(self, payload: dict) -> None:
        value = json.loads(payload["view"]["private_metadata"])
        boxes = payload["view"]["state"]["values"]
        text = "".join(boxes[name]["text"]["value"] or "" for name in sorted(boxes))
        problem, _ = self.flow.edit(value["id"], value["digest"], payload["user"]["id"], text)
        if problem and problem is not Press.NOT_OWNER:
            back = f" This is what you wrote:\n\n{redact(text)}" if text.strip() else ""
            self.flow.channel.tell_owner(f"Your edit was not used: {problem}.{back}")
        self.flow.tell_owner()

    def work_forever(self, stop: threading.Event, connected: Callable[[], bool] = lambda: True) -> None:
        """Look things up, one after the other. Beside it, send, and beside that, bring the cards up to date, so that
        neither waits for the slower one. All three start with what an earlier process left.

        The library connects again by itself. If that has not worked for ten minutes, this gives up,
        so that whoever keeps it running can start it afresh."""
        last = time.monotonic()
        beside = [
            threading.Thread(target=self._again_and_again, args=(*what, stop), daemon=True)
            for what in ((self._send, self.approved), (self.flow.write_on_cards, self.changed))
        ]
        for one in beside:
            one.start()
        try:
            while not stop.is_set():
                self.wake.clear()
                if connected():
                    last = time.monotonic()
                elif time.monotonic() - last > OFFLINE:
                    raise ConnectionError("no connection to Slack for ten minutes")
                if self.flow.store.moved():
                    raise FileNotFoundError("the file with the drafts was moved away; starting again makes a new one")
                self._try(self.flow.work)
                self.changed.set()
                self.wake.wait(ROUND)
        finally:
            stop.set()
            self.approved.set()
            self.changed.set()
            for one in beside:
                one.join(30)

    def _send(self) -> None:
        try:
            self.flow.deliver()
        finally:
            self.changed.set()

    def _again_and_again(self, part: Callable[[], None], signal: threading.Event, stop: threading.Event) -> None:
        """Each part has one thread, which does nothing else. When everything stops, it gets one more round."""
        while True:
            last_round = stop.is_set()
            signal.clear()
            self._try(part)
            if last_round:
                return
            if not stop.is_set():
                signal.wait(ROUND)

    def _try(self, part: Callable[[], None]) -> None:
        try:
            part()
        except Exception:
            log.exception("this round failed; trying again in a minute")


def _unescape(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _form(draft: Draft) -> dict:
    return {
        "type": "modal",
        "callback_id": "edit",
        "private_metadata": json.dumps({"id": draft.id, "digest": draft.digest}),
        "title": {"type": "plain_text", "text": "Edit the reply"},
        "submit": {"type": "plain_text", "text": "Save"},
        "blocks": [
            {
                "type": "input",
                "block_id": f"text{n}",
                "optional": True,  # so that a part can be emptied
                "label": {"type": "plain_text", "text": "It goes on here" if n else "Saving does not send it"},
                "element": {
                    "type": "plain_text_input", "action_id": "text", "multiline": True, "initial_value": part,
                },
            }
            for n, part in enumerate(_parts(draft.text))
        ],
    }  # fmt: skip


def serve(
    flow: Flow,
    web: WebClient,
    app_token: str,
    ready: Callable[[], None] = lambda: None,
    beat: Callable[[bool], None] = lambda connected: None,
    every: float = 15,
) -> None:
    """`beat` is told every few seconds whether there is a connection."""
    from slack_sdk.socket_mode.builtin import SocketModeClient
    from slack_sdk.socket_mode.response import SocketModeResponse

    listener, stop = Listener(flow, web), threading.Event()
    socket = SocketModeClient(app_token=app_token, web_client=web)

    def on_request(source, request) -> None:
        response = SocketModeResponse(envelope_id=request.envelope_id)
        listener.handle(request.type, request.payload, lambda: source.send_socket_mode_response(response))

    def watch() -> None:
        while not stop.is_set():
            connected = socket.is_connected()
            listener._try(lambda now=connected: beat(now))
            stop.wait(every if connected else min(every, 1))  # so that being back is said at once

    socket.socket_mode_request_listeners.append(on_request)
    threading.Thread(target=watch, daemon=True).start()
    try:
        socket.connect()  # it also returns when that did not work, and tries again in the background
        for _ in range(OFFLINE):
            if socket.is_connected():
                break
            time.sleep(1)
        else:
            raise ConnectionError("no connection to Slack for ten minutes")
        ready()
        listener.work_forever(stop, socket.is_connected)
    finally:
        stop.set()
        socket.close()
