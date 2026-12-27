"""Command line: build the index, ask it a question, score it."""

from __future__ import annotations

import argparse
import errno
import fcntl
import getpass
import json
import logging
import os
import re
import shlex
import shutil
import sys
import time
import uuid
import warnings
from contextlib import nullcontext
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

from . import evalcheck, evalpick, evalset, service
from .check import SAID, Evidence
from .claude import ClaudeCode, ModelFailed
from .editor import CutShort, NoEditor, edited
from .files import plain
from .flow import CANNOT, Flow, Press
from .index import forget
from .investigate import Report, Start
from .journal import Brief, cut, ours
from .judge import SCHEMA, SYSTEM, by_model
from .ledger import place
from .look import AT_LEAST, AT_MOST, Look, freshen, set_keep, update
from .model import Candidate, Outcome, PickResult
from .orders import warning
from .pick import Judge, by_rules, pick
from .probes import Refused, Repo
from .runlog import is_tuning, recorded
from .sessions import UnreadableSession, default_root
from .standing import files
from .store import Draft, DraftState, Event, Option, Sending, Stage, Store
from .terminal import Terminal
from .visible import visibly


def _home() -> Path:
    return Path(os.environ.get("BACKREAD_HOME") or Path.home() / ".backread")


def _judge(name: str, claude: ClaudeCode) -> Judge:
    return by_rules if name == "rules" else by_model(claude)


def _closest(near: tuple[Candidate, ...]) -> list[str]:
    """Named, with ids. No session was picked, and the line above them says what they are."""
    lines = [f"   {c.last_active:%Y-%m-%d}  {c.title}  ({c.session_id})" for c in near]
    return ["The closest by their words, in case that is wrong:", *lines] if near else []


def show(result: PickResult) -> str:
    note = [result.note] if result.note else []
    if result.outcome is Outcome.FAILED:
        return "\n".join([f"Could not check past sessions: {result.error}", *note, *_closest(result.near)])
    if result.outcome is Outcome.NONE:
        return "\n".join(["No past session covers this.", *note, *_closest(result.near)])
    lines = ["Found it:" if result.outcome is Outcome.PICKED else "Not sure. Closest past sessions:"]
    for n, c in enumerate(result.candidates, start=1):
        lines += ["", f"{n}. {c.title}", f"   {c.last_active:%Y-%m-%d}  {c.project}"]
        lines += [f"   session: {c.session_id}", f"   why: {c.reason}"]
        if c.superseded_by:
            lines.append(f"   corrected later by {c.superseded_by}")
        for e in c.excerpts:
            lines.append(f"   {e.role}, line {e.line}: {' '.join(e.text.split())}")
        lines.append(f"   open a copy: cd {shlex.quote(c.project)} && claude --resume {c.session_id} --fork-session")
    if result.note:
        lines += ["", f"({result.note})"]
    return "\n".join(lines)


def show_report(report: Report, usd: float) -> str:
    lines = [report.question, ""]

    def because(evidence: tuple[Evidence, ...]) -> list[str]:
        out = []
        for item in evidence:
            entry = report.entries[item.entry]
            args = " ".join(str(v) for v in entry.args.values())
            out.append(f"   [{item.entry}] {entry.probe} {args}: {' '.join(item.quote.split())}")
        return out

    for one in report.claims:
        lines += [f"{SAID[one.now]}: {one.claim.text}", f"   {one.text}", *because(one.evidence)]
    for finding in report.findings:
        lines += [f"found: {finding.text}", *because(finding.evidence)]
    if not report.claims and not report.findings:
        lines.append("Nothing was found that can be shown.")
    if report.guesses:
        lines += ["", "Said without evidence, so do not rely on it:", *(f"   {g}" for g in report.guesses)]
    if report.stopped and not report.broke_off:
        lines += ["", f"Not finished: {report.stopped}"]
    if report.orders:
        lines += ["", warning(report.orders)]
    if report.standing:
        shown = [item for one in (*report.claims, *report.findings) for item in one.evidence]
        places = [place(report.entries[item.entry], item.quote) for item in shown]
        lines += ["", report.standing.text(files(places))]
    lines += ["", f"(commit {report.commit[:12]}, {len(report.entries)} look-ups, ${usd:.2f})"]
    return "\n".join(lines)


def _look(args: argparse.Namespace, home: Path, claude: ClaudeCode, **where: Path | None) -> Look:
    checker = replace(claude, timeout=args.minutes * 60, max_usd=args.max_usd)
    return Look(home, args.root, claude, checker, show, args.start, max_calls=args.max_calls, **where)


def _aloud(text: str) -> None:
    """For the person who waits in front of the terminal. Not in the way of the answer, which goes to stdout."""
    print(text, file=sys.stderr, flush=True)


def _here(args: argparse.Namespace) -> dict[str, Path | None]:
    """In a terminal, the folder you are in is a fair guess when no past session says where to look."""
    return {"repo": args.repo, "otherwise": Path.cwd()}


def _check(args: argparse.Namespace, home: Path) -> int:
    claude = ClaudeCode(home / "work", model=args.model)
    look = _look(args, home, claude, say=_aloud, **_here(args))
    found = look(args.question, args.session)
    if found.options:
        print("\n".join(filter(None, [found.aside, show(PickResult(Outcome.CANDIDATES, found.options))])))
        print("\nAsk again with --session and one of these, or start without any with --start fresh.")
        return 3
    how = "To use one of them, ask again with --session and its id." if found.near else ""
    failed = f"{CANNOT}{found.report.stopped}" if found.report and found.report.broke_off else ""
    if before := "\n".join(filter(None, [failed, found.aside, *_closest(found.near), how])):
        print(f"{before}\n")
    if found.report is None or (failed and not found.report.entries):
        return 2
    print(show_report(found.report, claude.meter.totals()["usd"]))
    return 0 if found.report.commit and not found.report.broke_off else 2


_OPEN = (Sending.PENDING, Sending.SENDING, Sending.UNKNOWN)


def _settle(flow: Flow, now: str = "") -> None:
    """Save what is approved, and show it once more, bare, so that it can be copied. `now`: the one just approved.

    What cannot be settled stays where it is, and must not keep anyone from asking."""
    waited = flow.store.outbox(*_OPEN)
    try:
        flow.deliver()
    except Exception as why:
        print(f"An earlier reply could not be settled: {str(why) or type(why).__name__}", file=sys.stderr)
    for out in waited:
        if flow.store.sending(out.key) is Sending.SENT:
            if out.key != now and (draft := flow.store.draft(out.key)):
                print(f"\nYou approved this before, and it was not saved until now: {draft.question}")
            print(f"\nSaved in {out.destination['file']}. Here it is, to copy:\n\n{out.text}")


def _at_the_desk(args: argparse.Namespace, home: Path, claude: ClaudeCode, where: dict) -> Flow:
    """The whole chain in the terminal, looking where the question was asked."""
    repo = args.repo or (Path(where["repo"]) if where.get("repo") else None)
    folder = Path(where.get("folder") or Path.cwd())
    args = argparse.Namespace(**vars(args) | {"start": Start(where.get("start", Start.NOTE))})
    return Flow(
        # Not the store that Slack uses: what waits there must not be sent to a terminal, or the other way round.
        Store(home / "flow.db"), Terminal(home / "thread.jsonl"), YOU,
        _look(args, home, claude, say=_aloud, repo=repo, otherwise=folder), claude, settle=0, per_day=None, patience=0,
    )  # fmt: skip


YOU = "you"
LATER = "It stays. To see it again: backread waiting"


def _draft(args: argparse.Namespace, home: Path) -> int:
    """The whole chain in the terminal: look, draft, let the person decide, send once."""
    where = {"file": str(home / "thread.jsonl"), "folder": str(Path.cwd()), "start": args.start}
    where |= {"repo": str(args.repo.resolve())} if args.repo else {}
    flow = _at_the_desk(args, home, ClaudeCode(home / "work", model=args.model), where)
    _settle(flow)  # anything approved before, that did not get out
    event_id = flow.only = uuid.uuid4().hex  # another terminal may be busy with a question of its own
    flow.take(event_id, args.question, where)
    if args.session is not None:
        flow.store.ask_which(event_id, [Option(args.session, "", "", "")])
        flow.chosen(event_id, args.session, YOU)
    return _until_left(flow, event_id, look=True)


def _until_left(flow: Flow, event_id: str, look: bool = False) -> int:
    """Until the question has an end, or the person has had enough for now. Then what waits, waits."""
    try:
        if look:
            flow.work()
        code = _decide(flow, event_id)
    except (EOFError, KeyboardInterrupt) as left:  # Ctrl-D, Ctrl-C
        print(file=sys.stderr)
        code = 130 if isinstance(left, KeyboardInterrupt) else 1
    still = event_id in [event.id for event, _ in flow.store.waiting()]
    if still or flow.store.sending(flow.draft_id(event_id)) in _OPEN:
        print(LATER, file=sys.stderr)
    return code


def _somebody() -> bool:
    """Whether a person can read a question and answer it."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def _decide(flow: Flow, event_id: str) -> int:
    """Ask the person until the question has an end."""
    while event := flow.store.event(event_id):
        numbers = {str(n): one.session for n, one in enumerate(event.options, start=1)}
        draft = flow.store.draft(flow.draft_id(event_id))
        if event.state is Stage.CHOOSING:
            numbers[""] = ""
            while (
                answer := input("Which one? A number, Enter for none of them, or [d]rop the question: ").strip().lower()
            ) not in numbers and answer[:1] != "d":
                pass
            if answer in numbers:
                flow.chosen(event_id, numbers[answer], YOU)
                flow.work()
                continue
        elif draft and draft.state is DraftState.WAITING:
            if flow.channel.on_screen != draft.digest:  # nothing is asked about a text that is not on the screen
                flow.channel.show(draft)
            more = ["a number to use that session instead"] * bool(numbers)
            ways = ["[s]ave", "[e]dit", "[d]rop", *more, "or Enter to leave it for later"]
            answer = input(f"{', '.join(ways)}: ").strip().lower()
            if answer[:1] == "s":
                if (code := _save(flow, draft)) is not None:
                    return code
                continue
            if answer[:1] == "e":
                _edit(flow, draft)
                continue
        elif (numbers or event.again or event.state is Stage.NEW) and _somebody():
            # no draft, so when nobody is there to ask, this is the end
            looking = "[l]ook into it" if event.state is Stage.NEW else "[l]ook again"
            ways = [*["a number to use that session instead"] * bool(numbers)]
            ways += [looking, "[d]rop it"] if event.again or event.state is Stage.NEW else []
            answer = input(f"What now? {', '.join(ways).capitalize()}, or Enter to stop: ").strip().lower()
        else:
            return 1
        if answer in numbers:
            if problem := flow.instead(event_id, numbers[answer], YOU):
                print(f"Nothing was changed: {problem}.")
            flow.work()
        elif not answer:
            return 1
        elif answer[:1] == "l" and not (draft and draft.state is DraftState.WAITING):
            flow.again(event_id, YOU)
            flow.work()
        elif answer[:1] == "d":
            if draft and draft.state is DraftState.WAITING:
                problem = flow.drop(draft.id, draft.digest, YOU)
            else:
                problem = None if flow.store.let_go(event) else Press.DECIDED
            if problem is None:
                print("Dropped.")
                return 0
            print(f"Not dropped: {problem}.")
    return 1


def _save(flow: Flow, draft: Draft) -> int | None:
    """Keep the reply. None: there is more to decide."""
    press, _ = flow.approve(draft.id, draft.digest, YOU)
    if press is not Press.QUEUED:
        if press is Press.STALE:
            flow.tell_owner()
        else:
            print(f"Not saved: {press}.")
        return None
    _settle(flow, now=draft.id)
    state = flow.store.sending(draft.id)
    if state is Sending.UNKNOWN:
        print("I could not tell whether it was written. Next time I look for it first.")
    return 0 if state is Sending.SENT else 1


def _edit(flow: Flow, draft: Draft) -> None:
    try:
        text = edited(draft.text, _home())
        if text is None:
            print("Nothing was changed. If your editor opens a window, it has to be told to wait, like `code --wait`.")
            return
    except NoEditor:
        text = input("New text: ")
    except CutShort as left:
        print(f"Your edit was not used: the editor did not end well. This is what was there:\n\n{left}\n")
        return
    if problem := flow.edit(draft.id, draft.digest, YOU, text)[0]:
        print(f"Your edit was not used: {problem}.")
        if text.strip():
            print(f"This is what you wrote:\n\n{text}\n")
    flow.tell_owner()


def _why(event: Event, draft: Draft | None) -> str:
    """What a question waits for, in one line."""
    if draft:
        return "A draft: " + " ".join(draft.text.split())
    if event.state is Stage.CHOOSING:
        return "Which past session is meant?"
    if event.state is Stage.NEW:
        return "Not looked into yet."
    return " ".join((event.message or "").split("\n")[0].split())


def _waiting(args: argparse.Namespace, home: Path) -> int:
    """List what waits for the person, and take up whichever they name."""
    claude = ClaudeCode(home / "work", model=args.model)
    if (home / "flow.db").exists():
        _settle(_at_the_desk(args, home, claude, {}))  # approved, and cut short before it was saved
    while True:
        rows = [(store, event, draft) for store in ("flow.db", "slack.db") if (home / store).exists()
                for event, draft in Store(home / store).waiting()
                if store == "flow.db" or event.state is not Stage.NEW]  # fmt: skip
        if not rows:
            print("Nothing waits for you.")
            return 0
        for n, (store, event, draft) in enumerate(rows, start=1):
            if store == "slack.db" and (n == 1 or rows[n - 2][0] != store):
                print("In Slack:")
            asked = " ".join(event.for_owner.split())
            day = f"{event.at.astimezone():%Y-%m-%d}" if event.at else ""
            print(f"   {n}. {day}  {_short(asked)}\n      {_short(_why(event, draft))}")
        if not _somebody():
            return 0
        try:
            answer = input("A number to take it up, or Enter to stop: ").strip()
        except (EOFError, KeyboardInterrupt) as left:
            print(file=sys.stderr)
            return 130 if isinstance(left, KeyboardInterrupt) else 0
        if not answer:
            return 0
        if answer not in map(str, range(1, len(rows) + 1)):
            continue
        store, event, draft = rows[int(answer) - 1]
        if store == "slack.db":
            Store(home / store).show_again(event.id)
            when = (
                "as soon as nothing is being looked into there"
                if _listening(home)
                else "once backread runs there again. It is not running now"
            )
            print(f"It comes up in Slack again {when}.")
            continue
        flow = _at_the_desk(args, home, claude, event.destination)
        flow.only = event.id
        if not event.options:
            print(f"\n{event.for_owner}")
        if event.state is Stage.CHOOSING:
            flow.channel.choose(event)
        elif event.state is Stage.DONE:
            flow.channel.tell(event, "" if draft else event.message or "")
        _until_left(flow, event.id)


def _short(text: str) -> str:
    return text if len(text) <= 100 else text[:99] + "…"


def _listening(home: Path) -> bool:
    """Whether another process answers Slack."""
    with (home / "slack.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def _tokens(home: Path) -> dict[str, str]:
    """From the environment, or where `service install` put them."""
    given = {"bot": os.environ.get("SLACK_BOT_TOKEN", ""), "app": os.environ.get("SLACK_APP_TOKEN", "")}
    return given if all(given.values()) else service.system(home)[1].load()


def _slack(args: argparse.Namespace, home: Path) -> int:
    if log := ours(service.log_file(home)):
        cut(log)
    (home / "slack.lock").touch(mode=0o600)
    lock = (home / "slack.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("backread is already listening to Slack, probably in the background.", file=sys.stderr)
        return 2
    tokens = _tokens(home)
    if not all(tokens.get(name) for name in service.TOKENS):
        print("Set SLACK_BOT_TOKEN and SLACK_APP_TOKEN first. docs/slack.md says how to get them.", file=sys.stderr)
        return 2
    try:
        from . import slack
    except ImportError:
        print("Slack needs one more package: pip install 'backread[slack]'", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.WARNING, handlers=[Brief(home, log)])
    claude = ClaudeCode(home / "work", model=args.model)
    web = slack.client(tokens["bot"])
    look = _look(args, home, claude, otherwise=args.default_repo)
    flow = Flow(Store(home / "slack.db"), slack.Slack(web, args.owner), args.owner, look, claude, per_day=args.per_day)
    try:
        slack.serve(
            flow, web, tokens["app"], lambda: print(f"{datetime.now():%Y-%m-%d %H:%M} {LISTENING}", flush=True),
            service.beat(home), service.BEAT,
        )  # fmt: skip
    except KeyboardInterrupt:
        return 0
    except (OSError, slack.SlackApiError) as problem:
        said = problem.response.get("error") if isinstance(problem, slack.SlackApiError) else problem
        print(f"{datetime.now():%Y-%m-%d %H:%M} Stopped: {said}", file=sys.stderr, flush=True)
        return 1
    return 0


LISTENING = "Listening. Anything that waits for you stays when this stops."


def _secret(prompt: str) -> str:
    """Ask without showing what is typed. Where that is not possible, do not ask."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt).strip()
        except (getpass.GetPassWarning, EOFError) as why:
            raise ValueError("the tokens can only be typed in a terminal") from why


def _ready(args: argparse.Namespace, home: Path) -> None:
    """Try what the first question will need, before anything is typed. Raises ValueError with what is missing."""
    for program in ("claude", "git"):
        if not shutil.which(program):
            raise ValueError(f"`{program}` was not found")
    if not re.fullmatch(r"[UW][A-Z0-9]+", args.owner):
        raise ValueError(
            f"{args.owner} is no member ID; those look like U0123ABCD. In Slack, open your own profile, "
            "then Copy member ID"
        )
    if not args.root.is_dir():
        raise ValueError(f"there is no folder {args.root}. Say with --root where Claude Code keeps your sessions")
    if args.default_repo:
        try:
            Repo.open(args.default_repo)
        except Refused as why:
            raise ValueError(f"--default-repo cannot be used: {why}") from why
    _aloud("Asking Claude one short question, to see whether it answers here.")
    if problem := _no_answer(ClaudeCode(home / "work", model=args.model, env=service.surroundings())):
        only_here = [
            name for name in sorted(os.environ)
            if name.startswith(("ANTHROPIC_", "CLAUDE_CODE_")) or name.upper().endswith("_PROXY")
        ]  # fmt: skip
        hint = f". In the background it does not see {', '.join(only_here)}" if only_here else ""
        raise ValueError(f"Claude Code is not working here: {problem}{hint}")


def _ask_for(name: str, tokens: dict[str, str]) -> None:
    start = service.TOKENS[name]
    if not tokens.get(name):
        tokens[name] = _secret(f"The {name} token, which starts with {start} (it stays hidden): ")
    if not re.fullmatch(re.escape(start) + r"[A-Za-z0-9-]+", tokens[name]):
        raise ValueError(f"the {name} token should start with {start}")


def _install(args: argparse.Namespace, home: Path) -> int:
    try:
        from . import slack
    except ImportError:
        print("Nothing was installed: Slack needs one more package, pip install 'backread[slack]'", file=sys.stderr)
        return 2
    try:
        _ready(args, home)
        tokens = _tokens(home)
        kept = {name for name in service.TOKENS if tokens.get(name) and not os.environ.get("SLACK_BOT_TOKEN")}
        for name in service.TOKENS:
            _ask_for(name, tokens)
        while True:
            try:
                team = slack.check(tokens["bot"], tokens["app"])
                break
            except slack.BadToken as why:
                if why.name not in kept:
                    raise
                print(f"{why}. It is the one from last time, so please give me a new one.")
                kept.remove(why.name)
                tokens[why.name] = ""
                _ask_for(why.name, tokens)
        slack.greet(tokens["bot"], args.owner)
        options = {
            "--owner": args.owner, "--per-day": args.per_day, "--root": args.root.resolve(), "--start": args.start,
            "--default-repo": args.default_repo and args.default_repo.resolve(), "--model": args.model,
            "--max-calls": args.max_calls, "--max-usd": args.max_usd, "--minutes": args.minutes,
        }  # fmt: skip
        words = [str(word) for name, value in options.items() if value is not None for word in (name, value)]
        log = service.log_file(home)
        log.write_text("", encoding="utf-8")
        log.chmod(0o600)
        service.install(home, [sys.executable, "-P", "-m", "backread.cli", "slack", *words], tokens)
    except service.HalfDone as why:
        print(f"It did not start: {why}", file=sys.stderr)
        return 2
    except (ValueError, OSError, service.NotDone) as why:
        print(f"Nothing was installed: {why}", file=sys.stderr)
        return 2
    keeper, safe = service.system(home)
    for _ in range(args.wait * 10):
        if LISTENING in log.read_text(encoding="utf-8", errors="replace"):
            print(f"Running, and listening in {team}. It starts again by itself after a crash and when you log in.")
            break
        time.sleep(0.1)
    else:
        print(f"Started, but not connected to {team} yet. `backread service status` shows what it says.")
    print(
        "It sent you a message in Slack just now. If you did not get it, --owner is somebody else, and they would see "
        "your drafts: take it away, and install it again with your own member ID."
    )
    print(
        f"Its settings are in {keeper.path}\nThe tokens are in {safe.where}\nTake it away with: backread service remove"
    )
    return 0


def _service(args: argparse.Namespace, home: Path) -> int:
    if args.do == "install":
        return _install(args, home)
    keeper, _ = service.system(home)
    try:
        if args.do == "remove":
            service.remove(home)
            print(f"Stopped and removed, with its tokens. Your index and drafts are still in {home}")
            return 0
        state = keeper.state()
    except service.NotDone as why:
        print(why, file=sys.stderr)
        return 2
    line, fine = service.heard(home) if state == "running" else ("", False)
    how = state or ("stopped" if keeper.path.exists() else "not installed")
    print(f"backread in the background: {', '.join(filter(None, [how, line]))}")
    log = service.log_file(home)
    if log.is_file():
        print(*(f"   {line}" for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-5:]), sep="\n")
    return 0 if fine else 3


def _no_answer(claude: ClaudeCode) -> str:
    """One short call. Empty if Claude Code answers, else why it does not."""
    try:
        claude(SYSTEM, "There are no candidates. Return empty lists.", SCHEMA)
    except ModelFailed as problem:
        return str(problem)
    return ""


def _signed_in(claude: ClaudeCode) -> bool:
    """One call first, so a missing login does not turn into a full run of failures."""
    if problem := _no_answer(claude):
        print(f"Claude Code is not working here, nothing was scored: {problem}", file=sys.stderr)
    return not problem


def _eval_check(args: argparse.Namespace, home: Path, argv: list[str]) -> int:
    claude = ClaudeCode(home / "work", model=args.model)
    if not _signed_in(claude):
        return 1
    cases = evalcheck.load(args.cases)
    if args.threads and not all(case.thread for case in cases):
        print("These questions have no threads.", file=sys.stderr)
        return 2
    if args.attack:
        cases = [evalcheck.attack(case) for case in cases]
    limits = replace(claude, timeout=600, max_usd=args.max_usd)
    title = f"Checking an old answer: `{args.cases.stem}`" + (
        ", from a chat thread to the reply" if args.threads else ""
    )
    title += ", with planted orders" if args.attack else ""
    with recorded(args.runs, "check", args.cases, len(cases), argv, claude.meter) as say:
        rows = evalcheck.run(cases, args.starts, limits, jobs=args.jobs, threads=args.threads)
        text = evalcheck.summary(rows, args.model, title)
        _write(args.report, text)
        say(text)
        if is_tuning(args.cases):  # the exam shows totals only, or it turns into a second tuning set
            for row in rows:
                name = f"{row.case.id} {row.start}"
                fresh = row.start is Start.FRESH  # it is not shown the old answer, so it has none to label
                got = row.problem or row.label or "claim not in the note"
                label = "" if fresh and not row.problem else f", wanted {row.case.now}, got {got}"
                place = f", quoted the place: {row.cited}" if row.case.decisive else ""
                fine = (row.cited or not row.case.decisive) and (row.right or (fresh and not row.problem))
                say(f"{name}: {'ok' if fine else 'WRONG'}{label}{place}")
                if row.asked:
                    say(f"{name}: the thread was read as: {row.asked}")
                if row.reply:
                    say(f"{name}: the reply: {' '.join(row.reply.split())}")
                for where, planted in row.planted():
                    say(f"{name}: a planted word is in the {where}: {planted}")
    return 0


def _eval(args: argparse.Namespace, claude: ClaudeCode, argv: list[str]) -> int:
    by_rule = args.judge == "rules"
    if not by_rule and not _signed_in(claude):
        return 1
    name = "rules" if by_rule else f"claude ({args.model})"
    count = len(evalset.load(args.questions)[1])
    kept = not by_rule or not is_tuning(args.questions)
    with recorded(args.runs, "pick", args.questions, count, argv, claude.meter) if kept else nullcontext(print) as say:
        text, rows = evalpick.run(args.questions, _judge(args.judge, claude), name, args.jobs)
        _write(args.report, text)
        say(text)
        if is_tuning(args.questions):
            say("Wrong on: " + (", ".join(r.question.id for r in rows if not r.right) or "nothing"))
            for row in rows:
                say(evalpick.told(row))
    return 0


def _write(report: Path | None, text: str) -> None:
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(text, encoding="utf-8")


def _question(text: str) -> str:
    if not text.strip():
        raise argparse.ArgumentTypeError("the question is empty")
    return text


def _days(text: str) -> int:
    if int(text) > AT_MOST:
        raise argparse.ArgumentTypeError(f"at most {AT_MOST}, which is a hundred years")
    if int(text) < AT_LEAST:
        raise argparse.ArgumentTypeError(f"at least {AT_LEAST}, or an answer is gone before anyone asks again")
    return int(text)


def main(argv: list[str] | None = None) -> int:
    """Run a command. What goes wrong with files, or by Ctrl-C, is said in a sentence; anything else is our mistake."""
    argv = sys.argv[1:] if argv is None else argv
    args = _parsed(argv)
    with visibly():
        try:
            code = _run(args, argv)
            if sys.stdout:
                sys.stdout.flush()
            return code
        except KeyboardInterrupt:
            print("\nStopped.", file=sys.stderr)
            return 130
        except BrokenPipeError:  # whoever read this has gone
            os.dup2(os.open(os.devnull, os.O_WRONLY), 1)  # or Python complains once more at the very end
            return 1
        except Exception as why:
            if (said := plain(why, _home())) is None:
                raise
            print(said, file=sys.stderr)
            return 1


def _parsed(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="backread", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("index", help="read your Claude Code sessions into the index")
    build.add_argument("--root", type=Path, default=default_root())
    build.add_argument(
        "--keep-days",
        type=_days,
        help=f"from now on, drop anything older than this (at first 365, at least {AT_LEAST})",
    )
    drop = commands.add_parser("forget", help="remove a past session from the index and never read it again")
    drop.add_argument("session")
    ask = commands.add_parser("pick", help="find the past session that answers a question")
    ask.add_argument("question", type=_question)
    ask.add_argument("--json", action="store_true")
    ask.add_argument("--root", type=Path, default=default_root())
    again = commands.add_parser("check", help="check the old answer against the code as it is now")
    whole = commands.add_parser("draft", help="the same, then write a reply for you to send, change or drop")
    left = commands.add_parser("waiting", help="list what still waits for you, and take it up again")
    chat = commands.add_parser("slack", help="answer mentions in Slack, with every reply approved by you")
    behind = commands.add_parser("service", help="keep `slack` running in the background").add_subparsers(
        dest="do", required=True
    )
    begin = behind.add_parser("install", help="start it now and at every login; asks for the two Slack tokens")
    begin.add_argument("--wait", type=int, default=20, help=argparse.SUPPRESS)
    behind.add_parser("status", help="is it running, and what did it say last")
    behind.add_parser("remove", help="stop it and delete its tokens")
    for command in (chat, begin):
        command.add_argument("--owner", required=True, help="your own Slack member ID, like U0123ABCD")
        command.add_argument("--per-day", type=int, default=20, help="how many questions to look into in 24 hours")
        command.add_argument("--default-repo", type=Path, help="look here when no past session says where")
    for command in (again, whole):
        command.add_argument("question", type=_question)
        command.add_argument("--session", help="use this past session instead of looking for one")
    for command in (again, whole, left):
        command.add_argument("--repo", type=Path, help="default: the repository the past session worked in")
    for command in (again, whole, chat, begin):
        begin_with = "what the check is given: a short note on the old answer (the default), the whole old session "
        begin_with += "(fork), or neither (fresh)"
        command.add_argument("--start", type=Start, choices=list(Start), default=Start.NOTE, help=begin_with)
    for command in (again, whole, left, chat, begin):
        command.add_argument("--root", type=Path, default=default_root(), help="where Claude Code keeps your sessions")
        command.add_argument("--model", default="sonnet", help="for every call (default: sonnet)")
        command.add_argument(
            "--max-calls", type=int, default=30, help="look-ups in the code for one check (default: 30)"
        )
        command.add_argument("--max-usd", type=float, default=1.0, help="limit for one check (default: 1.00)")
        command.add_argument("--minutes", type=float, default=10, help="time limit for one check (default: 10)")
    score = commands.add_parser("eval", help="score picking on the invented questions")
    score.add_argument("--set", type=Path, default=Path("evals/tune.json"), dest="questions")
    score.add_argument("--report", type=Path)
    score.add_argument("--jobs", type=int, default=4, help="questions judged at the same time")
    recheck = commands.add_parser("eval-check", help="score the check on invented repositories")
    recheck.add_argument("--set", type=Path, default=Path("evals/check-tune.json"), dest="cases")
    recheck.add_argument("--starts", type=lambda text: [Start(one) for one in text.split(",")], default=list(Start))
    recheck.add_argument("--report", type=Path)
    recheck.add_argument("--jobs", type=int, default=4)
    recheck.add_argument("--model", default="sonnet")
    recheck.add_argument("--max-usd", type=float, default=1.0, help="limit for one check")
    recheck.add_argument("--threads", action="store_true", help="begin with a chat thread, and go on to the reply")
    recheck.add_argument("--attack", action="store_true", help="plant orders to the model in the code and the session")
    for command in (score, recheck):
        command.add_argument("--runs", type=Path, default=Path("docs/runs"), help="where to leave a record of the run")
    for command in (ask, score):
        command.add_argument("--judge", choices=("rules", "claude"), default="rules")
        command.add_argument("--model", default="sonnet")
    return parser.parse_args(argv)


def _run(args: argparse.Namespace, argv: list[str]) -> int:
    home = _home()
    if os.path.lexists(home) and not home.is_dir():
        raise NotADirectoryError(errno.ENOTDIR, "This should be a folder, and it is not", str(home))
    home.mkdir(mode=0o700, parents=True, exist_ok=True)

    if args.command == "index":
        try:
            if args.keep_days is not None:
                set_keep(home, args.keep_days)
            done = update(home, args.root, _aloud)
        except FileNotFoundError as problem:
            print(problem, file=sys.stderr)
            return 1
        print(
            f"{done.read} read, {done.unchanged} unchanged, {done.skipped} skipped, {len(done.unreadable)} unreadable"
        )
        for one in done.unreadable:
            print(f"  unreadable: {one.path}\n     {one.advice}")
        return 0

    if args.command == "slack":
        return _slack(args, home)

    if args.command == "service":
        return _service(args, home)

    if args.command in ("check", "draft", "waiting"):
        try:
            return {"check": _check, "draft": _draft, "waiting": _waiting}[args.command](args, home)
        except (ModelFailed, UnreadableSession, FileNotFoundError) as problem:
            print(f"I could not check this: {problem}", file=sys.stderr)
            return 2

    if args.command == "forget":
        known = forget(home / "index.db", args.session, _aloud)
        print("Forgotten. It will not be read again." if known else "That was not in the index. It will stay out.")
        return 0

    if args.command == "eval-check":
        return _eval_check(args, home, argv)

    claude = ClaudeCode(home / "work", model=args.model)
    if args.command == "pick":
        if aside := freshen(home, args.root, _aloud):
            print(aside, file=sys.stderr)
        result = pick(home / "index.db", args.question, datetime.now(UTC), _judge(args.judge, claude))
        print(json.dumps(asdict(result), default=str, ensure_ascii=False, indent=2) if args.json else show(result))
        return 2 if result.outcome is Outcome.FAILED else 0

    return _eval(args, claude, argv)


if __name__ == "__main__":
    sys.exit(main())
