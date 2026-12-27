"""An invented repository with a history, and a stand-in for the `claude` command.

The stand-in starts the real probe server from the flags it is given, the way Claude
Code does, makes the look-ups the test asks for, and returns the answer the test wrote.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backread.claude import ClaudeCode
from backread.ledger import Ledger
from backread.probes import Repo

FAKE = """#!{python}
import json, os, subprocess, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("9.9.9 (Claude Code)"); sys.exit()
play = json.load(open({play!r}))
open({seen!r}, "a").write(json.dumps({{"args": args, "prompt": sys.stdin.read(), "cwd": os.getcwd()}}) + "\\n")
if play.get("error"):
    print(json.dumps(play["error"])); sys.exit(1)
heard = []
if "--mcp-config" in args:
    [server] = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"].values()
    env = {{**os.environ, **server["env"]}}
    child = subprocess.Popen([server["command"], *server["args"]], stdin=-1, stdout=-1, text=True, env=env)
    def ask(n, method, params):
        child.stdin.write(json.dumps({{"jsonrpc": "2.0", "id": n, "method": method, "params": params}}) + "\\n")
        child.stdin.flush()
        return json.loads(child.stdout.readline())
    ask(0, "initialize", {{"protocolVersion": "2025-06-18"}})
    for n, (name, given) in enumerate(play["calls"], 1):
        heard.append(ask(n, "tools/call", {{"name": name, "arguments": given}})["result"])
    if play["slow"]:
        subprocess.run(["sleep", str(play["slow"])])  # a program of its own, which keeps our output open
    child.stdin.close(); child.wait()
json.dump(heard, open({heard!r}, "w"))
def fit(value, schema):  # like the real one: nothing comes back that was not asked for
    if isinstance(value, dict):
        asked = schema["properties"]
        return {{name: fit(one, asked[name]) for name, one in value.items() if name in asked}}
    return [fit(one, schema["items"]) for one in value] if isinstance(value, list) else value
answer = fit(play["answer"], json.loads(args[args.index("--json-schema") + 1]))
print(json.dumps({{
    "structured_output": answer, "total_cost_usd": 0.01, "num_turns": 2, "modelUsage": {{"sonnet-1-2-3": {{}}}},
}}))
"""


class Shop:
    """A small repository. Each `commit` writes files and records them."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir()
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        who = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com"}
        who |= {"GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.com"}
        done = subprocess.run(["git", *args], cwd=self.root, env=os.environ | who, check=True, capture_output=True)
        return done.stdout.decode().strip()

    def signed_commit(self, message: str, **files: str | None) -> str:
        """A commit that carries a signature block, so that git has something to check."""
        plain = self.git("cat-file", "commit", self.commit(message, **files))
        head, body = plain.split("\n\n", 1)
        block = "gpgsig -----BEGIN PGP SIGNATURE-----\n \n aaaa\n -----END PGP SIGNATURE-----"
        path = self.root / ".git" / "signed"
        path.write_text(f"{head}\n{block}\n\n{body}\n")
        commit = self.git("hash-object", "-t", "commit", "-w", str(path))
        self.git("update-ref", "HEAD", commit)
        return commit

    def commit(self, message: str, **files: str | None) -> str:
        for name, text in files.items():
            path = self.root / name.replace("__", "/").replace("_py", ".py").replace("_ini", ".ini")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink() if text is None else path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-gpg-sign", "-m", message)
        return self.git("rev-parse", "HEAD")

    def open(self) -> Repo:
        return Repo.open(self.root)


_LISTS = ("claims", "findings", "sentences", "verdicts", "overturned", "sessions")


class Play:
    """What the stand-in will do next, and what it saw."""

    def __init__(self, folder: Path) -> None:
        self._play, self._seen, self._heard = (folder / n for n in ("play.json", "seen.jsonl", "heard.json"))
        script = folder / "bin" / "claude"
        script.parent.mkdir()
        script.write_text(
            FAKE.format(python=sys.executable, play=str(self._play), seen=str(self._seen), heard=str(self._heard))
        )
        script.chmod(0o755)
        self.claude = ClaudeCode(folder / "work")

    def will(self, *calls: tuple[str, dict], open="", question="", not_when="", error=None, slow=0, **answer) -> None:
        """One answer for every call, so it holds what each of the prompts asks for."""
        lists = {name: list(answer.get(name, ())) for name in _LISTS}
        whole = lists | {"open": open, "question": question, "not_when": not_when}
        self._play.write_text(json.dumps({"calls": calls, "answer": whole, "error": error, "slow": slow}))

    @property
    def runs(self) -> list[dict]:
        return [json.loads(line) for line in self._seen.read_text().splitlines()] if self._seen.exists() else []

    @property
    def heard(self) -> list[str]:
        return [result["content"][0]["text"] for result in json.loads(self._heard.read_text())]


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    return Shop(tmp_path / "shop")


@pytest.fixture
def play(tmp_path: Path, monkeypatch) -> Play:
    made = Play(tmp_path)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    return made


@pytest.fixture
def ledger(tmp_path: Path) -> Ledger:
    return Ledger(tmp_path / "ledger.db", "r1")
