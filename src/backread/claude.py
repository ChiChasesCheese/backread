"""Run a question through the person's own Claude Code login.

It never gets a built-in tool, a settings file or someone else's MCP server, and it
leaves no session behind. What it may do on top of that is passed in, by name.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock

from .redact import redact


class ModelFailed(Exception):
    """The model gave no usable answer. The text says why."""


class Unavailable(ModelFailed):
    """Claude Code itself does not work: not there, not signed in, over its limit, offline. So would the next call."""


@dataclass(frozen=True, slots=True)
class Reply:
    answer: dict
    usd: float
    turns: int


@dataclass(slots=True)
class Meter:
    """What a number of calls add up to. Copies of one ClaudeCode share it."""

    calls: int = 0
    failed: int = 0
    usd: float = 0.0
    models: set[str] = field(default_factory=set)
    _lock: Lock = field(default_factory=Lock, repr=False)

    def add(self, said: dict, failed: bool) -> None:
        with self._lock:
            self.calls += 1
            self.failed += failed
            self.usd += float(said.get("total_cost_usd") or 0)
            self.models |= set(said.get("modelUsage") or ())

    def totals(self) -> dict:
        """`models` is what Claude Code says it used, which is more exact than the name it was asked for."""
        with self._lock:
            return {
                "calls": self.calls, "failed_calls": self.failed, "usd": round(self.usd, 4),
                "models": sorted(self.models) or None,
            }  # fmt: skip


@dataclass(frozen=True, slots=True)
class ClaudeCode:
    workdir: Path
    model: str = "sonnet"
    timeout: float = 120
    max_usd: float = 0.20
    meter: Meter = field(default_factory=Meter, compare=False)
    env: dict[str, str] | None = None  # instead of everything this process was given

    def command(self, system: str, schema: dict, *extra: str) -> list[str]:
        return [
            "claude", "-p", "--output-format", "json", "--model", self.model,
            "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
            "--max-budget-usd", str(self.max_usd),
            "--system-prompt", system, "--json-schema", json.dumps(schema), *extra,
        ]  # fmt: skip

    def run(self, system: str, prompt: str, schema: dict, *extra: str) -> Reply:
        said: dict = {}
        failed = True
        try:
            reply = self._ask(said, system, prompt, schema, *extra)
            failed = False
            return reply
        finally:
            self.meter.add(said, failed)

    def _ask(self, said: dict, system: str, prompt: str, schema: dict, *extra: str) -> Reply:
        prompt = redact(prompt)  # every prompt leaves through here, whatever it was put together from
        self.workdir.mkdir(parents=True, exist_ok=True)
        try:
            done = subprocess.run(
                self.command(system, schema, *extra), input=prompt, text=True, capture_output=True,
                timeout=self.timeout, cwd=self.workdir, env=self.env, check=False,
            )  # fmt: skip
        except subprocess.TimeoutExpired as slow:
            raise ModelFailed(f"no answer within {self.timeout:.0f} seconds") from slow
        except FileNotFoundError as problem:
            raise Unavailable("Claude Code was not found: there is no `claude` on the PATH") from problem
        except OSError as problem:
            raise Unavailable(f"Claude Code could not be started: {problem}") from problem
        try:
            reply = json.loads(done.stdout)
            if not isinstance(reply, dict):
                raise ValueError("not an object")
        except ValueError as problem:
            if done.returncode <= 0:  # killed, or cut off: that says nothing about the next time
                raise ModelFailed(f"Claude Code broke off, exit {done.returncode}") from problem
            said_last = " ".join((done.stderr.strip() or done.stdout.strip()).split("\n")[-3:])
            last = redact(said_last)[:200] or "it said nothing"
            raise Unavailable(f"Claude Code stopped with exit {done.returncode}: {last}") from problem
        said |= reply
        if reply.get("subtype") == "error_max_budget_usd":
            raise ModelFailed(f"the limit of ${self.max_usd} was reached")
        why = redact(str(reply.get("result") or reply.get("subtype") or f"exit {done.returncode}"))[:200]
        if done.returncode or reply.get("is_error"):
            # It names what went wrong with this one request in `subtype`. Everything else is about itself.
            once = reply.get("subtype") not in (None, "success")
            raise (ModelFailed if once else Unavailable)(f"Claude Code says: {why}")
        if not isinstance(reply.get("structured_output"), dict):
            raise ModelFailed(f"no usable answer: {why}")
        return Reply(
            reply["structured_output"], float(reply.get("total_cost_usd") or 0), int(reply.get("num_turns") or 0)
        )

    def __call__(self, system: str, prompt: str, schema: dict) -> dict:
        return self.run(system, prompt, schema).answer
