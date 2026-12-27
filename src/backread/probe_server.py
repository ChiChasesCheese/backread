"""Offer the probes to Claude Code over MCP (JSON lines on stdin and stdout).

Every call is written to the ledger, refused ones too. The number of calls is limited
here, in code, so the model cannot talk its way past it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TextIO

from .ledger import Ledger
from .probes import Refused, Repo, run

NAME = "probes"
_PATH = {"type": "string", "description": "Path inside the repository, like src/app.py"}
TOOLS = [
    {
        "name": "read_file",
        "description": "Read part of a file, at most 400 lines at a time. Give a folder to see what is in it; "
        "'.' is the top folder.",
        "inputSchema": {
            "type": "object",
            "required": ["path"],
            "properties": {"path": _PATH, "first": {"type": "integer"}, "last": {"type": "integer"}},
        },
    },
    {
        "name": "search_code",
        "description": "Search the contents of all files, line by line, for an extended regular expression. "
        "Without a capital in it, upper and lower case are the same. "
        "Files with the words in their name or folder are listed below that.",
        "inputSchema": {
            "type": "object",
            "required": ["pattern"],
            "properties": {
                "pattern": {"type": "string"},
                "glob": {"type": "string", "description": "Only these files, like *.py or src/"},
            },
        },
    },
    {
        "name": "file_history",
        "description": "The commits that touched a file or folder, newest first. Works for deleted files too.",
        "inputSchema": {
            "type": "object",
            "required": ["path"],
            "properties": {"path": _PATH, "limit": {"type": "integer"}},
        },
    },
    {
        "name": "show_commit",
        "description": "One commit: its date, message and changes, for the whole commit or for one path.",
        "inputSchema": {
            "type": "object",
            "required": ["commit"],
            "properties": {"commit": {"type": "string"}, "path": _PATH},
        },
    },
]
LIMIT = "The limit of look-ups is reached. Answer now with what you have, and say what is still open."


def _plain(args: dict) -> bool:
    """Text and whole numbers only. Nothing else can be looked up, and half a character cannot be written down."""
    try:
        json.dumps(args, ensure_ascii=False).encode()
    except UnicodeEncodeError:
        return False
    return all(isinstance(value, str | int) for value in args.values())


def call(repo: Repo, ledger: Ledger, max_calls: int, name: str, args: dict) -> dict:
    if len(ledger.entries()) >= max_calls:
        return {"content": [{"type": "text", "text": LIMIT}], "isError": True}
    plain = _plain(args)
    try:
        if not plain:
            raise Refused("wrong arguments: give text and whole numbers")
        entry = ledger.add(name, args, repo.commit, run(repo, name, args))
    except Refused as why:
        shown = args if plain and "secret" not in str(why) else {}
        entry = ledger.add(name, shown, repo.commit, f"refused: {why}", refused=True)
    return {"content": [{"type": "text", "text": f"[{entry.id}]\n{entry.output}"}], "isError": entry.refused}


def serve(repo: Repo, ledger: Ledger, max_calls: int, lines: TextIO, out: TextIO) -> None:
    for line in lines:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict) or "id" not in message:
            continue  # a notification needs no answer
        params = message.get("params")
        params = params if isinstance(params, dict) else {}
        reply: dict = {"jsonrpc": "2.0", "id": message["id"]}
        match message.get("method"):
            case "initialize":
                reply["result"] = {
                    "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": NAME, "version": "1"},
                }
            case "ping":
                reply["result"] = {}
            case "tools/list":
                reply["result"] = {"tools": TOOLS}
            case "tools/call":
                given = params.get("arguments")
                args = given if isinstance(given, dict) else {}
                name = str(params.get("name")).encode(errors="replace").decode()
                reply["result"] = call(repo, ledger, max_calls, name, args)
            case _:
                reply["error"] = {"code": -32601, "message": "not offered here"}
        out.write(json.dumps(reply) + "\n")
        out.flush()


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("repo", "commit", "ledger", "run"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--max-calls", type=int, required=True)
    given = parser.parse_args()
    ledger = Ledger(Path(given.ledger), given.run)
    serve(Repo(Path(given.repo), given.commit), ledger, given.max_calls, sys.stdin, sys.stdout)


if __name__ == "__main__":
    main()
